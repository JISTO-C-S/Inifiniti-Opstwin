-- CreateEnum
CREATE TYPE "LedgerAccountType" AS ENUM ('ASSET', 'LIABILITY', 'EQUITY', 'REVENUE', 'EXPENSE');

-- CreateTable
CREATE TABLE "LedgerAccount" (
    "id" UUID NOT NULL,
    "tenantId" UUID NOT NULL,
    "code" VARCHAR(30) NOT NULL,
    "name" VARCHAR(120) NOT NULL,
    "type" "LedgerAccountType" NOT NULL,

    CONSTRAINT "LedgerAccount_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "LedgerJournal" (
    "id" UUID NOT NULL,
    "tenantId" UUID NOT NULL,
    "reference" VARCHAR(80) NOT NULL,
    "memo" VARCHAR(200) NOT NULL,
    "currency" VARCHAR(3) NOT NULL,
    "postedOn" DATE NOT NULL,
    "createdAt" TIMESTAMPTZ(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "LedgerJournal_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "LedgerLine" (
    "id" UUID NOT NULL,
    "tenantId" UUID NOT NULL,
    "journalId" UUID NOT NULL,
    "accountId" UUID NOT NULL,
    "debit" DECIMAL(14,2) NOT NULL,
    "credit" DECIMAL(14,2) NOT NULL,

    CONSTRAINT "LedgerLine_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE UNIQUE INDEX "LedgerAccount_tenantId_code_key" ON "LedgerAccount"("tenantId", "code");

-- CreateIndex
CREATE UNIQUE INDEX "LedgerAccount_tenantId_id_key" ON "LedgerAccount"("tenantId", "id");

-- CreateIndex
CREATE INDEX "LedgerJournal_tenantId_currency_postedOn_idx" ON "LedgerJournal"("tenantId", "currency", "postedOn");

-- CreateIndex
CREATE UNIQUE INDEX "LedgerJournal_tenantId_reference_key" ON "LedgerJournal"("tenantId", "reference");

-- CreateIndex
CREATE UNIQUE INDEX "LedgerJournal_tenantId_id_key" ON "LedgerJournal"("tenantId", "id");

-- CreateIndex
CREATE INDEX "LedgerLine_tenantId_journalId_idx" ON "LedgerLine"("tenantId", "journalId");

-- CreateIndex
CREATE INDEX "LedgerLine_tenantId_accountId_idx" ON "LedgerLine"("tenantId", "accountId");

-- AddForeignKey
ALTER TABLE "LedgerAccount" ADD CONSTRAINT "LedgerAccount_tenantId_fkey" FOREIGN KEY ("tenantId") REFERENCES "Tenant"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "LedgerJournal" ADD CONSTRAINT "LedgerJournal_tenantId_fkey" FOREIGN KEY ("tenantId") REFERENCES "Tenant"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "LedgerLine" ADD CONSTRAINT "LedgerLine_tenantId_journalId_fkey" FOREIGN KEY ("tenantId", "journalId") REFERENCES "LedgerJournal"("tenantId", "id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "LedgerLine" ADD CONSTRAINT "LedgerLine_tenantId_accountId_fkey" FOREIGN KEY ("tenantId", "accountId") REFERENCES "LedgerAccount"("tenantId", "id") ON DELETE RESTRICT ON UPDATE CASCADE;

-- Every posting line has a positive amount on exactly one side.
ALTER TABLE "LedgerLine" ADD CONSTRAINT "LedgerLine_single_side_check" CHECK (
  ("debit" > 0 AND "credit" = 0) OR ("credit" > 0 AND "debit" = 0)
);
