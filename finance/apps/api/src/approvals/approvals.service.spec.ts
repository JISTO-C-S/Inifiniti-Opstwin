import { BadRequestException, ForbiddenException } from '@nestjs/common';
import { ApprovalStatus, ExpenseStatus, Role } from '@prisma/client';
import { ApprovalsService } from './approvals.service';

describe('ApprovalsService', () => {
  const tenantId = '11111111-1111-4111-8111-111111111111';
  const employee = {
    userId: 'emp-1',
    tenantId,
    role: Role.EMPLOYEE,
    email: 'emp@acme.in',
    fullName: 'Vikram Rao',
  };
  const manager = {
    userId: 'mgr-1',
    tenantId,
    role: Role.DEPARTMENT_MANAGER,
    email: 'manager@acme.in',
    fullName: 'Sneha Iyer',
  };

  let prisma: any;
  let auditService: any;
  let notificationsService: any;
  let service: ApprovalsService;

  beforeEach(() => {
    prisma = {
      expense: { findFirst: jest.fn(), update: jest.fn(), updateMany: jest.fn(), findMany: jest.fn() },
      approvalRequest: {
        create: jest.fn(),
        findFirst: jest.fn(),
        update: jest.fn(),
        findMany: jest.fn(),
        count: jest.fn(),
      },
      approvalHistory: { create: jest.fn() },
      membership: { findMany: jest.fn().mockResolvedValue([{ userId: 'mgr-1' }]) },
      $transaction: jest.fn((cb) => cb(prisma)),
    };
    auditService = { log: jest.fn() };
    notificationsService = { create: jest.fn(), notifyMany: jest.fn() };

    service = new ApprovalsService(prisma, auditService, notificationsService);
  });

  it('submits a DRAFT expense for approval and notifies approvers', async () => {
    prisma.expense.findFirst.mockResolvedValue({
      id: 'exp-1',
      tenantId,
      submittedById: employee.userId,
      title: 'Flight ticket',
      amount: { toString: () => '5000.00' },
      currency: 'INR',
      status: ExpenseStatus.DRAFT,
    });
    prisma.approvalRequest.create.mockResolvedValue({
      id: 'req-1',
      tenantId,
      entityId: 'exp-1',
      requesterId: employee.userId,
      status: ApprovalStatus.PENDING,
    });

    const req = await service.submitExpense(employee, 'exp-1', { reason: 'Client visit' });

    expect(req.status).toBe(ApprovalStatus.PENDING);
    expect(prisma.expense.update).toHaveBeenCalledWith(
      expect.objectContaining({ data: expect.objectContaining({ status: ExpenseStatus.PENDING_APPROVAL }) }),
    );
    expect(notificationsService.notifyMany).toHaveBeenCalled();
  });

  it('enforces separation of duties: blocks requester from approving their own request', async () => {
    prisma.approvalRequest.findFirst.mockResolvedValue({
      id: 'req-1',
      tenantId,
      entityId: 'exp-1',
      requesterId: manager.userId,
      status: ApprovalStatus.PENDING,
    });

    await expect(
      service.decide(manager, 'req-1', { decision: 'APPROVED', reason: 'Self-approve attempt' }),
    ).rejects.toThrow(ForbiddenException);
  });

  it('approves request with reason, records history, updates expense, and notifies requester', async () => {
    prisma.approvalRequest.findFirst.mockResolvedValue({
      id: 'req-1',
      tenantId,
      entityId: 'exp-1',
      requesterId: employee.userId,
      status: ApprovalStatus.PENDING,
    });
    prisma.approvalRequest.update.mockResolvedValue({
      id: 'req-1',
      status: ApprovalStatus.APPROVED,
      reason: 'Valid receipt',
    });

    const res = await service.decide(manager, 'req-1', {
      decision: 'APPROVED',
      reason: 'Valid receipt',
    });

    expect(res.status).toBe(ApprovalStatus.APPROVED);
    expect(prisma.approvalHistory.create).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({
          reason: 'Valid receipt',
          newStatus: ApprovalStatus.APPROVED,
        }),
      }),
    );
    expect(notificationsService.create).toHaveBeenCalledWith(
      expect.objectContaining({
        recipientId: employee.userId,
        title: 'Expense request approved',
      }),
    );
  });

  it('rejects deciding an already-decided approval request', async () => {
    prisma.approvalRequest.findFirst.mockResolvedValue({
      id: 'req-1',
      tenantId,
      requesterId: employee.userId,
      status: ApprovalStatus.APPROVED,
    });

    await expect(
      service.decide(manager, 'req-1', { decision: 'REJECTED', reason: 'Too late' }),
    ).rejects.toThrow(BadRequestException);
  });

  it('advances multi-step approval chain from step 1 to step 2 before final approval', async () => {
    const financeUser = {
      userId: 'fin-1',
      tenantId,
      role: Role.FINANCE_USER,
      email: 'finance@acme.in',
      fullName: 'Rohan Mehta',
    };

    prisma.approvalRequest.findFirst.mockResolvedValue({
      id: 'req-2',
      tenantId,
      entityId: 'exp-2',
      requesterId: employee.userId,
      status: ApprovalStatus.PENDING,
      currentStep: 1,
      totalSteps: 2,
      requiredRoles: [Role.DEPARTMENT_MANAGER, Role.FINANCE_USER],
    });
    prisma.approvalRequest.update.mockResolvedValue({
      id: 'req-2',
      status: ApprovalStatus.PENDING,
      currentStep: 2,
      totalSteps: 2,
    });

    const step1 = await service.decide(manager, 'req-2', {
      decision: 'APPROVED',
      reason: 'Manager OK',
    });

    expect(step1.status).toBe(ApprovalStatus.PENDING);
    expect(step1.currentStep).toBe(2);

    // Wrong role on step 2 should be rejected
    prisma.approvalRequest.findFirst.mockResolvedValue({
      id: 'req-2',
      tenantId,
      entityId: 'exp-2',
      requesterId: employee.userId,
      status: ApprovalStatus.PENDING,
      currentStep: 2,
      totalSteps: 2,
      requiredRoles: [Role.DEPARTMENT_MANAGER, Role.FINANCE_USER],
    });
    await expect(
      service.decide(manager, 'req-2', { decision: 'APPROVED', reason: 'Wrong role' }),
    ).rejects.toThrow(ForbiddenException);

    // Finance user completes step 2
    prisma.approvalRequest.update.mockResolvedValue({
      id: 'req-2',
      status: ApprovalStatus.APPROVED,
      currentStep: 2,
      totalSteps: 2,
    });
    const step2 = await service.decide(financeUser, 'req-2', {
      decision: 'APPROVED',
      reason: 'Finance OK',
    });
    expect(step2.status).toBe(ApprovalStatus.APPROVED);
  });

  it('allows requester to cancel a pending approval request', async () => {
    prisma.approvalRequest.findFirst.mockResolvedValue({
      id: 'req-3',
      tenantId,
      entityType: 'EXPENSE',
      entityId: 'exp-3',
      requesterId: employee.userId,
      status: ApprovalStatus.PENDING,
    });
    prisma.approvalRequest.update.mockResolvedValue({
      id: 'req-3',
      status: ApprovalStatus.CANCELLED,
    });

    const res = await service.cancel(employee, 'req-3', { reason: 'Wrong amount' });
    expect(res.status).toBe(ApprovalStatus.CANCELLED);
    expect(prisma.expense.updateMany).toHaveBeenCalledWith(
      expect.objectContaining({ data: expect.objectContaining({ status: ExpenseStatus.DRAFT }) }),
    );
  });
});
