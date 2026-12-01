import { ApiProperty, ApiPropertyOptional } from '@nestjs/swagger';
import {
  ExpenseCategory,
  ExpenseStatus,
  InvoiceStatus,
  QuoteStatus,
  VendorBillStatus,
} from '@prisma/client';
import { Type } from 'class-transformer';
import {
  ArrayMinSize,
  IsArray,
  IsBoolean,
  IsDateString,
  IsEmail,
  IsEnum,
  IsNumberString,
  IsOptional,
  IsString,
  IsUUID,
  MaxLength,
  ValidateNested,
} from 'class-validator';
import { PaginationQueryDto } from '../../common/dto/pagination.dto';

export class CreateInvoiceItemDto {
  @ApiProperty({ example: 'Sprint 1 Backend Development' })
  @IsString()
  @MaxLength(300)
  description!: string;

  @ApiProperty({ example: '1.00' })
  @IsNumberString()
  quantity!: string;

  @ApiProperty({ example: '120000.00' })
  @IsNumberString()
  unitPrice!: string;

  @ApiPropertyOptional({ example: '18.00', default: '0.00' })
  @IsOptional()
  @IsNumberString()
  taxRatePercent?: string;
}

export class CreateInvoiceDto {
  @ApiProperty({ example: 'INV-2026-002' })
  @IsString()
  @MaxLength(60)
  invoiceNumber!: string;

  @ApiPropertyOptional()
  @IsOptional()
  @IsUUID()
  projectId?: string;

  @ApiProperty({ example: 'Kaveri Capital' })
  @IsString()
  @MaxLength(150)
  clientName!: string;

  @ApiPropertyOptional({ example: 'accounts@kavericapital.in' })
  @IsOptional()
  @IsEmail()
  clientEmail?: string;

  @ApiProperty({ example: '2026-12-15T00:00:00.000Z' })
  @IsDateString()
  dueDate!: string;

  @ApiPropertyOptional({ example: 'INR', default: 'INR' })
  @IsOptional()
  @IsString()
  @MaxLength(3)
  currency?: string;

  @ApiPropertyOptional()
  @IsOptional()
  @IsString()
  notes?: string;

  @ApiPropertyOptional()
  @IsOptional()
  @IsString()
  @MaxLength(120)
  idempotencyKey?: string;

  @ApiProperty({ type: [CreateInvoiceItemDto] })
  @IsArray()
  @ArrayMinSize(1)
  @ValidateNested({ each: true })
  @Type(() => CreateInvoiceItemDto)
  items!: CreateInvoiceItemDto[];
}

export class CreateOrderInvoiceDto extends CreateInvoiceDto {
  @IsUUID()
  sourceSalesOrderId!: string;
}

export class AddInvoiceItemDto extends CreateInvoiceItemDto {}

export class UpdateInvoiceStatusDto {
  @ApiProperty({ enum: InvoiceStatus })
  @IsEnum(InvoiceStatus)
  status!: InvoiceStatus;
}

export class RecordPaymentDto {
  @ApiProperty({ example: '100000.00' })
  @IsNumberString()
  amount!: string;

  @ApiProperty({ example: 'BANK_TRANSFER' })
  @IsString()
  @MaxLength(60)
  paymentMethod!: string;

  @ApiPropertyOptional({ example: 'UTR-99887766' })
  @IsOptional()
  @IsString()
  @MaxLength(120)
  referenceNumber?: string;

  @ApiPropertyOptional()
  @IsOptional()
  @IsString()
  notes?: string;

  @ApiPropertyOptional()
  @IsOptional()
  @IsString()
  @MaxLength(120)
  idempotencyKey?: string;
}

export class ListInvoicesQueryDto extends PaginationQueryDto {
  @ApiPropertyOptional({ enum: InvoiceStatus })
  @IsOptional()
  @IsEnum(InvoiceStatus)
  status?: InvoiceStatus;

  @ApiPropertyOptional()
  @IsOptional()
  @IsUUID()
  projectId?: string;
}

export class CreateExpenseDto {
  @ApiPropertyOptional()
  @IsOptional()
  @IsUUID()
  projectId?: string;

  @ApiProperty({ example: 'Cloud hosting — November' })
  @IsString()
  @MaxLength(200)
  title!: string;

  @ApiPropertyOptional({ enum: ExpenseCategory, default: ExpenseCategory.OTHER })
  @IsOptional()
  @IsEnum(ExpenseCategory)
  category?: ExpenseCategory;

  @ApiProperty({ example: '8500.00' })
  @IsNumberString()
  amount!: string;

  @ApiPropertyOptional({ example: 'INR', default: 'INR' })
  @IsOptional()
  @IsString()
  @MaxLength(3)
  currency?: string;

  @ApiProperty({ example: '2026-11-24T00:00:00.000Z' })
  @IsDateString()
  expenseDate!: string;

  @ApiPropertyOptional()
  @IsOptional()
  @IsString()
  @MaxLength(500)
  receiptUrl?: string;

  @ApiPropertyOptional()
  @IsOptional()
  @IsString()
  notes?: string;
}

export class ListExpensesQueryDto extends PaginationQueryDto {
  @ApiPropertyOptional({ enum: ExpenseStatus })
  @IsOptional()
  @IsEnum(ExpenseStatus)
  status?: ExpenseStatus;

  @ApiPropertyOptional({ enum: ExpenseCategory })
  @IsOptional()
  @IsEnum(ExpenseCategory)
  category?: ExpenseCategory;

  @ApiPropertyOptional()
  @IsOptional()
  @IsUUID()
  projectId?: string;
}

export class CreateQuoteDto {
  @ApiProperty({ example: 'QT-2026-001' })
  @IsString()
  @MaxLength(60)
  quoteNumber!: string;

  @ApiPropertyOptional()
  @IsOptional()
  @IsUUID()
  projectId?: string;

  @ApiProperty({ example: 'Kaveri Capital' })
  @IsString()
  @MaxLength(150)
  clientName!: string;

  @ApiPropertyOptional({ example: 'accounts@kavericapital.in' })
  @IsOptional()
  @IsEmail()
  clientEmail?: string;

  @ApiProperty({ example: '2026-12-31T00:00:00.000Z' })
  @IsDateString()
  validUntil!: string;

  @ApiPropertyOptional({ example: 'INR', default: 'INR' })
  @IsOptional()
  @IsString()
  @MaxLength(3)
  currency?: string;

  @ApiPropertyOptional()
  @IsOptional()
  @IsString()
  notes?: string;

  @ApiProperty({ type: [CreateInvoiceItemDto] })
  @IsArray()
  @ArrayMinSize(1)
  @ValidateNested({ each: true })
  @Type(() => CreateInvoiceItemDto)
  items!: CreateInvoiceItemDto[];
}

export class UpdateQuoteStatusDto {
  @ApiProperty({ enum: QuoteStatus })
  @IsEnum(QuoteStatus)
  status!: QuoteStatus;
}

export class ListQuotesQueryDto extends PaginationQueryDto {
  @ApiPropertyOptional({ enum: QuoteStatus })
  @IsOptional()
  @IsEnum(QuoteStatus)
  status?: QuoteStatus;
}

export class CreateVendorBillDto {
  @ApiProperty({ example: 'BILL-2026-001' })
  @IsString()
  @MaxLength(60)
  billNumber!: string;

  @ApiPropertyOptional()
  @IsOptional()
  @IsUUID()
  projectId?: string;

  @ApiProperty({ example: 'AWS India' })
  @IsString()
  @MaxLength(150)
  vendorName!: string;

  @ApiPropertyOptional({ example: 'billing@aws.example.com' })
  @IsOptional()
  @IsEmail()
  vendorEmail?: string;

  @ApiProperty({ example: '2026-12-15T00:00:00.000Z' })
  @IsDateString()
  dueDate!: string;

  @ApiPropertyOptional({ example: 'INR', default: 'INR' })
  @IsOptional()
  @IsString()
  @MaxLength(3)
  currency?: string;

  @ApiProperty({ example: '25000.00' })
  @IsNumberString()
  subtotalAmount!: string;

  @ApiPropertyOptional({ example: '4500.00', default: '0.00' })
  @IsOptional()
  @IsNumberString()
  taxAmount?: string;

  @ApiPropertyOptional()
  @IsOptional()
  @IsString()
  notes?: string;
}

export class UpdateVendorBillStatusDto {
  @ApiProperty({ enum: VendorBillStatus })
  @IsEnum(VendorBillStatus)
  status!: VendorBillStatus;
}

export class PayVendorBillDto {
  @ApiProperty({ example: '29500.00' })
  @IsNumberString()
  amount!: string;
}

export class ListVendorBillsQueryDto extends PaginationQueryDto {
  @ApiPropertyOptional({ enum: VendorBillStatus })
  @IsOptional()
  @IsEnum(VendorBillStatus)
  status?: VendorBillStatus;
}

export class CreateTaxCodeDto {
  @ApiProperty({ example: 'GST18' })
  @IsString()
  @MaxLength(32)
  code!: string;

  @ApiProperty({ example: 'GST 18%' })
  @IsString()
  @MaxLength(120)
  name!: string;

  @ApiProperty({ example: '18.00' })
  @IsNumberString()
  ratePercent!: string;

  @ApiPropertyOptional({ default: false })
  @IsOptional()
  @IsBoolean()
  isDefault?: boolean;
}

export class UpdateTaxCodeDto {
  @ApiPropertyOptional()
  @IsOptional()
  @IsString()
  @MaxLength(120)
  name?: string;

  @ApiPropertyOptional()
  @IsOptional()
  @IsNumberString()
  ratePercent?: string;

  @ApiPropertyOptional()
  @IsOptional()
  @IsBoolean()
  isDefault?: boolean;

  @ApiPropertyOptional()
  @IsOptional()
  @IsBoolean()
  isActive?: boolean;
}

export class ImportCsvDto {
  @ApiProperty({ description: 'Raw CSV text with header row' })
  @IsString()
  csvContent!: string;
}
