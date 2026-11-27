import { Injectable } from '@nestjs/common';
import {
  ApprovalStatus,
  ExpenseStatus,
  InvoiceStatus,
  Role,
} from '@prisma/client';
import Decimal from 'decimal.js';
import { PrismaService } from '../prisma/prisma.service';
import { AuthenticatedUser } from '../common/decorators/current-user.decorator';

@Injectable()
export class DashboardService {
  constructor(private readonly prisma: PrismaService) {}

  private canSeeFinance(user: AuthenticatedUser): boolean {
    const roles: Role[] = [
      Role.COMPANY_OWNER,
      Role.COMPANY_ADMIN,
      Role.FINANCE_USER,
      Role.DEPARTMENT_MANAGER,
    ];
    return roles.includes(user.role);
  }

  /** Finance & approvals summary used by the Overview page. */
  async getSummary(user: AuthenticatedUser) {
    const now = new Date();
    const tenantId = user.tenantId;
    const canSeeFinance = this.canSeeFinance(user);

    const [pendingApprovals, outstandingInvoices, unreadNotificationsCount] =
      await Promise.all([
        this.prisma.approvalRequest.findMany({
          where: {
            tenantId,
            status: ApprovalStatus.PENDING,
            ...(!canSeeFinance ? { requesterId: user.userId } : {}),
          },
          include: { requester: { select: { id: true, fullName: true } } },
          orderBy: { createdAt: 'desc' },
          take: 10,
        }),
        canSeeFinance
          ? this.prisma.invoice.findMany({
              where: {
                tenantId,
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
      ]);

    const expenseIds = pendingApprovals.map((a) => a.entityId);
    const linkedExpenses = expenseIds.length
      ? await this.prisma.expense.findMany({
          where: { tenantId, id: { in: expenseIds } },
          select: { id: true, title: true, amount: true, currency: true, category: true },
        })
      : [];
    const expenseMap = new Map(linkedExpenses.map((e) => [e.id, e]));
    const pendingWithExpense = pendingApprovals.map((a) => ({
      ...a,
      expense: expenseMap.get(a.entityId) ?? null,
    }));

    const totalOutstandingAmount = outstandingInvoices
      .reduce(
        (acc, inv) =>
          acc.plus(
            new Decimal(inv.totalAmount.toString()).minus(inv.paidAmount.toString()),
          ),
        new Decimal(0),
      )
      .toFixed(2);

    return {
      generatedAt: now.toISOString(),
      kpis: {
        pendingApprovalsCount: pendingApprovals.length,
        outstandingInvoicesCount: outstandingInvoices.length,
        totalOutstandingAmount,
        unreadNotificationsCount,
      },
      pendingApprovals: pendingWithExpense,
      outstandingInvoices,
    };
  }

  /** Deterministic financial report: invoicing, collections and expenses. */
  async getOperationalReports(user: AuthenticatedUser) {
    const tenantId = user.tenantId;
    const now = new Date();

    const [invoices, expenses] = await Promise.all([
      this.prisma.invoice.findMany({
        where: { tenantId, status: { not: InvoiceStatus.VOID } },
        select: { totalAmount: true, paidAmount: true, status: true },
      }),
      this.prisma.expense.findMany({
        where: { tenantId },
        select: { amount: true, status: true, category: true },
      }),
    ]);

    const sum = (values: string[]) =>
      values.reduce((acc, v) => acc.plus(v), new Decimal(0)).toFixed(2);

    const totalInvoiced = sum(invoices.map((i) => i.totalAmount.toString()));
    const totalCollected = sum(invoices.map((i) => i.paidAmount.toString()));
    const totalApprovedExpenses = sum(
      expenses
        .filter(
          (e) =>
            e.status === ExpenseStatus.APPROVED ||
            e.status === ExpenseStatus.REIMBURSED,
        )
        .map((e) => e.amount.toString()),
    );
    const totalPendingExpenses = sum(
      expenses
        .filter((e) => e.status === ExpenseStatus.PENDING_APPROVAL)
        .map((e) => e.amount.toString()),
    );

    const byCategory = new Map<string, Decimal>();
    for (const e of expenses) {
      byCategory.set(
        e.category,
        (byCategory.get(e.category) ?? new Decimal(0)).plus(e.amount.toString()),
      );
    }

    return {
      generatedAt: now.toISOString(),
      financialSummary: {
        totalInvoiced,
        totalCollected,
        totalOutstanding: new Decimal(totalInvoiced).minus(totalCollected).toFixed(2),
        totalApprovedExpenses,
        totalPendingExpenses,
      },
      expensesByCategory: [...byCategory.entries()].map(([category, amount]) => ({
        category,
        amount: amount.toFixed(2),
      })),
    };
  }
}
