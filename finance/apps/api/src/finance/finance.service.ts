import {
  BadRequestException,
  ConflictException,
  ForbiddenException,
  Injectable,
  NotFoundException,
} from '@nestjs/common';
import {
  ExpenseCategory,
  ExpenseStatus,
  InvoiceStatus,
  NotificationType,
  Prisma,
  QuoteStatus,
  Role,
  VendorBillStatus,
} from '@prisma/client';
import { PrismaService } from '../prisma/prisma.service';
import { AuditService } from '../audit/audit.module';
import { NotificationsService } from '../notifications/notifications.service';
import { AuthenticatedUser } from '../common/decorators/current-user.decorator';
import {
  addMoney,
  compareMoney,
  computeInvoiceTotals,
} from '../common/utils/money.util';
import {
  AddInvoiceItemDto,
  CreateExpenseDto,
  CreateInvoiceDto,
  CreateOrderInvoiceDto,
  CreateQuoteDto,
  CreateTaxCodeDto,
  CreateVendorBillDto,
  ListExpensesQueryDto,
  ListInvoicesQueryDto,
  ListQuotesQueryDto,
  ListVendorBillsQueryDto,
  PayVendorBillDto,
  RecordPaymentDto,
  UpdateTaxCodeDto,
} from './dto/finance.dto';

function escapeCsv(value: unknown): string {
  const str = value === null || value === undefined ? '' : String(value);
  if (str.includes(',') || str.includes('"') || str.includes('\n')) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

function parseCsvRows(csvContent: string): string[][] {
  const rows: string[][] = [];
  const lines = csvContent
    .replace(/\r\n/g, '\n')
    .replace(/\r/g, '\n')
    .split('\n')
    .filter((l) => l.trim().length > 0);
  for (const line of lines) {
    const cells: string[] = [];
    let current = '';
    let inQuotes = false;
    for (let i = 0; i < line.length; i++) {
      const ch = line[i];
      if (ch === '"') {
        if (inQuotes && line[i + 1] === '"') {
          current += '"';
          i++;
        } else {
          inQuotes = !inQuotes;
        }
      } else if (ch === ',' && !inQuotes) {
        cells.push(current.trim());
        current = '';
      } else {
        current += ch;
      }
    }
    cells.push(current.trim());
    rows.push(cells);
  }
  return rows;
}

@Injectable()
export class FinanceService {
  constructor(
    private readonly prisma: PrismaService,
    private readonly auditService: AuditService,
    private readonly notificationsService: NotificationsService,
  ) {}

  async createOrderInvoice(user: AuthenticatedUser, dto: CreateOrderInvoiceDto) {
    const findInvoice = () => this.prisma.invoice.findUnique({
      where: { tenantId_sourceSalesOrderId: { tenantId: user.tenantId, sourceSalesOrderId: dto.sourceSalesOrderId } },
      include: { items: true, payments: true },
    });
    const existing = await findInvoice();
    if (existing) return existing;
    try {
      return await this.createInvoice(user, dto, dto.sourceSalesOrderId);
    } catch (error) {
      if (error instanceof ConflictException ||
          (error instanceof Prisma.PrismaClientKnownRequestError && error.code === 'P2002')) {
        const created = await findInvoice();
        if (created) return created;
        throw new ConflictException('The invoice number is already in use.');
      }
      throw error;
    }
  }

  async createInvoice(user: AuthenticatedUser, dto: CreateInvoiceDto, sourceSalesOrderId?: string) {
    if (dto.idempotencyKey) {
      const existingByKey = await this.prisma.invoice.findUnique({
        where: {
          tenantId_idempotencyKey: {
            tenantId: user.tenantId,
            idempotencyKey: dto.idempotencyKey,
          },
        },
        include: { items: true, payments: true },
      });
      if (existingByKey) {
        return existingByKey;
      }
    }

    const existingNumber = await this.prisma.invoice.findUnique({
      where: {
        tenantId_invoiceNumber: {
          tenantId: user.tenantId,
          invoiceNumber: dto.invoiceNumber,
        },
      },
    });
    if (existingNumber) {
      throw new ConflictException(`Invoice number "${dto.invoiceNumber}" already exists`);
    }

    if (dto.projectId) {
      const project = await this.prisma.project.findFirst({
        where: { id: dto.projectId, tenantId: user.tenantId },
      });
      if (!project) {
        throw new NotFoundException('Project not found in this tenant');
      }
    }

    const computed = computeInvoiceTotals(dto.items);

    const invoice = await this.prisma.invoice.create({
      data: {
        tenantId: user.tenantId,
        projectId: dto.projectId,
        invoiceNumber: dto.invoiceNumber,
        sourceSalesOrderId,
        clientName: dto.clientName,
        clientEmail: dto.clientEmail,
        status: InvoiceStatus.DRAFT,
        dueDate: new Date(dto.dueDate),
        currency: dto.currency ?? 'INR',
        subtotalAmount: new Prisma.Decimal(computed.subtotalAmount),
        taxAmount: new Prisma.Decimal(computed.taxAmount),
        totalAmount: new Prisma.Decimal(computed.totalAmount),
        paidAmount: new Prisma.Decimal('0.00'),
        notes: dto.notes,
        idempotencyKey: dto.idempotencyKey,
        createdBy: user.userId,
        updatedBy: user.userId,
        items: {
          create: computed.lines.map((line, index) => ({
            tenantId: user.tenantId,
            description: line.description,
            quantity: new Prisma.Decimal(line.quantityDecimal),
            unitPrice: new Prisma.Decimal(line.unitPriceDecimal),
            taxRatePercent: new Prisma.Decimal(line.taxRateDecimal),
            lineTotal: new Prisma.Decimal(line.lineTotalDecimal),
            sortOrder: index,
          })),
        },
      },
      include: { items: { orderBy: { sortOrder: 'asc' } }, payments: true },
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'INVOICE_CREATED',
      entityType: 'INVOICE',
      entityId: invoice.id,
      metadata: {
        invoiceNumber: invoice.invoiceNumber,
        totalAmount: computed.totalAmount,
        currency: invoice.currency,
        ...(sourceSalesOrderId ? { sourceSalesOrderId } : {}),
      },
    });

    return invoice;
  }

  async addInvoiceItem(user: AuthenticatedUser, invoiceId: string, dto: AddInvoiceItemDto) {
    const invoice = await this.prisma.invoice.findFirst({
      where: { id: invoiceId, tenantId: user.tenantId },
      include: { items: { orderBy: { sortOrder: 'asc' } } },
    });
    if (!invoice) {
      throw new NotFoundException('Invoice not found');
    }
    if (invoice.status === InvoiceStatus.PAID || invoice.status === InvoiceStatus.VOID) {
      throw new BadRequestException(`Cannot add items to a ${invoice.status} invoice`);
    }

    const allItems = [
      ...invoice.items.map((i) => ({
        description: i.description,
        quantity: i.quantity.toString(),
        unitPrice: i.unitPrice.toString(),
        taxRatePercent: i.taxRatePercent.toString(),
      })),
      dto,
    ];

    const computed = computeInvoiceTotals(allItems);
    const newLine = computed.lines[computed.lines.length - 1];

    const updated = await this.prisma.$transaction(async (tx) => {
      await tx.invoiceItem.create({
        data: {
          tenantId: user.tenantId,
          invoiceId: invoice.id,
          description: newLine.description,
          quantity: new Prisma.Decimal(newLine.quantityDecimal),
          unitPrice: new Prisma.Decimal(newLine.unitPriceDecimal),
          taxRatePercent: new Prisma.Decimal(newLine.taxRateDecimal),
          lineTotal: new Prisma.Decimal(newLine.lineTotalDecimal),
          sortOrder: invoice.items.length,
        },
      });

      await this.auditService.log({
        tenantId: user.tenantId, actorId: user.userId, action: 'INVOICE_ITEM_ADDED',
        entityType: 'INVOICE', entityId: invoice.id, metadata: { invoiceNumber: invoice.invoiceNumber },
      }, tx);

      return tx.invoice.update({
        where: { id: invoice.id },
        data: {
          subtotalAmount: new Prisma.Decimal(computed.subtotalAmount),
          taxAmount: new Prisma.Decimal(computed.taxAmount),
          totalAmount: new Prisma.Decimal(computed.totalAmount),
          updatedBy: user.userId,
        },
        include: { items: { orderBy: { sortOrder: 'asc' } }, payments: true },
      });
    });

    return updated;
  }

  async findAllInvoices(tenantId: string, query: ListInvoicesQueryDto, managerId?: string) {
    const page = query.page ?? 1;
    const limit = query.limit ?? 20;

    const where: Prisma.InvoiceWhereInput = {
      tenantId,
      ...(managerId ? { project: { tenantId, projectManagerId: managerId } } : {}),
      ...(query.status ? { status: query.status } : {}),
      ...(query.projectId ? { projectId: query.projectId } : {}),
      ...(query.search
        ? {
            OR: [
              { invoiceNumber: { contains: query.search, mode: 'insensitive' } },
              { clientName: { contains: query.search, mode: 'insensitive' } },
            ],
          }
        : {}),
    };

    const allowedSortFields = new Set(['createdAt', 'dueDate', 'issueDate', 'totalAmount', 'status']);
    const sortField = query.sortBy && allowedSortFields.has(query.sortBy) ? query.sortBy : 'createdAt';

    const [items, total] = await Promise.all([
      this.prisma.invoice.findMany({
        where,
        include: {
          project: { select: { id: true, code: true, name: true } },
          _count: { select: { items: true, payments: true } },
        },
        orderBy: { [sortField]: query.sortOrder ?? 'desc' },
        skip: (page - 1) * limit,
        take: limit,
      }),
      this.prisma.invoice.count({ where }),
    ]);

    return {
      items,
      meta: { total, page, limit, totalPages: Math.ceil(total / limit) },
    };
  }

  async findOneInvoice(tenantId: string, id: string, managerId?: string) {
    const invoice = await this.prisma.invoice.findFirst({
      where: { id, tenantId, ...(managerId ? { project: { tenantId, projectManagerId: managerId } } : {}) },
      include: {
        project: { select: { id: true, code: true, name: true } },
        items: { orderBy: { sortOrder: 'asc' } },
        payments: { orderBy: { paidAt: 'desc' } },
      },
    });
    if (!invoice) {
      throw new NotFoundException('Invoice not found');
    }
    return invoice;
  }

  async updateInvoiceStatus(user: AuthenticatedUser, id: string, status: InvoiceStatus) {
    const invoice = await this.prisma.invoice.findFirst({
      where: { id, tenantId: user.tenantId },
    });
    if (!invoice) {
      throw new NotFoundException('Invoice not found');
    }

    const updated = await this.prisma.invoice.update({
      where: { id: invoice.id },
      data: { status, updatedBy: user.userId },
      include: { items: { orderBy: { sortOrder: 'asc' } }, payments: true },
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'INVOICE_STATUS_UPDATED',
      entityType: 'INVOICE',
      entityId: invoice.id,
      metadata: { previousStatus: invoice.status, newStatus: status },
    });

    return updated;
  }

  async recordPayment(user: AuthenticatedUser, invoiceId: string, dto: RecordPaymentDto) {
    if (dto.idempotencyKey) {
      const existingPayment = await this.prisma.paymentRecord.findUnique({
        where: {
          tenantId_idempotencyKey: {
            tenantId: user.tenantId,
            idempotencyKey: dto.idempotencyKey,
          },
        },
      });
      if (existingPayment) {
        return this.findOneInvoice(user.tenantId, invoiceId);
      }
    }

    const invoice = await this.prisma.invoice.findFirst({
      where: { id: invoiceId, tenantId: user.tenantId },
    });
    if (!invoice) {
      throw new NotFoundException('Invoice not found');
    }
    if (invoice.status === InvoiceStatus.VOID) {
      throw new BadRequestException('Cannot record payment on a VOID invoice');
    }
    if (compareMoney(dto.amount, '0') <= 0) {
      throw new BadRequestException('Payment amount must be greater than zero');
    }

    const newPaidAmount = addMoney(invoice.paidAmount.toString(), dto.amount);
    if (compareMoney(newPaidAmount, invoice.totalAmount.toString()) > 0) {
      throw new BadRequestException('Payment exceeds outstanding invoice balance');
    }

    const nextStatus =
      compareMoney(newPaidAmount, invoice.totalAmount.toString()) === 0
        ? InvoiceStatus.PAID
        : InvoiceStatus.PARTIALLY_PAID;

    const updated = await this.prisma.$transaction(async (tx) => {
      await tx.paymentRecord.create({
        data: {
          tenantId: user.tenantId,
          invoiceId: invoice.id,
          amount: new Prisma.Decimal(dto.amount),
          currency: invoice.currency,
          paymentMethod: dto.paymentMethod,
          referenceNumber: dto.referenceNumber,
          notes: dto.notes,
          idempotencyKey: dto.idempotencyKey,
          recordedById: user.userId,
        },
      });

      return tx.invoice.update({
        where: { id: invoice.id },
        data: {
          paidAmount: new Prisma.Decimal(newPaidAmount),
          status: nextStatus,
          updatedBy: user.userId,
        },
        include: { items: { orderBy: { sortOrder: 'asc' } }, payments: true },
      });
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'INVOICE_PAYMENT_RECORDED',
      entityType: 'INVOICE',
      entityId: invoice.id,
      metadata: {
        amount: dto.amount,
        newPaidAmount,
        status: nextStatus,
      },
    });

    if (nextStatus === InvoiceStatus.PAID && invoice.createdBy) {
      await this.notificationsService.create({
        tenantId: user.tenantId,
        recipientId: invoice.createdBy,
        type: NotificationType.INVOICE_PAID,
        title: `Invoice ${invoice.invoiceNumber} paid`,
        message: `${invoice.clientName} paid ${invoice.currency} ${invoice.totalAmount.toString()} in full.`,
        entityType: 'INVOICE',
        entityId: invoice.id,
      });
    }

    return updated;
  }

  async exportInvoicesCsv(tenantId: string): Promise<string> {
    const invoices = await this.prisma.invoice.findMany({
      where: { tenantId },
      orderBy: { issueDate: 'desc' },
      take: 1000,
    });

    const header = [
      'Invoice Number',
      'Client Name',
      'Status',
      'Issue Date',
      'Due Date',
      'Currency',
      'Subtotal',
      'Tax',
      'Total',
      'Paid',
    ].join(',');

    const rows = invoices.map((inv) =>
      [
        escapeCsv(inv.invoiceNumber),
        escapeCsv(inv.clientName),
        escapeCsv(inv.status),
        escapeCsv(inv.issueDate.toISOString().slice(0, 10)),
        escapeCsv(inv.dueDate.toISOString().slice(0, 10)),
        escapeCsv(inv.currency),
        escapeCsv(inv.subtotalAmount.toString()),
        escapeCsv(inv.taxAmount.toString()),
        escapeCsv(inv.totalAmount.toString()),
        escapeCsv(inv.paidAmount.toString()),
      ].join(','),
    );

    return [header, ...rows].join('\n');
  }

  async exportSingleInvoiceCsv(tenantId: string, id: string): Promise<string> {
    const invoice = await this.findOneInvoice(tenantId, id);
    const lines = [
      `Invoice Number,${escapeCsv(invoice.invoiceNumber)}`,
      `Client,${escapeCsv(invoice.clientName)}`,
      `Status,${escapeCsv(invoice.status)}`,
      `Currency,${escapeCsv(invoice.currency)}`,
      `Due Date,${escapeCsv(invoice.dueDate.toISOString().slice(0, 10))}`,
      '',
      'Description,Quantity,Unit Price,Tax %,Line Total',
      ...invoice.items.map((item) =>
        [
          escapeCsv(item.description),
          escapeCsv(item.quantity.toString()),
          escapeCsv(item.unitPrice.toString()),
          escapeCsv(item.taxRatePercent.toString()),
          escapeCsv(item.lineTotal.toString()),
        ].join(','),
      ),
      '',
      `Subtotal,,,,${escapeCsv(invoice.subtotalAmount.toString())}`,
      `Tax,,,,${escapeCsv(invoice.taxAmount.toString())}`,
      `Total,,,,${escapeCsv(invoice.totalAmount.toString())}`,
      `Paid,,,,${escapeCsv(invoice.paidAmount.toString())}`,
    ];
    return lines.join('\n');
  }

  // ==========================================================================
  // EXPENSES
  // ==========================================================================

  async createExpense(user: AuthenticatedUser, dto: CreateExpenseDto) {
    if (dto.projectId) {
      const project = await this.prisma.project.findFirst({
        where: { id: dto.projectId, tenantId: user.tenantId },
      });
      if (!project) {
        throw new NotFoundException('Project not found in this tenant');
      }
    }

    if (compareMoney(dto.amount, '0') <= 0) {
      throw new BadRequestException('Expense amount must be greater than zero');
    }

    const expense = await this.prisma.expense.create({
      data: {
        tenantId: user.tenantId,
        projectId: dto.projectId,
        submittedById: user.userId,
        title: dto.title,
        category: dto.category ?? ExpenseCategory.OTHER,
        amount: new Prisma.Decimal(dto.amount),
        currency: dto.currency ?? 'INR',
        expenseDate: new Date(dto.expenseDate),
        receiptUrl: dto.receiptUrl,
        notes: dto.notes,
        status: ExpenseStatus.DRAFT,
        createdBy: user.userId,
        updatedBy: user.userId,
      },
      include: {
        project: { select: { id: true, code: true, name: true } },
        submittedBy: { select: { id: true, fullName: true, email: true } },
      },
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'EXPENSE_CREATED',
      entityType: 'EXPENSE',
      entityId: expense.id,
      metadata: { title: expense.title, amount: dto.amount },
    });

    return expense;
  }

  async findAllExpenses(user: AuthenticatedUser, query: ListExpensesQueryDto) {
    const page = query.page ?? 1;
    const limit = query.limit ?? 20;

    const privilegedRoles: Role[] = [
      Role.COMPANY_OWNER,
      Role.COMPANY_ADMIN,
      Role.DEPARTMENT_MANAGER,
      Role.FINANCE_USER,
    ];
    const canViewAll = privilegedRoles.includes(user.role);

    const where: Prisma.ExpenseWhereInput = {
      tenantId: user.tenantId,
      ...(!canViewAll ? { submittedById: user.userId } : {}),
      ...(query.status ? { status: query.status } : {}),
      ...(query.category ? { category: query.category } : {}),
      ...(query.projectId ? { projectId: query.projectId } : {}),
      ...(query.search
        ? { title: { contains: query.search, mode: 'insensitive' } }
        : {}),
    };

    const [items, total] = await Promise.all([
      this.prisma.expense.findMany({
        where,
        include: {
          project: { select: { id: true, code: true, name: true } },
          submittedBy: { select: { id: true, fullName: true, email: true } },
        },
        orderBy: { expenseDate: 'desc' },
        skip: (page - 1) * limit,
        take: limit,
      }),
      this.prisma.expense.count({ where }),
    ]);

    return {
      items,
      meta: { total, page, limit, totalPages: Math.ceil(total / limit) },
    };
  }

  async findOneExpense(user: AuthenticatedUser, id: string) {
    const expense = await this.prisma.expense.findFirst({
      where: { id, tenantId: user.tenantId },
      include: {
        project: { select: { id: true, code: true, name: true } },
        submittedBy: { select: { id: true, fullName: true, email: true } },
      },
    });
    if (!expense) {
      throw new NotFoundException('Expense not found');
    }

    const privilegedRoles: Role[] = [
      Role.COMPANY_OWNER,
      Role.COMPANY_ADMIN,
      Role.DEPARTMENT_MANAGER,
      Role.FINANCE_USER,
    ];
    if (!privilegedRoles.includes(user.role) && expense.submittedById !== user.userId) {
      throw new ForbiddenException('You can only view your own expenses');
    }

    return expense;
  }

  async reimburseExpense(user: AuthenticatedUser, id: string) {
    const expense = await this.prisma.expense.findFirst({
      where: { id, tenantId: user.tenantId },
    });
    if (!expense) {
      throw new NotFoundException('Expense not found');
    }
    if (expense.status !== ExpenseStatus.APPROVED) {
      throw new BadRequestException(
        `Only APPROVED expenses can be reimbursed (current: ${expense.status})`,
      );
    }

    const updated = await this.prisma.expense.update({
      where: { id },
      data: { status: ExpenseStatus.REIMBURSED, updatedBy: user.userId },
      include: {
        project: { select: { id: true, code: true, name: true } },
        submittedBy: { select: { id: true, fullName: true, email: true } },
      },
    });

    await this.notificationsService.create({
      tenantId: user.tenantId,
      recipientId: expense.submittedById,
      type: NotificationType.APPROVAL_APPROVED,
      title: 'Expense reimbursed',
      message: `Your expense "${expense.title}" (${expense.currency} ${expense.amount.toString()}) has been marked as reimbursed.`,
      entityType: 'EXPENSE',
      entityId: expense.id,
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'EXPENSE_REIMBURSED',
      entityType: 'EXPENSE',
      entityId: expense.id,
      metadata: { amount: expense.amount.toString() },
    });

    return updated;
  }

  // ==========================================================================
  // OVERDUE INVOICE CHECK & CSV IMPORTS
  // ==========================================================================

  async checkOverdueInvoices(user: AuthenticatedUser) {
    const now = new Date();
    const candidates = await this.prisma.invoice.findMany({
      where: {
        tenantId: user.tenantId,
        status: { in: [InvoiceStatus.SENT, InvoiceStatus.PARTIALLY_PAID] },
        dueDate: { lt: now },
      },
    });

    if (candidates.length === 0) {
      return { updatedCount: 0, invoiceIds: [] };
    }

    const ids = candidates.map((c) => c.id);
    await this.prisma.invoice.updateMany({
      where: { id: { in: ids }, tenantId: user.tenantId },
      data: { status: InvoiceStatus.OVERDUE, updatedBy: user.userId },
    });

    const recipients = await this.prisma.membership.findMany({
      where: {
        tenantId: user.tenantId,
        isActive: true,
        role: { in: [Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER] },
      },
      select: { userId: true },
    });

    await this.notificationsService.notifyMany({
      tenantId: user.tenantId,
      recipientIds: recipients.map((r) => r.userId),
      type: NotificationType.INVOICE_OVERDUE,
      title: `${candidates.length} invoice(s) marked overdue`,
      message: `${candidates.map((c) => c.invoiceNumber).join(', ')} passed due date.`,
      entityType: 'INVOICE',
      entityId: ids[0],
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'INVOICES_OVERDUE_CHECK',
      entityType: 'INVOICE',
      entityId: ids[0],
      metadata: { updatedCount: ids.length, invoiceIds: ids },
    });

    return { updatedCount: ids.length, invoiceIds: ids };
  }

  async importInvoicesCsv(user: AuthenticatedUser, csvContent: string) {
    const rows = parseCsvRows(csvContent);
    if (rows.length < 2) {
      throw new BadRequestException('CSV must contain a header row and at least one data row');
    }

    const headers = rows[0].map((h) => h.toLowerCase());
    const idx = (name: string) => headers.indexOf(name.toLowerCase());
    const reqCols = ['invoicenumber', 'clientname', 'duedate', 'description', 'quantity', 'unitprice'];
    const missing = reqCols.filter((c) => idx(c) === -1);
    if (missing.length > 0) {
      throw new BadRequestException(`Missing required CSV columns: ${missing.join(', ')}`);
    }

    const errors: { row: number; error: string }[] = [];
    const createdIds: string[] = [];

    for (let i = 1; i < rows.length; i++) {
      const r = rows[i];
      try {
        const invoiceNumber = r[idx('invoicenumber')] ?? '';
        const clientName = r[idx('clientname')] ?? '';
        const clientEmail = idx('clientemail') >= 0 ? r[idx('clientemail')] : undefined;
        const dueDate = r[idx('duedate')] ?? '';
        const currency = (idx('currency') >= 0 ? r[idx('currency')] : '') || 'INR';
        const description = r[idx('description')] ?? '';
        const quantity = r[idx('quantity')] ?? '1';
        const unitPrice = r[idx('unitprice')] ?? '0';
        const taxRatePercent = (idx('taxratepercent') >= 0 ? r[idx('taxratepercent')] : '') || '0';

        if (!invoiceNumber || !clientName || !dueDate || !description) {
          throw new Error('invoiceNumber, clientName, dueDate, and description are required');
        }
        const parsedDate = new Date(dueDate);
        if (Number.isNaN(parsedDate.getTime())) {
          throw new Error(`Invalid dueDate "${dueDate}"`);
        }

        const created = await this.createInvoice(user, {
          invoiceNumber,
          clientName,
          clientEmail: clientEmail || undefined,
          dueDate: parsedDate.toISOString(),
          currency,
          items: [{ description, quantity, unitPrice, taxRatePercent }],
        });
        createdIds.push(created.id);
      } catch (err: any) {
        errors.push({ row: i + 1, error: err?.message ?? 'Invalid row' });
      }
    }

    return {
      importedCount: createdIds.length,
      errorCount: errors.length,
      errors,
      createdIds,
    };
  }

  async importExpensesCsv(user: AuthenticatedUser, csvContent: string) {
    const rows = parseCsvRows(csvContent);
    if (rows.length < 2) {
      throw new BadRequestException('CSV must contain a header row and at least one data row');
    }

    const headers = rows[0].map((h) => h.toLowerCase());
    const idx = (name: string) => headers.indexOf(name.toLowerCase());
    const reqCols = ['title', 'amount', 'expensedate'];
    const missing = reqCols.filter((c) => idx(c) === -1);
    if (missing.length > 0) {
      throw new BadRequestException(`Missing required CSV columns: ${missing.join(', ')}`);
    }

    const errors: { row: number; error: string }[] = [];
    const createdIds: string[] = [];

    for (let i = 1; i < rows.length; i++) {
      const r = rows[i];
      try {
        const title = r[idx('title')] ?? '';
        const amount = r[idx('amount')] ?? '';
        const expenseDate = r[idx('expensedate')] ?? '';
        const rawCat = (idx('category') >= 0 ? r[idx('category')] : 'OTHER').toUpperCase();
        const category = Object.values(ExpenseCategory).includes(rawCat as ExpenseCategory)
          ? (rawCat as ExpenseCategory)
          : ExpenseCategory.OTHER;
        const currency = (idx('currency') >= 0 ? r[idx('currency')] : '') || 'INR';
        const notes = idx('notes') >= 0 ? r[idx('notes')] : undefined;

        if (!title || !amount || !expenseDate) {
          throw new Error('title, amount, and expenseDate are required');
        }
        const parsedDate = new Date(expenseDate);
        if (Number.isNaN(parsedDate.getTime())) {
          throw new Error(`Invalid expenseDate "${expenseDate}"`);
        }

        const created = await this.createExpense(user, {
          title,
          category,
          amount,
          currency,
          expenseDate: parsedDate.toISOString(),
          notes: notes || undefined,
        });
        createdIds.push(created.id);
      } catch (err: any) {
        errors.push({ row: i + 1, error: err?.message ?? 'Invalid row' });
      }
    }

    return {
      importedCount: createdIds.length,
      errorCount: errors.length,
      errors,
      createdIds,
    };
  }

  // ==========================================================================
  // QUOTES & QUOTE-TO-INVOICE CONVERSION
  // ==========================================================================

  private async checkProject(user: AuthenticatedUser, projectId?: string) {
    if (!projectId) return;
    const project = await this.prisma.project.findFirst({
      where: {
        id: projectId,
        tenantId: user.tenantId,
        ...(user.role === Role.PROJECT_MANAGER ? { projectManagerId: user.userId } : {}),
      },
      select: { id: true },
    });
    if (!project) throw new NotFoundException('Project not found');
  }

  async createQuote(user: AuthenticatedUser, dto: CreateQuoteDto) {
    await this.checkProject(user, dto.projectId);
    if (user.role === Role.PROJECT_MANAGER && !dto.projectId) {
      throw new BadRequestException('Select one of your assigned projects.');
    }
    const existing = await this.prisma.quote.findUnique({
      where: {
        tenantId_quoteNumber: {
          tenantId: user.tenantId,
          quoteNumber: dto.quoteNumber,
        },
      },
    });
    if (existing) {
      throw new ConflictException(`Quote number "${dto.quoteNumber}" already exists`);
    }

    const computed = computeInvoiceTotals(dto.items);

    const quote = await this.prisma.quote.create({
      data: {
        tenantId: user.tenantId,
        projectId: dto.projectId,
        quoteNumber: dto.quoteNumber,
        clientName: dto.clientName,
        clientEmail: dto.clientEmail,
        status: QuoteStatus.DRAFT,
        validUntil: new Date(dto.validUntil),
        currency: dto.currency ?? 'INR',
        subtotalAmount: new Prisma.Decimal(computed.subtotalAmount),
        taxAmount: new Prisma.Decimal(computed.taxAmount),
        totalAmount: new Prisma.Decimal(computed.totalAmount),
        notes: dto.notes,
        createdBy: user.userId,
        updatedBy: user.userId,
        items: {
          create: computed.lines.map((line, index) => ({
            tenantId: user.tenantId,
            description: line.description,
            quantity: new Prisma.Decimal(line.quantityDecimal),
            unitPrice: new Prisma.Decimal(line.unitPriceDecimal),
            taxRatePercent: new Prisma.Decimal(line.taxRateDecimal),
            lineTotal: new Prisma.Decimal(line.lineTotalDecimal),
            sortOrder: index,
          })),
        },
      },
      include: { items: { orderBy: { sortOrder: 'asc' } } },
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'QUOTE_CREATED',
      entityType: 'QUOTE',
      entityId: quote.id,
      metadata: { quoteNumber: quote.quoteNumber, totalAmount: computed.totalAmount },
    });

    return quote;
  }

  async findAllQuotes(tenantId: string, query: ListQuotesQueryDto, managerId?: string) {
    const page = query.page ?? 1;
    const limit = query.limit ?? 20;
    const where: Prisma.QuoteWhereInput = {
      tenantId,
      ...(managerId ? { project: { tenantId, projectManagerId: managerId } } : {}),
      ...(query.status ? { status: query.status } : {}),
      ...(query.search
        ? {
            OR: [
              { quoteNumber: { contains: query.search, mode: 'insensitive' } },
              { clientName: { contains: query.search, mode: 'insensitive' } },
            ],
          }
        : {}),
    };

    const [items, total] = await Promise.all([
      this.prisma.quote.findMany({
        where,
        include: { items: { orderBy: { sortOrder: 'asc' } } },
        orderBy: { createdAt: 'desc' },
        skip: (page - 1) * limit,
        take: limit,
      }),
      this.prisma.quote.count({ where }),
    ]);

    return {
      items,
      meta: { total, page, limit, totalPages: Math.ceil(total / limit) },
    };
  }

  async findOneQuote(tenantId: string, id: string, managerId?: string) {
    const quote = await this.prisma.quote.findFirst({
      where: { id, tenantId, ...(managerId ? { project: { tenantId, projectManagerId: managerId } } : {}) },
      include: { items: { orderBy: { sortOrder: 'asc' } } },
    });
    if (!quote) {
      throw new NotFoundException('Quote not found');
    }
    return quote;
  }

  async updateQuoteStatus(user: AuthenticatedUser, id: string, status: QuoteStatus) {
    const manager = user.role === Role.PROJECT_MANAGER ? user.userId : undefined;
    const quote = await this.findOneQuote(user.tenantId, id, manager);
    if (quote.status === QuoteStatus.CONVERTED || status === QuoteStatus.CONVERTED) {
      throw new BadRequestException('Use quote conversion to create the linked invoice.');
    }
    const updated = await this.prisma.quote.update({
      where: { id, tenantId: user.tenantId, status: quote.status },
      data: { status, updatedBy: user.userId },
      include: { items: { orderBy: { sortOrder: 'asc' } } },
    }).catch((error) => {
      if (error instanceof Prisma.PrismaClientKnownRequestError && error.code === 'P2025') {
        throw new ConflictException('The quote changed. Refresh and try again.');
      }
      throw error;
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'QUOTE_STATUS_UPDATED',
      entityType: 'QUOTE',
      entityId: id,
      metadata: { from: quote.status, to: status },
    });

    return updated;
  }

  async convertQuoteToInvoice(user: AuthenticatedUser, id: string) {
    const quote = await this.findOneQuote(user.tenantId, id);
    if (quote.status === QuoteStatus.CONVERTED) {
      throw new BadRequestException('Quote is already converted to an invoice');
    }
    if (quote.status === QuoteStatus.REJECTED || quote.status === QuoteStatus.EXPIRED) {
      throw new BadRequestException(`Cannot convert a ${quote.status} quote`);
    }

    const invoiceNumber = `INV-${quote.quoteNumber.replace(/^QT-?/i, '')}-${Date.now().toString().slice(-4)}`;
    const dueDate = new Date(Date.now() + 14 * 24 * 60 * 60 * 1000);

    const invoice = await this.prisma.$transaction(async (tx) => {
      const claimed = await tx.quote.updateMany({
        where: { id: quote.id, tenantId: user.tenantId, status: quote.status },
        data: { status: QuoteStatus.CONVERTED, updatedBy: user.userId },
      });
      if (!claimed.count) throw new ConflictException('The quote changed. Refresh and try again.');
      const created = await tx.invoice.create({
        data: {
          tenantId: user.tenantId,
          projectId: quote.projectId,
          invoiceNumber,
          clientName: quote.clientName,
          clientEmail: quote.clientEmail,
          status: InvoiceStatus.DRAFT,
          dueDate,
          currency: quote.currency,
          subtotalAmount: quote.subtotalAmount,
          taxAmount: quote.taxAmount,
          totalAmount: quote.totalAmount,
          paidAmount: new Prisma.Decimal('0.00'),
          notes: quote.notes ? `Converted from ${quote.quoteNumber}. ${quote.notes}` : `Converted from ${quote.quoteNumber}`,
          createdBy: user.userId,
          updatedBy: user.userId,
          items: {
            create: quote.items.map((item) => ({
              tenantId: user.tenantId,
              description: item.description,
              quantity: item.quantity,
              unitPrice: item.unitPrice,
              taxRatePercent: item.taxRatePercent,
              lineTotal: item.lineTotal,
              sortOrder: item.sortOrder,
            })),
          },
        },
        include: { items: { orderBy: { sortOrder: 'asc' } }, payments: true },
      });

      await tx.quote.update({
        where: { id: quote.id },
        data: {
          status: QuoteStatus.CONVERTED,
          convertedInvoiceId: created.id,
          updatedBy: user.userId,
        },
      });

      return created;
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'QUOTE_CONVERTED_TO_INVOICE',
      entityType: 'QUOTE',
      entityId: quote.id,
      metadata: { invoiceId: invoice.id, invoiceNumber: invoice.invoiceNumber },
    });

    return invoice;
  }

  // ==========================================================================
  // VENDOR BILLS (ACCOUNTS PAYABLE)
  // ==========================================================================

  async createVendorBill(user: AuthenticatedUser, dto: CreateVendorBillDto) {
    await this.checkProject(user, dto.projectId);
    const existing = await this.prisma.vendorBill.findUnique({
      where: {
        tenantId_billNumber: {
          tenantId: user.tenantId,
          billNumber: dto.billNumber,
        },
      },
    });
    if (existing) {
      throw new ConflictException(`Vendor bill "${dto.billNumber}" already exists`);
    }

    const subtotal = dto.subtotalAmount;
    const tax = dto.taxAmount ?? '0.00';
    if (compareMoney(subtotal, '0') <= 0) {
      throw new BadRequestException('Vendor bill subtotal must be greater than zero');
    }
    const total = addMoney(subtotal, tax);

    const bill = await this.prisma.vendorBill.create({
      data: {
        tenantId: user.tenantId,
        projectId: dto.projectId,
        billNumber: dto.billNumber,
        vendorName: dto.vendorName,
        vendorEmail: dto.vendorEmail,
        status: VendorBillStatus.DRAFT,
        dueDate: new Date(dto.dueDate),
        currency: dto.currency ?? 'INR',
        subtotalAmount: new Prisma.Decimal(subtotal),
        taxAmount: new Prisma.Decimal(tax),
        totalAmount: new Prisma.Decimal(total),
        paidAmount: new Prisma.Decimal('0.00'),
        notes: dto.notes,
        createdBy: user.userId,
        updatedBy: user.userId,
      },
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'VENDOR_BILL_CREATED',
      entityType: 'VENDOR_BILL',
      entityId: bill.id,
      metadata: { billNumber: bill.billNumber, totalAmount: total },
    });

    return bill;
  }

  async findAllVendorBills(tenantId: string, query: ListVendorBillsQueryDto) {
    const page = query.page ?? 1;
    const limit = query.limit ?? 20;
    const where: Prisma.VendorBillWhereInput = {
      tenantId,
      ...(query.status ? { status: query.status } : {}),
      ...(query.search
        ? {
            OR: [
              { billNumber: { contains: query.search, mode: 'insensitive' } },
              { vendorName: { contains: query.search, mode: 'insensitive' } },
            ],
          }
        : {}),
    };

    const [items, total] = await Promise.all([
      this.prisma.vendorBill.findMany({
        where,
        orderBy: { dueDate: 'asc' },
        skip: (page - 1) * limit,
        take: limit,
      }),
      this.prisma.vendorBill.count({ where }),
    ]);

    return {
      items,
      meta: { total, page, limit, totalPages: Math.ceil(total / limit) },
    };
  }

  async findOneVendorBill(tenantId: string, id: string) {
    const bill = await this.prisma.vendorBill.findFirst({
      where: { id, tenantId },
    });
    if (!bill) {
      throw new NotFoundException('Vendor bill not found');
    }
    return bill;
  }

  async updateVendorBillStatus(
    user: AuthenticatedUser,
    id: string,
    status: VendorBillStatus,
  ) {
    const bill = await this.findOneVendorBill(user.tenantId, id);
    const updated = await this.prisma.vendorBill.update({
      where: { id },
      data: { status, updatedBy: user.userId },
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'VENDOR_BILL_STATUS_UPDATED',
      entityType: 'VENDOR_BILL',
      entityId: id,
      metadata: { from: bill.status, to: status },
    });

    return updated;
  }

  async payVendorBill(user: AuthenticatedUser, id: string, dto: PayVendorBillDto) {
    const bill = await this.findOneVendorBill(user.tenantId, id);
    if (bill.status !== VendorBillStatus.APPROVED) {
      throw new BadRequestException(
        `Vendor bill must be APPROVED before payment (current: ${bill.status})`,
      );
    }
    if (compareMoney(dto.amount, '0') <= 0) {
      throw new BadRequestException('Payment amount must be greater than zero');
    }

    const newPaid = addMoney(bill.paidAmount.toString(), dto.amount);
    if (compareMoney(newPaid, bill.totalAmount.toString()) > 0) {
      throw new BadRequestException('Payment exceeds vendor bill total');
    }

    const fullyPaid = compareMoney(newPaid, bill.totalAmount.toString()) === 0;
    const updated = await this.prisma.vendorBill.update({
      where: { id },
      data: {
        paidAmount: new Prisma.Decimal(newPaid),
        status: fullyPaid ? VendorBillStatus.PAID : bill.status,
        updatedBy: user.userId,
      },
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'VENDOR_BILL_PAID',
      entityType: 'VENDOR_BILL',
      entityId: id,
      metadata: { amount: dto.amount, newPaid, fullyPaid },
    });

    return updated;
  }

  // ==========================================================================
  // TAX CODES
  // ==========================================================================

  async createTaxCode(user: AuthenticatedUser, dto: CreateTaxCodeDto) {
    const existing = await this.prisma.taxCode.findUnique({
      where: {
        tenantId_code: { tenantId: user.tenantId, code: dto.code.toUpperCase() },
      },
    });
    if (existing) {
      throw new ConflictException(`Tax code "${dto.code}" already exists`);
    }

    if (dto.isDefault) {
      await this.prisma.taxCode.updateMany({
        where: { tenantId: user.tenantId, isDefault: true },
        data: { isDefault: false },
      });
    }

    const taxCode = await this.prisma.taxCode.create({
      data: {
        tenantId: user.tenantId,
        code: dto.code.toUpperCase(),
        name: dto.name,
        ratePercent: new Prisma.Decimal(dto.ratePercent),
        isDefault: Boolean(dto.isDefault),
      },
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'TAX_CODE_CREATED',
      entityType: 'TAX_CODE',
      entityId: taxCode.id,
      metadata: { code: taxCode.code, ratePercent: dto.ratePercent },
    });

    return taxCode;
  }

  async findAllTaxCodes(tenantId: string) {
    const items = await this.prisma.taxCode.findMany({
      where: { tenantId, isActive: true },
      orderBy: [{ isDefault: 'desc' }, { code: 'asc' }],
    });
    return { items };
  }

  async updateTaxCode(user: AuthenticatedUser, id: string, dto: UpdateTaxCodeDto) {
    const existing = await this.prisma.taxCode.findFirst({
      where: { id, tenantId: user.tenantId },
    });
    if (!existing) {
      throw new NotFoundException('Tax code not found');
    }

    return this.prisma.$transaction(async tx => {
      if (dto.isDefault) {
        await tx.taxCode.updateMany({
          where: { tenantId: user.tenantId, isDefault: true },
          data: { isDefault: false },
        });
      }

      const updated = await tx.taxCode.update({
        where: { id },
        data: {
          ...(dto.name !== undefined ? { name: dto.name } : {}),
          ...(dto.ratePercent !== undefined
            ? { ratePercent: new Prisma.Decimal(dto.ratePercent) }
            : {}),
          ...(dto.isDefault !== undefined ? { isDefault: dto.isDefault } : {}),
          ...(dto.isActive !== undefined ? { isActive: dto.isActive } : {}),
        },
      });
      await this.auditService.log({
        tenantId: user.tenantId, actorId: user.userId, action: 'TAX_CODE_UPDATED',
        entityType: 'TAX_CODE', entityId: id, metadata: { code: updated.code },
      }, tx);
      return updated;
    });
  }

  async deleteTaxCode(user: AuthenticatedUser, id: string) {
    const existing = await this.prisma.taxCode.findFirst({
      where: { id, tenantId: user.tenantId },
    });
    if (!existing) {
      throw new NotFoundException('Tax code not found');
    }
    return this.prisma.$transaction(async tx => {
      await tx.taxCode.delete({ where: { id } });
      await this.auditService.log({
        tenantId: user.tenantId, actorId: user.userId, action: 'TAX_CODE_DELETED',
        entityType: 'TAX_CODE', entityId: id, metadata: { code: existing.code },
      }, tx);
      return { deleted: true };
    });
  }
}
