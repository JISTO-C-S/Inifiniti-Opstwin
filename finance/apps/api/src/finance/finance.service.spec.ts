import { BadRequestException } from '@nestjs/common';
import { InvoiceStatus, Prisma, Role } from '@prisma/client';
import { FinanceService } from './finance.service';

describe('FinanceService', () => {
  const tenantId = '11111111-1111-4111-8111-111111111111';
  const financeUser = {
    userId: 'fin-1',
    tenantId,
    role: Role.FINANCE_USER,
    email: 'finance@acme.in',
    fullName: 'Rohan Sharma',
  };

  let prisma: any;
  let auditService: any;
  let notificationsService: any;
  let service: FinanceService;

  beforeEach(() => {
    prisma = {
      invoice: {
        findUnique: jest.fn(),
        findFirst: jest.fn(),
        findMany: jest.fn(),
        create: jest.fn(),
        update: jest.fn(),
        count: jest.fn(),
      },
      paymentRecord: { findUnique: jest.fn(), create: jest.fn() },
      project: { findFirst: jest.fn() },
      $transaction: jest.fn((cb) => cb(prisma)),
    };
    auditService = { log: jest.fn() };
    notificationsService = { create: jest.fn() };

    service = new FinanceService(prisma, auditService, notificationsService);
  });

  it('creates an invoice with deterministic decimal totals', async () => {
    prisma.invoice.findUnique.mockResolvedValue(null);
    prisma.invoice.create.mockImplementation(({ data }: any) => Promise.resolve({ id: 'inv-1', ...data }));

    const result = await service.createInvoice(financeUser, {
      invoiceNumber: 'INV-2026-010',
      clientName: 'Kaveri Capital',
      dueDate: '2026-12-15T00:00:00Z',
      items: [
        { description: 'Phase 1', quantity: '2', unitPrice: '50000.00', taxRatePercent: '18' },
      ],
    });

    expect((result.subtotalAmount as Prisma.Decimal).toString()).toBe('100000');
    expect((result.taxAmount as Prisma.Decimal).toString()).toBe('18000');
    expect((result.totalAmount as Prisma.Decimal).toString()).toBe('118000');
  });

  it('transitions invoice to PARTIALLY_PAID then PAID and rejects overpayment', async () => {
    prisma.paymentRecord.findUnique.mockResolvedValue(null);
    prisma.invoice.findFirst.mockResolvedValue({
      id: 'inv-1',
      tenantId,
      invoiceNumber: 'INV-1',
      clientName: 'Kaveri Capital',
      currency: 'INR',
      status: InvoiceStatus.SENT,
      totalAmount: new Prisma.Decimal('1000.00'),
      paidAmount: new Prisma.Decimal('400.00'),
      createdBy: financeUser.userId,
    });
    prisma.invoice.update.mockResolvedValue({
      id: 'inv-1',
      status: InvoiceStatus.PAID,
      paidAmount: new Prisma.Decimal('1000.00'),
    });

    const paid = await service.recordPayment(financeUser, 'inv-1', {
      amount: '600.00',
      paymentMethod: 'UPI',
    });

    expect(paid.status).toBe(InvoiceStatus.PAID);
    expect(notificationsService.create).toHaveBeenCalled();

    await expect(
      service.recordPayment(financeUser, 'inv-1', {
        amount: '700.00',
        paymentMethod: 'UPI',
      }),
    ).rejects.toThrow(BadRequestException);
  });

  it('exports invoices to CSV with proper escaping', async () => {
    prisma.invoice.findMany.mockResolvedValue([
      {
        invoiceNumber: 'INV-001',
        clientName: 'Acme, Inc.',
        status: InvoiceStatus.SENT,
        issueDate: new Date('2026-11-01T00:00:00Z'),
        dueDate: new Date('2026-11-30T00:00:00Z'),
        currency: 'INR',
        subtotalAmount: new Prisma.Decimal('100.00'),
        taxAmount: new Prisma.Decimal('18.00'),
        totalAmount: new Prisma.Decimal('118.00'),
        paidAmount: new Prisma.Decimal('0.00'),
      },
    ]);

    const csv = await service.exportInvoicesCsv(tenantId);
    expect(csv).toContain('Invoice Number,Client Name,Status');
    expect(csv).toContain('INV-001,"Acme, Inc.",SENT');
  });

  it('marks an APPROVED expense as REIMBURSED', async () => {
    prisma.expense = {
      findFirst: jest.fn().mockResolvedValue({
        id: 'exp-1',
        tenantId,
        submittedById: 'emp-1',
        title: 'Travel',
        currency: 'INR',
        amount: new Prisma.Decimal('1500.00'),
        status: 'APPROVED',
      }),
      update: jest.fn().mockResolvedValue({ id: 'exp-1', status: 'REIMBURSED' }),
    };

    const res = await service.reimburseExpense(financeUser, 'exp-1');
    expect(res.status).toBe('REIMBURSED');
    expect(notificationsService.create).toHaveBeenCalled();
  });

  it('imports expenses from CSV with row-level validation', async () => {
    prisma.project = { findFirst: jest.fn() };
    prisma.expense = {
      create: jest.fn().mockResolvedValue({ id: 'exp-csv-1', title: 'Cab' }),
    };

    const csv = [
      'title,category,amount,currency,expenseDate,notes',
      'Cab,TRAVEL,500.00,INR,2026-11-25,Airport',
      'BadRow,TRAVEL,,INR,invalid-date,Oops',
    ].join('\n');

    const res = await service.importExpensesCsv(financeUser, csv);
    expect(res.importedCount).toBe(1);
    expect(res.errorCount).toBe(1);
    expect(res.errors[0].row).toBe(3);
  });

  it('converts a quote into a draft invoice', async () => {
    prisma.quote = {
      findFirst: jest.fn().mockResolvedValue({
        id: 'qt-1',
        tenantId,
        quoteNumber: 'QT-001',
        clientName: 'Acme Client',
        clientEmail: 'client@acme.in',
        status: 'ACCEPTED',
        currency: 'INR',
        subtotalAmount: new Prisma.Decimal('1000.00'),
        taxAmount: new Prisma.Decimal('180.00'),
        totalAmount: new Prisma.Decimal('1180.00'),
        notes: 'Valid 14 days',
        items: [
          {
            description: 'Consulting',
            quantity: new Prisma.Decimal('1.00'),
            unitPrice: new Prisma.Decimal('1000.00'),
            taxRatePercent: new Prisma.Decimal('18.00'),
            lineTotal: new Prisma.Decimal('1180.00'),
            sortOrder: 0,
          },
        ],
      }),
      updateMany: jest.fn().mockResolvedValue({ count: 1 }),
      update: jest.fn().mockResolvedValue({ id: 'qt-1', status: 'CONVERTED' }),
    };
    prisma.invoice.create.mockResolvedValue({
      id: 'inv-from-qt',
      invoiceNumber: 'INV-001-1234',
      totalAmount: new Prisma.Decimal('1180.00'),
    });

    const inv = await service.convertQuoteToInvoice(financeUser, 'qt-1');
    expect(inv.id).toBe('inv-from-qt');
    expect(prisma.quote.update).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({ status: 'CONVERTED', convertedInvoiceId: 'inv-from-qt' }),
      }),
    );
  });
});
