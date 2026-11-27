import { addMoney, compareMoney, computeInvoiceTotals, subtractMoney } from './money.util';

describe('money.util (Fixed-Precision Decimal Calculations)', () => {
  it('computes invoice line totals, tax, and grand total without floating-point drift', () => {
    const result = computeInvoiceTotals([
      { description: 'Consulting', quantity: '3', unitPrice: '19.99', taxRatePercent: '18' },
      { description: 'Hosting', quantity: '1.5', unitPrice: '100.00', taxRatePercent: '18' },
    ]);

    // Line 1: 3 * 19.99 = 59.97; tax = 59.97 * 0.18 = 10.7946 -> 10.79; total = 70.76
    expect(result.lines[0].subtotalDecimal).toBe('59.97');
    expect(result.lines[0].taxAmountDecimal).toBe('10.79');
    expect(result.lines[0].lineTotalDecimal).toBe('70.76');

    // Line 2: 1.5 * 100.00 = 150.00; tax = 27.00; total = 177.00
    expect(result.lines[1].lineTotalDecimal).toBe('177.00');

    expect(result.subtotalAmount).toBe('209.97');
    expect(result.taxAmount).toBe('37.79');
    expect(result.totalAmount).toBe('247.76');
  });

  it('handles 0.1 + 0.2 accurately', () => {
    expect(addMoney('0.10', '0.20')).toBe('0.30');
    expect(subtractMoney('100.00', '33.33')).toBe('66.67');
    expect(compareMoney('100.00', '100')).toBe(0);
    expect(compareMoney('100.01', '100.00')).toBe(1);
  });
});
