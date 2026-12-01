ALTER TABLE "Invoice" ADD COLUMN "sourceSalesOrderId" UUID;
CREATE UNIQUE INDEX "Invoice_tenantId_sourceSalesOrderId_key" ON "Invoice"("tenantId", "sourceSalesOrderId");
