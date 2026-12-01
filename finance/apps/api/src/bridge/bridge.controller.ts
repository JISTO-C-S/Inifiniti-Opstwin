import { BadRequestException, Body, Controller, Get, Headers, HttpCode, Param, ParseUUIDPipe, Post, Query } from '@nestjs/common';
import { Role } from '@prisma/client';
import { requireBridgeSecret } from './bridge-auth';
import { PrismaService } from '../prisma/prisma.service';

interface WorkspaceSnapshot {
  workspace: { id: string; name: string; currency: string; timezone: string };
  members: { id: string; email: string; fullName: string; role: Role; active: boolean }[];
  projects: { id: string; name: string; clientName: string; currency: string; managerId: string | null }[];
}

@Controller('bridge')
export class BridgeController {
  constructor(private readonly prisma: PrismaService) {}

  @Get('ready')
  @HttpCode(204)
  async ready(@Headers('x-opstwin-bridge') secret?: string) {
    requireBridgeSecret(secret);
    await this.prisma.$queryRaw`SELECT 1`;
  }

  @Get('audit/:tenantId')
  async activity(
    @Headers('x-opstwin-bridge') secret: string | undefined,
    @Param('tenantId', ParseUUIDPipe) tenantId: string,
    @Query('limit') limitRaw = '25',
    @Query('offset') offsetRaw = '0',
  ) {
    requireBridgeSecret(secret);
    const limit = Number(limitRaw);
    const offset = Number(offsetRaw);
    if (!Number.isInteger(limit) || limit < 1 || limit > 100 ||
        !Number.isInteger(offset) || offset < 0 || offset > 2_147_483_647) {
      throw new BadRequestException('Invalid activity page.');
    }
    const where = { tenantId };
    const [rows, total] = await this.prisma.$transaction([
      this.prisma.auditEvent.findMany({
        where, skip: offset, take: limit, orderBy: [{ createdAt: 'desc' }, { id: 'desc' }],
        select: { id: true, action: true, entityType: true, entityId: true, metadata: true, createdAt: true,
                  actor: { select: { fullName: true } } },
      }),
      this.prisma.auditEvent.count({ where }),
    ]);
    return {
      limit, offset, total,
      items: rows.map(row => {
        const metadata = row.metadata as Record<string, unknown> | null;
        const reference = [metadata?.invoiceNumber, metadata?.quoteNumber, metadata?.billNumber, metadata?.code]
          .find(value => typeof value === 'string' && value.length > 0);
        const label = row.action.toLowerCase().replaceAll('_', ' ');
        return {
          id: row.id, action: 'Finance · ' + label[0].toUpperCase() + label.slice(1),
          detail: String(reference ?? row.entityId), created_at: row.createdAt,
          actor_name: row.actor?.fullName ?? 'System',
        };
      }),
    };
  }

  @Post('sync')
  @HttpCode(204)
  async sync(@Headers('x-opstwin-bridge') secret: string | undefined, @Body() snapshot: WorkspaceSnapshot) {
    requireBridgeSecret(secret);
    const { workspace, members, projects } = snapshot;
    const tenantId = workspace.id;
    const tenantFields = { name: workspace.name, defaultCurrency: workspace.currency, timezone: workspace.timezone };

    await this.prisma.$transaction(async (tx) => {
      await tx.tenant.upsert({
        where: { id: tenantId },
        create: { id: tenantId, slug: tenantId, ...tenantFields },
        update: tenantFields,
      });
      for (const member of members) {
        const userFields = { email: member.email, fullName: member.fullName };
        await tx.user.upsert({
          where: { id: member.id },
          create: { id: member.id, passwordHash: 'managed-by-opstwin', ...userFields },
          update: userFields,
        });
        const membershipFields = { role: member.role, isActive: member.active };
        await tx.membership.upsert({
          where: { tenantId_userId: { tenantId, userId: member.id } },
          create: { tenantId, userId: member.id, ...membershipFields },
          update: membershipFields,
        });
      }
      await tx.membership.updateMany({
        where: { tenantId, userId: { notIn: members.map((member) => member.id) } },
        data: { isActive: false },
      });
      for (const project of projects) {
        const fields = {
          name: project.name, clientName: project.clientName,
          currency: project.currency, projectManagerId: project.managerId,
        };
        await tx.project.upsert({
          where: { id: project.id, tenantId },
          create: { id: project.id, tenantId, code: project.id.replace(/-/g, ''), ...fields },
          update: fields,
        });
      }
    }, { timeout: 15000 });
  }
}
