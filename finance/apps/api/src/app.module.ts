import { BridgeController } from './bridge/bridge.controller';
import { Module } from '@nestjs/common';
import { PrismaModule } from './prisma/prisma.module';
import { AuditModule } from './audit/audit.module';
import { AuthModule } from './auth/auth.module';
import { NotificationsModule } from './notifications/notifications.module';
import { FinanceModule } from './finance/finance.module';
import { ApprovalsModule } from './approvals/approvals.module';
import { DashboardModule } from './dashboard/dashboard.module';

@Module({
  controllers: [BridgeController],
  imports: [
    PrismaModule,
    AuditModule,
    AuthModule,
    NotificationsModule,
    FinanceModule,
    ApprovalsModule,
    DashboardModule,
  ],
})
export class AppModule {}
