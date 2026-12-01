import { Injectable } from '@nestjs/common';
import {
  ApprovalEntityType,
  ApprovalStatus,
  ExpenseStatus,
  InvoiceStatus,
  Prisma,
  VendorBillStatus,
  Role,
} from '@prisma/client';
import Decimal from 'decimal.js';
import { PrismaService } from '../prisma/prisma.service';
import { AuthenticatedUser } from '../common/decorators/current-user.decorator';

@Injectable()
export class DashboardService {
  constructor(private readonly prisma: PrismaService) {}

  private canReview(user: AuthenticatedUser): boolean {
    const roles: Role[] = [
      Role.COMPANY_OWNER,
      Role.COMPANY_ADMIN,
      Role.FINANCE_USER,
      Role.DEPARTMENT_MANAGER,
    ];
    return roles.includes(user.role);
  }

  private invoiceScope(user: AuthenticatedUser): Prisma.InvoiceWhereInput | null {
    if (user.role === Role.PROJECT_MANAGER) {
      return { project: { projectManagerId: user.userId } };
    }
    return this.canReview(user) && user.role !== Role.DEPARTMENT_MANAGER ? {} : null;
  }

  async getWorkspace(user: AuthenticatedUser) {
    const tenantId = user.tenantId;
    const invoices = this.invoiceScope(user);
    const [summary, report, quotations, bills, journals] = await Promise.all([
      this.getSummary(user),
      this.getOperationalReports(user),
      invoices && this.prisma.quote.count({ where: {
        tenantId, ...(user.role === Role.PROJECT_MANAGER ? { project: { projectManagerId: user.userId } } : {}),
      } }),
      this.canReview(user) ? this.prisma.vendorBill.count({
        where: { tenantId, status: { in: [VendorBillStatus.PENDING_APPROVAL, VendorBillStatus.APPROVED] } },
      }) : null,
      invoices && user.role !== Role.PROJECT_MANAGER ? this.prisma.ledgerJournal.count({ where: { tenantId } }) : null,
    ]);
    return { ...summary, ...report, quotations, bills, journals };
  }

  /** Finance & approvals summary used by the Overview page. */
  async getSummary(user: AuthenticatedUser) {
    const now = new Date();
    const tenantId = user.tenantId;
    const canReview = this.canReview(user);
    const invoiceScope = this.invoiceScope(user);
    const pending = { tenantId, status: ApprovalStatus.PENDING, ...(!canReview ? { requesterId: user.userId } : {}) };
    const { defaultCurrency: currency } = await this.prisma.tenant.findUniqueOrThrow({
      where: { id: tenantId }, select: { defaultCurrency: true },
    });
    const outstanding = { tenantId, currency, ...invoiceScope,
      status: { in: [InvoiceStatus.SENT, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.OVERDUE] } };

    const [pendingApprovals, outstandingInvoices, unreadNotificationsCount, receivables, pendingApprovalsCount] =
      await Promise.all([
        this.prisma.approvalRequest.findMany({
          where: pending,
          include: { requester: { select: { id: true, fullName: true } } },
          orderBy: { createdAt: 'desc' },
          take: 10,
        }),
        invoiceScope
          ? this.prisma.invoice.findMany({
              where: {
                tenantId,
                ...invoiceScope,
                status: {
                  in: [
                    InvoiceStatus.SENT,
                    InvoiceStatus.PARTIALLY_PAID,
                    InvoiceStatus.OVERDUE,
                  ],
                },
              },
              orderBy: { dueDate: 'asc' },
              take: 10,
            })
          : Promise.resolve([]),
        this.prisma.notification.count({
          where: { tenantId, recipientId: user.userId, isRead: false },
        }),
        invoiceScope
          ? this.prisma.invoice.aggregate({ where: outstanding, _sum: { totalAmount: true, paidAmount: true }, _count: true })
          : Promise.resolve(null),
        this.prisma.approvalRequest.count({ where: pending }),
      ]);

    const expenseIds = pendingApprovals.filter(a => a.entityType === ApprovalEntityType.EXPENSE).map(a => a.entityId);
    const billIds = pendingApprovals.filter(a => a.entityType === ApprovalEntityType.VENDOR_BILL).map(a => a.entityId);
    const [linkedExpenses, linkedBills] = await Promise.all([
      expenseIds.length ? this.prisma.expense.findMany({
        where: { tenantId, id: { in: expenseIds } },
        select: { id: true, title: true, amount: true, currency: true, category: true },
      }) : [],
      billIds.length ? this.prisma.vendorBill.findMany({
        where: { tenantId, id: { in: billIds } },
        select: { id: true, vendorName: true, billNumber: true, totalAmount: true, currency: true },
      }) : [],
    ]);
    const expenseMap = new Map(linkedExpenses.map(e => [e.id, e]));
    const billMap = new Map(linkedBills.map(b => [b.id, b]));
    const pendingWithDetails = pendingApprovals.map(a => ({
      ...a, expense: expenseMap.get(a.entityId) ?? null, bill: billMap.get(a.entityId) ?? null,
    }));

    const totalOutstandingAmount = new Decimal(receivables?._sum.totalAmount?.toString() ?? '0')
      .minus(receivables?._sum.paidAmount?.toString() ?? '0').toFixed(2);

    return {
      generatedAt: now.toISOString(),
      currency,
      kpis: {
        pendingApprovalsCount,
        outstandingInvoicesCount: receivables?._count ?? 0,
        totalOutstandingAmount,
        unreadNotificationsCount,
      },
      pendingApprovals: pendingWithDetails,
      outstandingInvoices: outstandingInvoices.map(invoice => ({
        id: invoice.id, clientName: invoice.clientName, invoiceNumber: invoice.invoiceNumber, dueDate: invoice.dueDate,
        currency: invoice.currency, status: invoice.status, totalAmount: invoice.totalAmount, paidAmount: invoice.paidAmount,
        balanceAmount: invoice.totalAmount.minus(invoice.paidAmount).toFixed(2),
      })),
    };
  }

  /** Deterministic financial report: invoicing, collections and expenses. */
  async getOperationalReports(user: AuthenticatedUser) {
    const tenantId = user.tenantId;
    const now = new Date();
    const { defaultCurrency: currency } = await this.prisma.tenant.findUniqueOrThrow({
      where: { id: tenantId }, select: { defaultCurrency: true },
    });

    const invoiceScope = this.invoiceScope(user);
    const [invoices, expenses] = await Promise.all([
      invoiceScope ? this.prisma.invoice.aggregate({
        where: { tenantId, currency, ...invoiceScope, status: { not: InvoiceStatus.VOID } },
        _sum: { totalAmount: true, paidAmount: true },
      }) : null,
      this.prisma.expense.groupBy({
        by: ['category', 'status'],
        where: { tenantId, currency, ...(!this.canReview(user) ? { submittedById: user.userId } : {}) },
        orderBy: [{ category: 'asc' }, { status: 'asc' }],
        _sum: { amount: true },
      }),
    ]);

    const totalInvoiced = new Decimal(invoices?._sum.totalAmount?.toString() ?? '0');
    const totalCollected = new Decimal(invoices?._sum.paidAmount?.toString() ?? '0');
    let totalApprovedExpenses = new Decimal(0);
    let totalPendingExpenses = new Decimal(0);
    const byCategory = new Map<string, Decimal>();

    for (const { category, status, _sum } of expenses) {
      const amount = _sum.amount?.toString() ?? '0';
      if (status === ExpenseStatus.APPROVED || status === ExpenseStatus.REIMBURSED) {
        totalApprovedExpenses = totalApprovedExpenses.plus(amount);
      } else if (status === ExpenseStatus.PENDING_APPROVAL) {
        totalPendingExpenses = totalPendingExpenses.plus(amount);
      }
      byCategory.set(category, (byCategory.get(category) ?? new Decimal(0)).plus(amount));
    }

    return {
      generatedAt: now.toISOString(),
      currency,
      financialSummary: {
        ...(invoiceScope ? {
          totalInvoiced: totalInvoiced.toFixed(2),
          totalCollected: totalCollected.toFixed(2),
          totalOutstanding: totalInvoiced.minus(totalCollected).toFixed(2),
        } : {}),
        totalApprovedExpenses: totalApprovedExpenses.toFixed(2),
        totalPendingExpenses: totalPendingExpenses.toFixed(2),
      },
      expensesByCategory: [...byCategory.entries()].map(([category, amount]) => ({
        category,
        amount: amount.toFixed(2),
      })),
    };
  }
}
