import { ExecutionContext, ForbiddenException } from '@nestjs/common';
import { Reflector } from '@nestjs/core';
import { Role } from '@prisma/client';
import { RolesGuard } from './roles.guard';

describe('RolesGuard (RBAC Enforcement)', () => {
  let reflector: Reflector;
  let guard: RolesGuard;

  beforeEach(() => {
    reflector = new Reflector();
    guard = new RolesGuard(reflector);
  });

  const mockContext = (role: Role): ExecutionContext =>
    ({
      getHandler: () => ({}),
      getClass: () => ({}),
      switchToHttp: () => ({
        getRequest: () => ({
          user: { userId: 'u1', tenantId: 't1', role },
        }),
      }),
    }) as unknown as ExecutionContext;

  it('allows access when user role matches required roles', () => {
    jest.spyOn(reflector, 'getAllAndOverride').mockReturnValue([Role.FINANCE_USER, Role.COMPANY_OWNER]);
    expect(guard.canActivate(mockContext(Role.FINANCE_USER))).toBe(true);
  });

  it('denies access when an EMPLOYEE attempts a finance-only action', () => {
    jest.spyOn(reflector, 'getAllAndOverride').mockReturnValue([Role.FINANCE_USER, Role.COMPANY_OWNER]);
    expect(() => guard.canActivate(mockContext(Role.EMPLOYEE))).toThrow(ForbiddenException);
  });
});
