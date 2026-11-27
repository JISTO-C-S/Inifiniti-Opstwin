import {
  Body,
  Controller,
  Delete,
  Get,
  Param,
  ParseUUIDPipe,
  Post,
  Query,
  UseGuards,
} from '@nestjs/common';
import { ApiBearerAuth, ApiOperation, ApiTags } from '@nestjs/swagger';
import { Role } from '@prisma/client';
import { JwtAuthGuard } from '../common/guards/jwt-auth.guard';
import { RolesGuard } from '../common/guards/roles.guard';
import { Roles } from '../common/decorators/roles.decorator';
import { AuthenticatedUser, CurrentUser } from '../common/decorators/current-user.decorator';
import { ApprovalsService } from './approvals.service';
import {
  CancelApprovalDto,
  CreateApprovalRuleDto,
  DecideApprovalDto,
  ListApprovalsQueryDto,
  SubmitExpenseApprovalDto,
} from './dto/approval.dto';

@ApiTags('Approvals')
@ApiBearerAuth()
@UseGuards(JwtAuthGuard, RolesGuard)
@Controller('approvals')
export class ApprovalsController {
  constructor(private readonly approvalsService: ApprovalsService) {}

  @Post('rules')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN)
  @ApiOperation({ summary: 'Create a configurable multi-step approval rule' })
  createRule(@CurrentUser() user: AuthenticatedUser, @Body() dto: CreateApprovalRuleDto) {
    return this.approvalsService.createRule(user, dto);
  }

  @Get('rules')
  @ApiOperation({ summary: 'List active approval chain rules' })
  listRules(@CurrentUser() user: AuthenticatedUser) {
    return this.approvalsService.listRules(user.tenantId);
  }

  @Delete('rules/:id')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN)
  @ApiOperation({ summary: 'Delete an approval rule' })
  deleteRule(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
  ) {
    return this.approvalsService.deleteRule(user, id);
  }

  @Post('expenses/:expenseId/submit')
  @ApiOperation({ summary: 'Submit an expense for approval' })
  submitExpense(
    @CurrentUser() user: AuthenticatedUser,
    @Param('expenseId', ParseUUIDPipe) expenseId: string,
    @Body() dto: SubmitExpenseApprovalDto,
  ) {
    return this.approvalsService.submitExpense(user, expenseId, dto);
  }

  @Post('vendor-bills/:billId/submit')
  @Roles(Role.COMPANY_OWNER, Role.COMPANY_ADMIN, Role.FINANCE_USER, Role.DEPARTMENT_MANAGER)
  @ApiOperation({ summary: 'Submit a vendor bill for approval' })
  submitVendorBill(
    @CurrentUser() user: AuthenticatedUser,
    @Param('billId', ParseUUIDPipe) billId: string,
    @Body() dto: SubmitExpenseApprovalDto,
  ) {
    return this.approvalsService.submitVendorBill(user, billId, dto);
  }

  @Post(':id/decision')
  @Roles(
    Role.COMPANY_OWNER,
    Role.COMPANY_ADMIN,
    Role.DEPARTMENT_MANAGER,
    Role.FINANCE_USER,
  )
  @ApiOperation({ summary: 'Approve or reject an approval request with a reason' })
  decide(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
    @Body() dto: DecideApprovalDto,
  ) {
    return this.approvalsService.decide(user, id, dto);
  }

  @Post(':id/cancel')
  @ApiOperation({ summary: 'Cancel/withdraw a pending approval request' })
  cancel(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
    @Body() dto: CancelApprovalDto,
  ) {
    return this.approvalsService.cancel(user, id, dto);
  }

  @Get()
  @ApiOperation({ summary: 'List approval requests and their approval history' })
  findAll(@CurrentUser() user: AuthenticatedUser, @Query() query: ListApprovalsQueryDto) {
    return this.approvalsService.findAll(user, query);
  }

  @Get(':id')
  @ApiOperation({ summary: 'Get approval request details and full history' })
  findOne(
    @CurrentUser() user: AuthenticatedUser,
    @Param('id', ParseUUIDPipe) id: string,
  ) {
    return this.approvalsService.findOne(user, id);
  }
}
