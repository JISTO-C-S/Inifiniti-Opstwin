import { Module } from '@nestjs/common';
import { FinanceService } from './finance.service';
import { FinanceController } from './finance.controller';
import { LedgerController } from "./ledger.controller";

@Module({
  controllers: [FinanceController, LedgerController],
  providers: [FinanceService],
  exports: [FinanceService],
})
export class FinanceModule {}
