import { Controller, Get, UseGuards } from '@nestjs/common';
import { ApiBearerAuth, ApiOperation, ApiTags } from '@nestjs/swagger';
import { JwtAuthGuard } from '../common/guards/jwt-auth.guard';
import { AuthenticatedUser, CurrentUser } from '../common/decorators/current-user.decorator';
import { DashboardService } from './dashboard.service';

@ApiTags('Finance Overview')
@ApiBearerAuth()
@UseGuards(JwtAuthGuard)
@Controller('dashboard')
export class DashboardController {
  constructor(private readonly dashboardService: DashboardService) {}

  @Get('workspace')
  getWorkspace(@CurrentUser() user: AuthenticatedUser) {
    return this.dashboardService.getWorkspace(user);
  }

  @Get('summary')
  @ApiOperation({
    summary: 'Get pending approvals, outstanding invoices and finance KPIs',
  })
  getSummary(@CurrentUser() user: AuthenticatedUser) {
    return this.dashboardService.getSummary(user);
  }

  @Get('reports')
  @ApiOperation({ summary: 'Get deterministic financial report' })
  getReports(@CurrentUser() user: AuthenticatedUser) {
    return this.dashboardService.getOperationalReports(user);
  }
}
