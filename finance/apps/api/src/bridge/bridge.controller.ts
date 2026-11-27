import { Body, Controller, Get, Headers, HttpCode, Post, UnauthorizedException } from '@nestjs/common';
import { Role } from '@prisma/client';
import { timingSafeEqual } from 'node:crypto';
import { PrismaService } from '../prisma/prisma.service';

interface WorkspaceSnapshot {
  workspace: { id: string; name: string; currency: string; timezone: string };
  members: { id: string; email: string; fullName: string; role: Role; active: boolean }[];
  projects: { id: string; name: string; clientName: string; currency: string; managerId: string | null }[];
}

@Controller('bridge')
export class BridgeController {
  constructor(private readonly prisma: PrismaService) {}

  private authorize(presented = '') {
    const secret = Buffer.from(process.env.OPSTWIN_BRIDGE_SECRET ?? '');
    const candidate = Buffer.from(presented);
    if (secret.length < 32 || secret.length !== candidate.length || !timingSafeEqual(secret, candidate)) {
      throw new UnauthorizedException();
    }
  }

  @Get('ready')
  @HttpCode(204)
  async ready(@Headers('x-opstwin-bridge') secret?: string) {
    this.authorize(secret);
    await this.prisma.$queryRaw`SELECT 1`;
  }

  @Post('sync')
  @HttpCode(204)
  async sync(@Headers('x-opstwin-bridge') secret: string | undefined, @Body() snapshot: WorkspaceSnapshot) {
    this.authorize(secret);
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
