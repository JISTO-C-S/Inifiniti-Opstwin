import {
  BadRequestException,
  ForbiddenException,
  Injectable,
  NotFoundException,
} from '@nestjs/common';
import {
  ApprovalAction,
  ApprovalEntityType,
  ApprovalStatus,
  ExpenseStatus,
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
  CancelApprovalDto,
  CreateApprovalRuleDto,
  DecideApprovalDto,
  ListApprovalsQueryDto,
  SubmitExpenseApprovalDto,
} from './dto/approval.dto';

@Injectable()
export class ApprovalsService {
  constructor(
    private readonly prisma: PrismaService,
    private readonly auditService: AuditService,
    private readonly notificationsService: NotificationsService,
  ) {}

  // ==========================================================================
  // CONFIGURABLE APPROVAL RULES
  // ==========================================================================

  async createRule(user: AuthenticatedUser, dto: CreateApprovalRuleDto) {
    const rule = await this.prisma.approvalRule.create({
      data: {
        tenantId: user.tenantId,
        name: dto.name,
        entityType: dto.entityType,
        minAmount: new Prisma.Decimal(dto.minAmount ?? '0.00'),
        requiredRoles: dto.requiredRoles,
      },
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'APPROVAL_RULE_CREATED',
      entityType: 'APPROVAL_RULE',
      entityId: rule.id,
      metadata: {
        name: rule.name,
        entityType: rule.entityType,
        minAmount: rule.minAmount.toString(),
        requiredRoles: rule.requiredRoles,
      },
    });

    return rule;
  }

  async listRules(tenantId: string) {
    const items = await this.prisma.approvalRule.findMany({
      where: { tenantId, isActive: true },
      orderBy: [{ entityType: 'asc' }, { minAmount: 'desc' }],
    });
    return { items };
  }

  async deleteRule(user: AuthenticatedUser, id: string) {
    const existing = await this.prisma.approvalRule.findFirst({
      where: { id, tenantId: user.tenantId },
    });
    if (!existing) {
      throw new NotFoundException('Approval rule not found');
    }
    return this.prisma.$transaction(async tx => {
      await tx.approvalRule.delete({ where: { id } });
      await this.auditService.log({
        tenantId: user.tenantId, actorId: user.userId, action: 'APPROVAL_RULE_DELETED',
        entityType: 'APPROVAL_RULE', entityId: id,
      }, tx);
      return { deleted: true };
    });
  }

  private async resolveChainForEntity(
    tenantId: string,
    entityType: ApprovalEntityType,
    amount: string,
  ): Promise<Role[]> {
    const rules = (await this.prisma.approvalRule?.findMany?.({
      where: {
        tenantId,
        entityType,
        isActive: true,
        minAmount: { lte: new Prisma.Decimal(amount) },
      },
      orderBy: { minAmount: 'desc' },
      take: 1,
    })) ?? [];

    return rules.length > 0 ? rules[0].requiredRoles : [];
  }

  async submitExpense(
    user: AuthenticatedUser,
    expenseId: string,
    dto: SubmitExpenseApprovalDto,
  ) {
    const expense = await this.prisma.expense.findFirst({
      where: { id: expenseId, tenantId: user.tenantId },
    });
    if (!expense) {
      throw new NotFoundException('Expense not found');
    }
    if (
      expense.submittedById !== user.userId &&
      user.role !== Role.COMPANY_OWNER &&
      user.role !== Role.COMPANY_ADMIN &&
      user.role !== Role.FINANCE_USER
    ) {
      throw new ForbiddenException('You can only submit your own expenses for approval');
    }
    if (
      expense.status !== ExpenseStatus.DRAFT &&
      expense.status !== ExpenseStatus.REJECTED
    ) {
      throw new BadRequestException(
        `Expense in status ${expense.status} cannot be submitted for approval`,
      );
    }

    const requiredRoles = await this.resolveChainForEntity(
      user.tenantId,
      ApprovalEntityType.EXPENSE,
      expense.amount.toString(),
    );
    const totalSteps = Math.max(1, requiredRoles.length);

    const request = await this.prisma.$transaction(async (tx) => {
      await tx.expense.update({
        where: { id: expense.id },
        data: { status: ExpenseStatus.PENDING_APPROVAL, updatedBy: user.userId },
      });

      return tx.approvalRequest.create({
        data: {
          tenantId: user.tenantId,
          entityType: ApprovalEntityType.EXPENSE,
          entityId: expense.id,
          requesterId: expense.submittedById,
          status: ApprovalStatus.PENDING,
          currentStep: 1,
          totalSteps,
          requiredRoles,
          reason: dto.reason,
          history: {
            create: {
              tenantId: user.tenantId,
              action: ApprovalAction.SUBMITTED,
              actorId: user.userId,
              reason: dto.reason ?? 'Submitted for approval',
              newStatus: ApprovalStatus.PENDING,
            },
          },
        },
        include: {
          requester: { select: { id: true, fullName: true, email: true } },
          history: {
            include: { actor: { select: { id: true, fullName: true } } },
            orderBy: { createdAt: 'asc' },
          },
        },
      });
    });

    const targetRoles =
      requiredRoles.length > 0
        ? [requiredRoles[0], Role.COMPANY_OWNER]
        : [
            Role.DEPARTMENT_MANAGER,
            Role.FINANCE_USER,
            Role.COMPANY_OWNER,
            Role.COMPANY_ADMIN,
          ];

    // Notify approvers in the tenant (excluding requester)
    const approverMemberships = await this.prisma.membership.findMany({
      where: {
        tenantId: user.tenantId,
        isActive: true,
        role: { in: targetRoles },
        userId: { not: expense.submittedById },
      },
      select: { userId: true },
    });

    await this.notificationsService.notifyMany({
      tenantId: user.tenantId,
      recipientIds: approverMemberships.map((m) => m.userId),
      type: NotificationType.APPROVAL_SUBMITTED,
      title: 'Expense approval requested',
      message: `${user.fullName} submitted "${expense.title}" (${expense.currency} ${expense.amount.toString()}) for approval.`,
      entityType: 'APPROVAL_REQUEST',
      entityId: request.id,
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'APPROVAL_SUBMITTED',
      entityType: 'APPROVAL_REQUEST',
      entityId: request.id,
      metadata: { expenseId: expense.id, totalSteps },
    });

    return request;
  }

  async submitVendorBill(
    user: AuthenticatedUser,
    billId: string,
    dto: SubmitExpenseApprovalDto,
  ) {
    const bill = await this.prisma.vendorBill.findFirst({
      where: { id: billId, tenantId: user.tenantId },
    });
    if (!bill) {
      throw new NotFoundException('Vendor bill not found');
    }
    if (
      bill.status !== VendorBillStatus.DRAFT &&
      bill.status !== VendorBillStatus.REJECTED
    ) {
      throw new BadRequestException(
        `Vendor bill in status ${bill.status} cannot be submitted for approval`,
      );
    }

    const requiredRoles = await this.resolveChainForEntity(
      user.tenantId,
      ApprovalEntityType.VENDOR_BILL,
      bill.totalAmount.toString(),
    );
    const totalSteps = Math.max(1, requiredRoles.length);

    const request = await this.prisma.$transaction(async (tx) => {
      await tx.vendorBill.update({
        where: { id: bill.id },
        data: { status: VendorBillStatus.PENDING_APPROVAL, updatedBy: user.userId },
      });

      return tx.approvalRequest.create({
        data: {
          tenantId: user.tenantId,
          entityType: ApprovalEntityType.VENDOR_BILL,
          entityId: bill.id,
          requesterId: user.userId,
          status: ApprovalStatus.PENDING,
          currentStep: 1,
          totalSteps,
          requiredRoles,
          reason: dto.reason,
          history: {
            create: {
              tenantId: user.tenantId,
              action: ApprovalAction.SUBMITTED,
              actorId: user.userId,
              reason: dto.reason ?? 'Submitted vendor bill for approval',
              newStatus: ApprovalStatus.PENDING,
            },
          },
        },
        include: {
          requester: { select: { id: true, fullName: true, email: true } },
          history: {
            include: { actor: { select: { id: true, fullName: true } } },
            orderBy: { createdAt: 'asc' },
          },
        },
      });
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'APPROVAL_SUBMITTED',
      entityType: 'APPROVAL_REQUEST',
      entityId: request.id,
      metadata: { vendorBillId: bill.id, totalSteps },
    });

    return request;
  }

  async decide(user: AuthenticatedUser, approvalId: string, dto: DecideApprovalDto) {
    const request = await this.prisma.approvalRequest.findFirst({
      where: { id: approvalId, tenantId: user.tenantId },
    });
    if (!request) {
      throw new NotFoundException('Approval request not found');
    }
    if (request.status !== ApprovalStatus.PENDING) {
      throw new BadRequestException(`Approval request is already ${request.status}`);
    }
    // Separation of duties: requester cannot approve/reject their own request
    if (request.requesterId === user.userId) {
      throw new ForbiddenException('Requester cannot approve or reject their own request');
    }

    const requiredRoles = request.requiredRoles ?? [];
    const currentStep = request.currentStep ?? 1;
    const totalSteps = request.totalSteps ?? 1;
    const expectedRole = requiredRoles[currentStep - 1];
    if (
      expectedRole &&
      user.role !== expectedRole &&
      user.role !== Role.COMPANY_OWNER
    ) {
      throw new ForbiddenException(
        `Step ${currentStep} of ${totalSteps} requires role ${expectedRole}`,
      );
    }

    // Intermediate step approval in a multi-step chain
    if (dto.decision === 'APPROVED' && currentStep < totalSteps) {
      const nextStep = currentStep + 1;
      const updated = await this.prisma.$transaction(async (tx) => {
        await tx.approvalHistory.create({
          data: {
            tenantId: user.tenantId,
            approvalRequestId: request.id,
            action: ApprovalAction.STEP_APPROVED,
            actorId: user.userId,
            reason: `Step ${currentStep}/${totalSteps}: ${dto.reason}`,
            previousStatus: request.status,
            newStatus: ApprovalStatus.PENDING,
          },
        });
        return tx.approvalRequest.update({
          where: { id: request.id },
          data: { currentStep: nextStep },
          include: {
            requester: { select: { id: true, fullName: true, email: true } },
            decidedBy: { select: { id: true, fullName: true, email: true } },
            history: {
              include: { actor: { select: { id: true, fullName: true } } },
              orderBy: { createdAt: 'asc' },
            },
          },
        });
      });

      const nextRole = requiredRoles[nextStep - 1];
      if (nextRole) {
        const nextApprovers = await this.prisma.membership.findMany({
          where: {
            tenantId: user.tenantId,
            isActive: true,
            role: { in: [nextRole, Role.COMPANY_OWNER] },
            userId: { not: request.requesterId },
          },
          select: { userId: true },
        });
        await this.notificationsService.notifyMany({
          tenantId: user.tenantId,
          recipientIds: nextApprovers.map((m) => m.userId),
          type: NotificationType.APPROVAL_SUBMITTED,
          title: `Approval step ${nextStep}/${totalSteps} ready`,
          message: `${user.fullName} completed step ${currentStep}. Waiting for ${nextRole} review.`,
          entityType: 'APPROVAL_REQUEST',
          entityId: request.id,
        });
      }

      await this.auditService.log({
        tenantId: user.tenantId,
        actorId: user.userId,
        action: 'APPROVAL_STEP_APPROVED',
        entityType: 'APPROVAL_REQUEST',
        entityId: request.id,
        metadata: { step: currentStep, totalSteps, reason: dto.reason },
      });

      return updated;
    }

    const newStatus =
      dto.decision === 'APPROVED' ? ApprovalStatus.APPROVED : ApprovalStatus.REJECTED;
    const action =
      dto.decision === 'APPROVED' ? ApprovalAction.APPROVED : ApprovalAction.REJECTED;

    const updated = await this.prisma.$transaction(async (tx) => {
      if (request.entityType === ApprovalEntityType.VENDOR_BILL) {
        await tx.vendorBill.updateMany({
          where: { id: request.entityId, tenantId: user.tenantId },
          data: {
            status:
              dto.decision === 'APPROVED'
                ? VendorBillStatus.APPROVED
                : VendorBillStatus.REJECTED,
            updatedBy: user.userId,
          },
        });
      } else {
        await tx.expense.updateMany({
          where: { id: request.entityId, tenantId: user.tenantId },
          data: {
            status:
              dto.decision === 'APPROVED'
                ? ExpenseStatus.APPROVED
                : ExpenseStatus.REJECTED,
            updatedBy: user.userId,
          },
        });
      }

      await tx.approvalHistory.create({
        data: {
          tenantId: user.tenantId,
          approvalRequestId: request.id,
          action,
          actorId: user.userId,
          reason: dto.reason,
          previousStatus: request.status,
          newStatus,
        },
      });

      return tx.approvalRequest.update({
        where: { id: request.id },
        data: {
          status: newStatus,
          reason: dto.reason,
          decidedById: user.userId,
          decidedAt: new Date(),
        },
        include: {
          requester: { select: { id: true, fullName: true, email: true } },
          decidedBy: { select: { id: true, fullName: true, email: true } },
          history: {
            include: { actor: { select: { id: true, fullName: true } } },
            orderBy: { createdAt: 'asc' },
          },
        },
      });
    });

    // Notify requester about the decision
    await this.notificationsService.create({
      tenantId: user.tenantId,
      recipientId: request.requesterId,
      type:
        dto.decision === 'APPROVED'
          ? NotificationType.APPROVAL_APPROVED
          : NotificationType.APPROVAL_REJECTED,
      title:
        request.entityType === ApprovalEntityType.VENDOR_BILL
          ? `Vendor bill request ${dto.decision.toLowerCase()}`
          : `Expense request ${dto.decision.toLowerCase()}`,
      message: `${user.fullName} ${dto.decision.toLowerCase()} your request. Reason: ${dto.reason}`,
      entityType: 'APPROVAL_REQUEST',
      entityId: request.id,
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: `APPROVAL_${dto.decision}`,
      entityType: 'APPROVAL_REQUEST',
      entityId: request.id,
      metadata: { reason: dto.reason, entityId: request.entityId, entityType: request.entityType },
    });

    return updated;
  }

  async cancel(user: AuthenticatedUser, approvalId: string, dto: CancelApprovalDto) {
    const request = await this.prisma.approvalRequest.findFirst({
      where: { id: approvalId, tenantId: user.tenantId },
    });
    if (!request) {
      throw new NotFoundException('Approval request not found');
    }
    if (request.status !== ApprovalStatus.PENDING) {
      throw new BadRequestException(`Cannot cancel request in status ${request.status}`);
    }
    if (
      request.requesterId !== user.userId &&
      user.role !== Role.COMPANY_OWNER &&
      user.role !== Role.COMPANY_ADMIN
    ) {
      throw new ForbiddenException('Only the requester or an admin can cancel this request');
    }

    const updated = await this.prisma.$transaction(async (tx) => {
      if (request.entityType === ApprovalEntityType.VENDOR_BILL) {
        await tx.vendorBill.updateMany({
          where: { id: request.entityId, tenantId: user.tenantId },
          data: { status: VendorBillStatus.DRAFT, updatedBy: user.userId },
        });
      } else {
        await tx.expense.updateMany({
          where: { id: request.entityId, tenantId: user.tenantId },
          data: { status: ExpenseStatus.DRAFT, updatedBy: user.userId },
        });
      }

      await tx.approvalHistory.create({
        data: {
          tenantId: user.tenantId,
          approvalRequestId: request.id,
          action: ApprovalAction.CANCELLED,
          actorId: user.userId,
          reason: dto.reason ?? 'Cancelled by requester',
          previousStatus: request.status,
          newStatus: ApprovalStatus.CANCELLED,
        },
      });

      return tx.approvalRequest.update({
        where: { id: request.id },
        data: {
          status: ApprovalStatus.CANCELLED,
          reason: dto.reason ?? 'Cancelled by requester',
          decidedById: user.userId,
          decidedAt: new Date(),
        },
      });
    });

    await this.auditService.log({
      tenantId: user.tenantId,
      actorId: user.userId,
      action: 'APPROVAL_CANCELLED',
      entityType: 'APPROVAL_REQUEST',
      entityId: request.id,
      metadata: { reason: dto.reason },
    });

    return updated;
  }

  async findAll(user: AuthenticatedUser, query: ListApprovalsQueryDto) {
    const page = query.page ?? 1;
    const limit = query.limit ?? 20;

    const approverRoles: Role[] = [
      Role.COMPANY_OWNER,
      Role.COMPANY_ADMIN,
      Role.DEPARTMENT_MANAGER,
      Role.FINANCE_USER,
    ];
    const isApprover = approverRoles.includes(user.role);

    const where: Prisma.ApprovalRequestWhereInput = {
      tenantId: user.tenantId,
      ...(!isApprover ? { requesterId: user.userId } : {}),
      ...(query.status ? { status: query.status } : {}),
      ...(query.entityType ? { entityType: query.entityType } : {}),
    };

    const [items, total] = await Promise.all([
      this.prisma.approvalRequest.findMany({
        where,
        include: {
          requester: { select: { id: true, fullName: true, email: true } },
          decidedBy: { select: { id: true, fullName: true, email: true } },
          history: {
            include: { actor: { select: { id: true, fullName: true } } },
            orderBy: { createdAt: 'asc' },
          },
        },
        orderBy: { createdAt: 'desc' },
        skip: (page - 1) * limit,
        take: limit,
      }),
      this.prisma.approvalRequest.count({ where }),
    ]);

    const expenseIds = items
      .filter((i) => !i.entityType || i.entityType === ApprovalEntityType.EXPENSE)
      .map((i) => i.entityId);
    const billIds = items
      .filter((i) => i.entityType === ApprovalEntityType.VENDOR_BILL)
      .map((i) => i.entityId);

    const [expenses, vendorBills] = await Promise.all([
      expenseIds.length
        ? this.prisma.expense.findMany({
            where: { id: { in: expenseIds }, tenantId: user.tenantId },
            include: { project: { select: { id: true, code: true, name: true } } },
          })
        : Promise.resolve([]),
      billIds.length && this.prisma.vendorBill?.findMany
        ? this.prisma.vendorBill.findMany({
            where: { id: { in: billIds }, tenantId: user.tenantId },
          })
        : Promise.resolve([]),
    ]);

    const expenseMap = new Map(expenses.map((e) => [e.id, e]));
    const billMap = new Map(vendorBills.map((b) => [b.id, b]));

    return {
      items: items.map((item) => ({
        ...item,
        expense: expenseMap.get(item.entityId) ?? null,
        vendorBill: billMap.get(item.entityId) ?? null,
      })),
      meta: { total, page, limit, totalPages: Math.ceil(total / limit) },
    };
  }

  async findOne(user: AuthenticatedUser, id: string) {
    const request = await this.prisma.approvalRequest.findFirst({
      where: { id, tenantId: user.tenantId },
      include: {
        requester: { select: { id: true, fullName: true, email: true } },
        decidedBy: { select: { id: true, fullName: true, email: true } },
        history: {
          include: { actor: { select: { id: true, fullName: true } } },
          orderBy: { createdAt: 'asc' },
        },
      },
    });
    if (!request) {
      throw new NotFoundException('Approval request not found');
    }

    const expense =
      request.entityType === ApprovalEntityType.VENDOR_BILL
        ? null
        : await this.prisma.expense.findFirst({
            where: { id: request.entityId, tenantId: user.tenantId },
          });
    const vendorBill =
      request.entityType === ApprovalEntityType.VENDOR_BILL
        ? await this.prisma.vendorBill.findFirst({
            where: { id: request.entityId, tenantId: user.tenantId },
          })
        : null;

    return { ...request, expense, vendorBill };
  }
}
