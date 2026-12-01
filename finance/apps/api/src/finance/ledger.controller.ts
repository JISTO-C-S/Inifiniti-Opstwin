import { BadRequestException, ForbiddenException, NotFoundException, Body, ConflictException, Controller, Get, Headers, Post, Query, UseGuards } from '@nestjs/common';
import { InvoiceStatus, LedgerAccountType, Prisma, Role, VendorBillStatus } from '@prisma/client';
import { Type } from 'class-transformer';
import {
  ArrayMaxSize, ArrayMinSize, IsArray, IsEnum, IsOptional, IsString, IsUUID, Matches, MaxLength, ValidateNested,
} from 'class-validator';
import { CurrentUser, AuthenticatedUser } from '../common/decorators/current-user.decorator';
import { Roles } from '../common/decorators/roles.decorator';
import { JwtAuthGuard } from '../common/guards/jwt-auth.guard';
import { RolesGuard } from '../common/guards/roles.guard';
import { requireBridgeSecret } from '../bridge/bridge-auth';
import { PrismaService } from '../prisma/prisma.service';

class AccountInput {
  @Matches(/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,29}$/) code!: string;
  @IsString() @Matches(/\S/) @MaxLength(120) name!: string;
  @IsEnum(LedgerAccountType) type!: LedgerAccountType;
}

class LedgerLineInput {
  @IsUUID() accountId!: string;
  @Matches(/^[0-9]{1,12}(\.[0-9]{1,2})?$/) debit!: string;
  @Matches(/^[0-9]{1,12}(\.[0-9]{1,2})?$/) credit!: string;
}

class JournalInput {
  @IsString() @Matches(/\S/) @MaxLength(80) reference!: string;
  @IsString() @Matches(/\S/) @MaxLength(200) memo!: string;
  @Matches(/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/) postedOn!: string;

  @IsArray() @ArrayMinSize(2) @ArrayMaxSize(60)
  @ValidateNested({ each: true }) @Type(() => LedgerLineInput)
  lines!: LedgerLineInput[];
}

class ReportQuery {
  @IsOptional() @Matches(/^[A-Z]{3}$/) currency?: string;
  @IsOptional() @Matches(/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/) through?: string;
}

function postingDate(value: string) {
  const result = new Date(value + 'T00:00:00.000Z');
  if (!Number.isFinite(result.getTime()) || !result.toISOString().startsWith(value + 'T') || value.startsWith('0000')) {
    throw new BadRequestException('Enter a valid posting date.');
  }
  return result;
}

function conflict(error: unknown, message: string): never {
  if (error instanceof Prisma.PrismaClientKnownRequestError && error.code === 'P2002') {
    throw new ConflictException(message);
  }
  throw error;
}

@Controller('finance/ledger')
@UseGuards(JwtAuthGuard, RolesGuard)
@Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
export class LedgerController {
  constructor(private readonly prisma: PrismaService) {}

  @Post('accounts')
  async createAccount(@CurrentUser() user: AuthenticatedUser, @Body() dto: AccountInput) {
    const tenantId = user.tenantId;
    return this.prisma.$transaction(async tx => {
      const account = await tx.ledgerAccount.create({
        data: { tenantId, code: dto.code.toUpperCase(), name: dto.name.trim(), type: dto.type },
      });
      await tx.auditEvent.create({ data: { tenantId, actorId: user.userId, action: 'LEDGER_ACCOUNT_CREATED',
        entityType: 'LedgerAccount', entityId: account.id } });
      return account;
    }).catch(error => conflict(error, 'An account with this code already exists.'));
  }

  @Post('journals')
  async postJournal(@CurrentUser() user: AuthenticatedUser, @Body() dto: JournalInput,
                    @Headers('x-opstwin-bridge') bridge?: string) {
    const { tenantId } = user;
    const postedOn = postingDate(dto.postedOn);
    const lines = dto.lines.map(line => ({
      accountId: line.accountId, debit: new Prisma.Decimal(line.debit), credit: new Prisma.Decimal(line.credit),
    }));
    const accounts = [...new Set(lines.map(line => line.accountId))];
    const totals = lines.reduce(({ debit, credit }, line) =>
      ({ debit: debit.plus(line.debit), credit: credit.plus(line.credit) }),
      { debit: new Prisma.Decimal(0), credit: new Prisma.Decimal(0) });
    if (lines.some(line => line.debit.isZero() === line.credit.isZero()) ||
        accounts.length < 2 || !totals.debit.equals(totals.credit)) {
      throw new BadRequestException('Use at least two accounts. Each line must contain one positive debit or credit, and the journal must balance.');
    }

    const governed = Boolean(bridge);
    if (!governed && (totals.debit.greaterThanOrEqualTo('100000') || dto.reference.trim().startsWith('OPS-'))) {
      throw new ForbiddenException('Use Cash & close to obtain independent approval before posting this journal.');
    }
    if (governed) requireBridgeSecret(bridge);

    return this.prisma.$transaction(async tx => {
      if (governed) {
        const prior = await tx.ledgerJournal.findUnique({
          where: { tenantId_reference: { tenantId, reference: dto.reference.trim() } },
        });
        if (prior) return prior;
      }
      const count = await tx.ledgerAccount.count({ where: { tenantId, id: { in: accounts } } });
      if (count !== accounts.length) throw new BadRequestException('Select accounts in this workspace.');
      const workspace = await tx.tenant.findUniqueOrThrow({ where: { id: tenantId }, select: { defaultCurrency: true } });
      const journal = await tx.ledgerJournal.create({ data: {
        tenantId, reference: dto.reference.trim(), memo: dto.memo.trim(), postedOn, currency: workspace.defaultCurrency,
      } });
      await tx.ledgerLine.createMany({ data: lines.map(line => ({ ...line, tenantId, journalId: journal.id })) });
      await tx.auditEvent.create({ data: { tenantId, actorId: user.userId, action: 'LEDGER_JOURNAL_POSTED',
        entityType: 'LedgerJournal', entityId: journal.id } });
      return journal;
    }).catch(error => conflict(error, 'This journal reference was already posted.'));
  }

  @Get('operations')
  async operations(@CurrentUser() user: AuthenticatedUser) {
    const tenantId = user.tenantId;
    const workspace = await this.prisma.tenant.findUniqueOrThrow({ where: { id: tenantId }, select: { defaultCurrency: true } });
    const currency = workspace.defaultCurrency;
    const receivable = [InvoiceStatus.SENT, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.OVERDUE];
    const payable = [VendorBillStatus.APPROVED];
    const [invoices, bills] = await this.prisma.$transaction([
      this.prisma.invoice.findMany({ where: { tenantId, currency, status: { in: receivable } },
        select: { dueDate: true, totalAmount: true, paidAmount: true } }),
      this.prisma.vendorBill.findMany({ where: { tenantId, currency, status: { in: payable } },
        select: { dueDate: true, totalAmount: true, paidAmount: true } }),
    ], { isolationLevel: Prisma.TransactionIsolationLevel.RepeatableRead });
    const today = Date.parse(new Date().toISOString().slice(0, 10));
    function aging(rows: typeof invoices) {
      const buckets: Record<string, Prisma.Decimal> = {
        current: new Prisma.Decimal(0), overdue1to30: new Prisma.Decimal(0),
        overdue31to60: new Prisma.Decimal(0), overdue61plus: new Prisma.Decimal(0),
      };
      for (const row of rows) {
        const days = (today - Date.parse(row.dueDate.toISOString().slice(0, 10))) / 86400000;
        const key = days <= 0 ? 'current' : days <= 30 ? 'overdue1to30' : days <= 60 ? 'overdue31to60' : 'overdue61plus';
        buckets[key] = buckets[key].plus(Prisma.Decimal.max(0, row.totalAmount.minus(row.paidAmount)));
      }
      return Object.fromEntries(Object.entries(buckets).map(([key, value]) => [key, value.toFixed(2)]));
    }
    return { currency, asOf: new Date(today).toISOString().slice(0, 10), receivables: aging(invoices), payables: aging(bills) };
  }

  @Get('payment')
  async payment(@CurrentUser() user: AuthenticatedUser, @Query('id') id: string) {
    if (!id || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id)) {
      throw new BadRequestException('Enter a Finance payment ID.');
    }
    return this.prisma.paymentRecord.findFirstOrThrow({
      where: { tenantId: user.tenantId, id },
      select: { id: true, amount: true, currency: true, paidAt: true, referenceNumber: true },
    }).catch(error => {
      if (error instanceof Prisma.PrismaClientKnownRequestError && error.code === 'P2025') {
        throw new NotFoundException('Finance payment was not found.');
      }
      throw error;
    });
  }

  @Get()
  async report(@CurrentUser() user: AuthenticatedUser, @Query() query: ReportQuery) {
    const { tenantId } = user;
    const workspace = await this.prisma.tenant.findUniqueOrThrow({ where: { id: tenantId }, select: { defaultCurrency: true } });
    const currency = query.currency ?? workspace.defaultCurrency;
    const dated = query.through ? { lte: postingDate(query.through) } : undefined;
    const journal = { currency, postedOn: dated };
    const [accounts, grouped, journals, available] = await this.prisma.$transaction([
      this.prisma.ledgerAccount.findMany({ where: { tenantId }, orderBy: { code: 'asc' } }),
      this.prisma.ledgerLine.groupBy({ by: ['accountId'], orderBy: { accountId: 'asc' }, where: { tenantId, journal },
        _sum: { debit: true, credit: true } }),
      this.prisma.ledgerJournal.findMany({ where: { tenantId, ...journal }, take: 50,
        orderBy: [{ postedOn: 'desc' }, { createdAt: 'desc' }, { id: 'desc' }], include: { lines: true } }),
      this.prisma.ledgerJournal.groupBy({ by: ['currency'], where: { tenantId }, orderBy: { currency: 'asc' } }),
    ], { isolationLevel: Prisma.TransactionIsolationLevel.RepeatableRead });
    const amounts = new Map(grouped.map(row => [row.accountId, row._sum]));
    return {
      currency, currencies: [...new Set([workspace.defaultCurrency, ...available.map(value => value.currency)])],
      accounts: accounts.map(account => {
        const totals = amounts.get(account.id);
        const debit = totals?.debit ?? new Prisma.Decimal(0);
        const credit = totals?.credit ?? new Prisma.Decimal(0);
        return { ...account, debit: debit.toFixed(2), credit: credit.toFixed(2), balance: debit.minus(credit).toFixed(2) };
      }),
      journals,
    };
  }
}
