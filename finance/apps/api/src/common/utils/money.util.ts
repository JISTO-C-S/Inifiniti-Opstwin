import Decimal from 'decimal.js';

export interface InvoiceLineInput {
  description: string;
  quantity: string | number;
  unitPrice: string | number;
  taxRatePercent?: string | number;
}

export interface ComputedInvoiceLine extends InvoiceLineInput {
  quantityDecimal: string;
  unitPriceDecimal: string;
  taxRateDecimal: string;
  subtotalDecimal: string;
  taxAmountDecimal: string;
  lineTotalDecimal: string;
}

export interface ComputedInvoiceTotals {
  lines: ComputedInvoiceLine[];
  subtotalAmount: string;
  taxAmount: string;
  totalAmount: string;
}

/**
 * Computes deterministic fixed-precision (2 decimal places) invoice line totals
 * and aggregate subtotal, tax, and grand total using Decimal.js.
 */
export function computeInvoiceTotals(items: InvoiceLineInput[]): ComputedInvoiceTotals {
  let subtotal = new Decimal(0);
  let taxTotal = new Decimal(0);

  const lines: ComputedInvoiceLine[] = items.map((item) => {
    const qty = new Decimal(item.quantity);
    const price = new Decimal(item.unitPrice);
    const taxRate = new Decimal(item.taxRatePercent ?? 0);

    const lineSubtotal = qty.mul(price).toDecimalPlaces(2, Decimal.ROUND_HALF_UP);
    const lineTax = lineSubtotal
      .mul(taxRate)
      .div(100)
      .toDecimalPlaces(2, Decimal.ROUND_HALF_UP);
    const lineTotal = lineSubtotal.plus(lineTax).toDecimalPlaces(2, Decimal.ROUND_HALF_UP);

    subtotal = subtotal.plus(lineSubtotal);
    taxTotal = taxTotal.plus(lineTax);

    return {
      ...item,
      quantityDecimal: qty.toFixed(2),
      unitPriceDecimal: price.toFixed(2),
      taxRateDecimal: taxRate.toFixed(2),
      subtotalDecimal: lineSubtotal.toFixed(2),
      taxAmountDecimal: lineTax.toFixed(2),
      lineTotalDecimal: lineTotal.toFixed(2),
    };
  });

  const total = subtotal.plus(taxTotal).toDecimalPlaces(2, Decimal.ROUND_HALF_UP);

  return {
    lines,
    subtotalAmount: subtotal.toFixed(2),
    taxAmount: taxTotal.toFixed(2),
    totalAmount: total.toFixed(2),
  };
}

export function addMoney(a: string | number, b: string | number): string {
  return new Decimal(a).plus(new Decimal(b)).toDecimalPlaces(2, Decimal.ROUND_HALF_UP).toFixed(2);
}

export function subtractMoney(a: string | number, b: string | number): string {
  return new Decimal(a).minus(new Decimal(b)).toDecimalPlaces(2, Decimal.ROUND_HALF_UP).toFixed(2);
}

export function compareMoney(a: string | number, b: string | number): number {
  return new Decimal(a).comparedTo(new Decimal(b));
}
