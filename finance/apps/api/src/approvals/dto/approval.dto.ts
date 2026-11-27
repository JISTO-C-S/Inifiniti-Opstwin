import { ApiProperty, ApiPropertyOptional } from '@nestjs/swagger';
import { ApprovalEntityType, ApprovalStatus, Role } from '@prisma/client';
import {
  ArrayMinSize,
  IsArray,
  IsEnum,
  IsIn,
  IsNumberString,
  IsOptional,
  IsString,
  MaxLength,
  MinLength,
} from 'class-validator';
import { PaginationQueryDto } from '../../common/dto/pagination.dto';

export class SubmitExpenseApprovalDto {
  @ApiPropertyOptional({ example: 'Travel reimbursement for client UAT' })
  @IsOptional()
  @IsString()
  @MaxLength(1000)
  reason?: string;
}

export class SubmitApprovalDto extends SubmitExpenseApprovalDto {}

export class DecideApprovalDto {
  @ApiProperty({ enum: ['APPROVED', 'REJECTED'] })
  @IsIn(['APPROVED', 'REJECTED'])
  decision!: 'APPROVED' | 'REJECTED';

  @ApiProperty({ example: 'Approved per travel policy; receipt verified.' })
  @IsString()
  @MinLength(3)
  @MaxLength(1000)
  reason!: string;
}

export class CancelApprovalDto {
  @ApiPropertyOptional({ example: 'Submitted with wrong amount' })
  @IsOptional()
  @IsString()
  @MaxLength(1000)
  reason?: string;
}

export class CreateApprovalRuleDto {
  @ApiProperty({ example: 'High-Value Expense Chain' })
  @IsString()
  @MaxLength(150)
  name!: string;

  @ApiProperty({ enum: ApprovalEntityType, default: ApprovalEntityType.EXPENSE })
  @IsEnum(ApprovalEntityType)
  entityType!: ApprovalEntityType;

  @ApiPropertyOptional({ example: '10000.00', default: '0.00' })
  @IsOptional()
  @IsNumberString()
  minAmount?: string;

  @ApiProperty({ enum: Role, isArray: true, example: [Role.DEPARTMENT_MANAGER, Role.FINANCE_USER] })
  @IsArray()
  @ArrayMinSize(1)
  @IsEnum(Role, { each: true })
  requiredRoles!: Role[];
}

export class ListApprovalsQueryDto extends PaginationQueryDto {
  @ApiPropertyOptional({ enum: ApprovalStatus })
  @IsOptional()
  @IsEnum(ApprovalStatus)
  status?: ApprovalStatus;

  @ApiPropertyOptional({ enum: ApprovalEntityType })
  @IsOptional()
  @IsEnum(ApprovalEntityType)
  entityType?: ApprovalEntityType;
}
