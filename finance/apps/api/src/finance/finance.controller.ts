import {
  Body,
  Controller,
  Delete,
  Get,
  Header,
  Headers,
  Param,
  ParseUUIDPipe,
  Patch,
  Post,
  Query,
  Res,
  UseGuards,
} from '@nestjs/common';
import { requireBridgeSecret } from '../bridge/bridge-auth';
import { ApiBearerAuth, ApiOperation, ApiTags } from '@nestjs/swagger';
import { Role } from '@prisma/client';
import { Response } from 'express';
import { JwtAuthGuard } from '../common/guards/jwt-auth.guard';
import { RolesGuard } from '../common/guards/roles.guard';
import { Roles } from '../common/decorators/roles.decorator';
import { AuthenticatedUser, CurrentUser } from '../common/decorators/current-user.decorator';
import { FinanceService } from './finance.service';
import {
  AddInvoiceItemDto,
  CreateExpenseDto,
  CreateInvoiceDto,
  CreateOrderInvoiceDto,
  CreateQuoteDto,
  CreateTaxCodeDto,
  CreateVendorBillDto,
  ImportCsvDto,
  ListExpensesQueryDto,
  ListInvoicesQueryDto,
  ListQuotesQueryDto,
  ListVendorBillsQueryDto,
  PayVendorBillDto,
  RecordPaymentDto,
  UpdateInvoiceStatusDto,
  UpdateQuoteStatusDto,
  UpdateTaxCodeDto,
  UpdateVendorBillStatusDto,
} from './dto/finance.dto';

@ApiTags('Finance (Invoices & Expenses)')
@ApiBearerAuth()
@UseGuards(JwtAuthGuard, RolesGuard)
@Controller('finance')
export class FinanceController {
  constructor(private readonly financeService: FinanceService) {}

  @Post('invoices')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @ApiOperation({ summary: 'Create an invoice with line items and deterministic totals' })
  createInvoice(@CurrentUser() user: AuthenticatedUser, @Body() dto: CreateInvoiceDto) {
    return this.financeService.createInvoice(user, dto);
  }

  @Post('invoices/from-sales-order')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  createOrderInvoice(@CurrentUser() user: AuthenticatedUser, @Body() dto: CreateOrderInvoiceDto,
                     @Headers('x-opstwin-bridge') presented = '') {
    requireBridgeSecret(presented);
    return this.financeService.createOrderInvoice(user, dto);
  }

  @Get('invoices')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER, Role.PROJECT_MANAGER)
  @ApiOperation({ summary: 'List invoices with pagination and filters' })
  findAllInvoices(
    @CurrentUser() user: AuthenticatedUser,
    @Query() query: ListInvoicesQueryDto,
  ) {
    return this.financeService.findAllInvoices(user.tenantId, query, user.role === Role.PROJECT_MANAGER ? user.userId : undefined);
  }

  @Get('invoices/export')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @Header('Content-Type', 'text/csv')
  @ApiOperation({ summary: 'Export all tenant invoices as CSV' })
  async exportInvoices(@CurrentUser() user: AuthenticatedUser, @Res() res: Response) {
    const csv = await this.financeService.exportInvoicesCsv(user.tenantId);
    res.setHeader('Content-Disposition', 'attachment; filename="invoices-export.csv"');
    res.send(csv);
  }

  @Get('invoices/:id')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER, Role.PROJECT_MANAGER)
  @ApiOperation({ summary: 'Get invoice details with items and payment records' })
  findOneInvoice(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
  ) {
    return this.financeService.findOneInvoice(user.tenantId, id, user.role === Role.PROJECT_MANAGER ? user.userId : undefined);
  }

  @Get('invoices/:id/export')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @Header('Content-Type', 'text/csv')
  @ApiOperation({ summary: 'Export a single invoice with line items as CSV' })
  async exportSingleInvoice(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
    @Res() res: Response,
  ) {
    const csv = await this.financeService.exportSingleInvoiceCsv(user.tenantId, id);
    res.setHeader('Content-Disposition', `attachment; filename="invoice-${id}.csv"`);
    res.send(csv);
  }

  @Post('invoices/:id/items')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @ApiOperation({ summary: 'Add a line item to an invoice and recalculate totals' })
  addInvoiceItem(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
    @Body() dto: AddInvoiceItemDto,
  ) {
    return this.financeService.addInvoiceItem(user, id, dto);
  }

  @Patch('invoices/:id/status')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @ApiOperation({ summary: 'Update invoice status (e.g. SENT, VOID)' })
  updateInvoiceStatus(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
    @Body() dto: UpdateInvoiceStatusDto,
  ) {
    return this.financeService.updateInvoiceStatus(user, id, dto.status);
  }

  @Post('invoices/:id/payments')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @ApiOperation({ summary: 'Record a payment against an invoice and update payment status' })
  recordPayment(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
    @Body() dto: RecordPaymentDto,
  ) {
    return this.financeService.recordPayment(user, id, dto);
  }

  @Post('expenses')
  @ApiOperation({ summary: 'Record an expense' })
  createExpense(@CurrentUser() user: AuthenticatedUser, @Body() dto: CreateExpenseDto) {
    return this.financeService.createExpense(user, dto);
  }

  @Get('expenses')
  @ApiOperation({ summary: 'List expenses (employees see own; finance/managers see all)' })
  findAllExpenses(
    @CurrentUser() user: AuthenticatedUser,
    @Query() query: ListExpensesQueryDto,
  ) {
    return this.financeService.findAllExpenses(user, query);
  }

  @Get('expenses/:id')
  @ApiOperation({ summary: 'Get expense details' })
  findOneExpense(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
  ) {
    return this.financeService.findOneExpense(user, id);
  }

  @Post('expenses/:id/reimburse')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @ApiOperation({ summary: 'Mark an approved expense as reimbursed' })
  reimburseExpense(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
  ) {
    return this.financeService.reimburseExpense(user, id);
  }

  @Post('invoices/check-overdue')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @ApiOperation({ summary: 'Mark past-due invoices as OVERDUE and notify finance' })
  checkOverdueInvoices(@CurrentUser() user: AuthenticatedUser) {
    return this.financeService.checkOverdueInvoices(user);
  }

  @Post('invoices/import')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @ApiOperation({ summary: 'Bulk import invoices from CSV with row-level validation' })
  importInvoicesCsv(@CurrentUser() user: AuthenticatedUser, @Body() dto: ImportCsvDto) {
    return this.financeService.importInvoicesCsv(user, dto.csvContent);
  }

  @Post('expenses/import')
  @ApiOperation({ summary: 'Bulk import draft expenses from CSV with row-level validation' })
  importExpensesCsv(@CurrentUser() user: AuthenticatedUser, @Body() dto: ImportCsvDto) {
    return this.financeService.importExpensesCsv(user, dto.csvContent);
  }

  // ---- Quotes ----

  @Post('quotes')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER, Role.PROJECT_MANAGER)
  @ApiOperation({ summary: 'Create a customer quote/estimate' })
  createQuote(@CurrentUser() user: AuthenticatedUser, @Body() dto: CreateQuoteDto) {
    return this.financeService.createQuote(user, dto);
  }

  @Get('quotes')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER, Role.PROJECT_MANAGER)
  @ApiOperation({ summary: 'List quotes with pagination and filters' })
  findAllQuotes(
    @CurrentUser() user: AuthenticatedUser,
    @Query() query: ListQuotesQueryDto,
  ) {
    return this.financeService.findAllQuotes(user.tenantId, query, user.role === Role.PROJECT_MANAGER ? user.userId : undefined);
  }

  @Get('quotes/:id')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER, Role.PROJECT_MANAGER)
  @ApiOperation({ summary: 'Get quote details' })
  findOneQuote(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
  ) {
    return this.financeService.findOneQuote(user.tenantId, id, user.role === Role.PROJECT_MANAGER ? user.userId : undefined);
  }

  @Patch('quotes/:id/status')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER, Role.PROJECT_MANAGER)
  @ApiOperation({ summary: 'Update quote status' })
  updateQuoteStatus(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
    @Body() dto: UpdateQuoteStatusDto,
  ) {
    return this.financeService.updateQuoteStatus(user, id, dto.status);
  }

  @Post('quotes/:id/convert')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @ApiOperation({ summary: 'Convert an accepted/draft quote into a draft invoice' })
  convertQuoteToInvoice(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
  ) {
    return this.financeService.convertQuoteToInvoice(user, id);
  }

  // ---- Vendor Bills ----

  @Post('vendor-bills')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER, Role.DEPARTMENT_MANAGER)
  @ApiOperation({ summary: 'Create a vendor bill (accounts payable)' })
  createVendorBill(@CurrentUser() user: AuthenticatedUser, @Body() dto: CreateVendorBillDto) {
    return this.financeService.createVendorBill(user, dto);
  }

  @Get('vendor-bills')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER, Role.DEPARTMENT_MANAGER)
  @ApiOperation({ summary: 'List vendor bills' })
  findAllVendorBills(
    @CurrentUser() user: AuthenticatedUser,
    @Query() query: ListVendorBillsQueryDto,
  ) {
    return this.financeService.findAllVendorBills(user.tenantId, query);
  }

  @Get('vendor-bills/:id')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER, Role.DEPARTMENT_MANAGER)
  @ApiOperation({ summary: 'Get vendor bill details' })
  findOneVendorBill(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
  ) {
    return this.financeService.findOneVendorBill(user.tenantId, id);
  }

  @Patch('vendor-bills/:id/status')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @ApiOperation({ summary: 'Update vendor bill status' })
  updateVendorBillStatus(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
    @Body() dto: UpdateVendorBillStatusDto,
  ) {
    return this.financeService.updateVendorBillStatus(user, id, dto.status);
  }

  @Post('vendor-bills/:id/pay')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @ApiOperation({ summary: 'Record payment against an approved vendor bill' })
  payVendorBill(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
    @Body() dto: PayVendorBillDto,
  ) {
    return this.financeService.payVendorBill(user, id, dto);
  }

  // ---- Tax Codes ----

  @Post('tax-codes')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @ApiOperation({ summary: 'Create a reusable tax code' })
  createTaxCode(@CurrentUser() user: AuthenticatedUser, @Body() dto: CreateTaxCodeDto) {
    return this.financeService.createTaxCode(user, dto);
  }

  @Get('tax-codes')
  @ApiOperation({ summary: 'List active tax codes for current tenant' })
  findAllTaxCodes(@CurrentUser() user: AuthenticatedUser) {
    return this.financeService.findAllTaxCodes(user.tenantId);
  }

  @Patch('tax-codes/:id')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @ApiOperation({ summary: 'Update a tax code' })
  updateTaxCode(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
    @Body() dto: UpdateTaxCodeDto,
  ) {
    return this.financeService.updateTaxCode(user, id, dto);
  }

  @Delete('tax-codes/:id')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER)
  @ApiOperation({ summary: 'Delete a tax code' })
  deleteTaxCode(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
  ) {
    return this.financeService.deleteTaxCode(user, id);
  }
}
