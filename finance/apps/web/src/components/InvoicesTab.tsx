'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { apiFetch, AuthUser } from '@/lib/api';
import { ProjectField, ProjectOption } from './ProjectField';
import { OrderInvoiceDialog } from './OrderInvoiceDialog';
import {
  AlertTriangle, Ban, CircleDollarSign, CreditCard, Download, FileDown, Percent, Plus, Printer, Receipt, ReceiptText, Search, Send, Trash2, Upload, Wallet,
} from 'lucide-react';
import { money, shortDate } from '@/lib/format';
import {
  EmptyState, ErrorBanner, Field, KpiCard, Modal, PageHeader, Spinner, StatusBadge, useToast,
} from './ui';


interface Line { description: string; quantity: string; unitPrice: string; taxRatePercent: string }
const blankLine = (): Line => ({ description: '', quantity: '1', unitPrice: '', taxRatePercent: '18' });
const STATUSES = ['ALL', 'DRAFT', 'SENT', 'PARTIALLY_PAID', 'PAID', 'OVERDUE', 'VOID'];
const METHODS = ['BANK_TRANSFER', 'UPI', 'CARD', 'CHEQUE', 'CASH'];

function download(filename: string, content: string) {
  const url = URL.createObjectURL(new Blob([content], { type: 'text/csv;charset=utf-8;' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function InvoicesTab({ user }: { user: AuthUser }) {
  const toast = useToast();
  const cur = user.defaultCurrency;
  const canManage = ['COMPANY_OWNER', 'COMPANY_ADMIN', 'FINANCE_USER'].includes(user.role);

  const [invoices, setInvoices] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('ALL');

  // create modal
  const [showCreate, setShowCreate] = useState(false);
  const [showOrder, setShowOrder] = useState(false);
  const [project, setProject] = useState<ProjectOption | null>(null);
  const [saving, setSaving] = useState(false);
  const [invNum, setInvNum] = useState('');
  const [clientName, setClientName] = useState('');
  const [clientEmail, setClientEmail] = useState('');
  const [dueDate, setDueDate] = useState('');
  const [notes, setNotes] = useState('');
  const [lines, setLines] = useState<Line[]>([blankLine()]);

  // payment modal
  const [payFor, setPayFor] = useState<any | null>(null);
  const [payAmount, setPayAmount] = useState('');
  const [payMethod, setPayMethod] = useState('BANK_TRANSFER');
  const [payRef, setPayRef] = useState('');

  // print, import & tax codes modals
  const [printInv, setPrintInv] = useState<any | null>(null);
  const [showImport, setShowImport] = useState(false);
  const [csvText, setCsvText] = useState('invoiceNumber,clientName,clientEmail,dueDate,currency,description,quantity,unitPrice,taxRatePercent\nINV-2026-099,Demo Client,accounts@demo.in,2026-12-30,INR,Retainer Fee,1,50000,18');
  const [importRes, setImportRes] = useState<any | null>(null);
  const [showTaxCodes, setShowTaxCodes] = useState(false);
  const [taxCodes, setTaxCodes] = useState<any[]>([]);
  const [taxCode, setTaxCode] = useState('');
  const [taxName, setTaxName] = useState('');
  const [taxRate, setTaxRate] = useState('18');

  async function load() {
    setError(null);
    try {
      const res = await apiFetch<{ items: any[] }>('/finance/invoices?limit=100');
      setInvoices(res.items);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => { load(); }, [user.tenantId]);

  const totals = useMemo(() => {
    let sub = 0, tax = 0;
    for (const l of lines) {
      const line = Number(l.quantity || 0) * Number(l.unitPrice || 0);
      sub += line;
      tax += line * (Number(l.taxRatePercent || 0) / 100);
    }
    return { sub, tax, total: sub + tax };
  }, [lines]);

  const filtered = invoices.filter((i) => {
    const q = query.trim().toLowerCase();
    return (status === 'ALL' || i.status === status) &&
      (!q || i.invoiceNumber.toLowerCase().includes(q) || i.clientName.toLowerCase().includes(q));
  });

  const stats = useMemo(() => {
    const live = invoices.filter((i) => i.status !== 'VOID' && i.currency === cur);
    const billed = live.reduce((a, i) => a + Number(i.totalAmount), 0);
    const bal = live.reduce((a, i) => a + Number(i.balanceAmount ?? Number(i.totalAmount) - Number(i.paidAmount)), 0);
    return { billed, bal, collected: billed - bal };
  }, [invoices, cur]);

  function updateLine(idx: number, patch: Partial<Line>) {
    setLines((ls) => ls.map((l, i) => (i === idx ? { ...l, ...patch } : l)));
  }

  function resetCreate() {
    setInvNum(''); setClientName(''); setClientEmail(''); setDueDate(''); setNotes('');
    setLines([blankLine()]);
  }

  async function createInvoice(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await apiFetch('/finance/invoices', {
        method: 'POST',
        body: JSON.stringify({
          ...(project ? { projectId: project.id } : {}),
          invoiceNumber: invNum.trim(),
          clientName: clientName.trim(),
          ...(clientEmail.trim() ? { clientEmail: clientEmail.trim() } : {}),
          ...(notes.trim() ? { notes: notes.trim() } : {}),
          dueDate: new Date(dueDate).toISOString(),
          currency: cur,
          idempotencyKey: `inv-${invNum.trim()}-${Date.now()}`,
          items: lines.map((l) => ({
            description: l.description.trim(),
            quantity: String(l.quantity),
            unitPrice: String(l.unitPrice),
            taxRatePercent: String(l.taxRatePercent || 0),
          })),
        }),
      });
      toast(`Invoice ${invNum} created as draft`);
      setShowCreate(false);
      setProject(null);
      resetCreate();
      await load();
    } catch (err: any) {
      setError(err.message);
      setShowCreate(false);
    } finally {
      setSaving(false);
    }
  }

  async function setInvoiceStatus(inv: any, next: string, msg: string) {
    try {
      await apiFetch(`/finance/invoices/${inv.id}/status`, { method: 'PATCH', body: JSON.stringify({ status: next }) });
      toast(msg);
      await load();
    } catch (err: any) {
      toast(err.message, 'error');
    }
  }

  function openPayment(inv: any) {
    setPayFor(inv);
    setPayAmount(String(inv.balanceAmount));
    setPayMethod('BANK_TRANSFER');
    setPayRef('');
  }

  async function recordPayment(e: React.FormEvent) {
    e.preventDefault();
    if (!payFor) return;
    setSaving(true);
    try {
      await apiFetch(`/finance/invoices/${payFor.id}/payments`, {
        method: 'POST',
        body: JSON.stringify({
          amount: String(payAmount),
          paymentMethod: payMethod,
          referenceNumber: payRef.trim() || `PAY-${Date.now()}`,
          idempotencyKey: `pay-${payFor.id}-${Date.now()}`,
        }),
      });
      toast(`Payment recorded for ${payFor.invoiceNumber}`);
      setPayFor(null);
      await load();
    } catch (err: any) {
      toast(err.message, 'error');
    } finally {
      setSaving(false);
    }
  }

  async function exportAll() {
    try {
      download(`invoices-${new Date().toISOString().slice(0, 10)}.csv`, await apiFetch<string>('/finance/invoices/export'));
      toast('Invoice report exported');
    } catch (err: any) { toast(err.message, 'error'); }
  }

  async function exportOne(inv: any) {
    try {
      download(`${inv.invoiceNumber}.csv`, await apiFetch<string>(`/finance/invoices/${inv.id}/export`));
    } catch (err: any) { toast(err.message, 'error'); }
  }

  async function checkOverdue() {
    try {
      const res = await apiFetch<{ updatedCount: number }>('/finance/invoices/check-overdue', { method: 'POST' });
      toast(res.updatedCount > 0 ? `${res.updatedCount} invoice(s) marked OVERDUE` : 'No overdue invoices found');
      await load();
    } catch (err: any) { toast(err.message, 'error'); }
  }

  async function importCsv() {
    setSaving(true);
    try {
      const res = await apiFetch('/finance/invoices/import', {
        method: 'POST', body: JSON.stringify({ csvContent: csvText }),
      });
      setImportRes(res);
      toast(`Imported ${res.importedCount} invoice(s)`);
      await load();
    } catch (err: any) { toast(err.message, 'error'); } finally { setSaving(false); }
  }

  async function loadTaxCodes() {
    try {
      const res = await apiFetch<{ items: any[] }>('/finance/tax-codes');
      setTaxCodes(res.items);
    } catch {}
  }

  async function createTaxCode(e: React.FormEvent) {
    e.preventDefault();
    try {
      await apiFetch('/finance/tax-codes', {
        method: 'POST',
        body: JSON.stringify({ code: taxCode.trim(), name: taxName.trim(), ratePercent: String(taxRate) }),
      });
      setTaxCode(''); setTaxName('');
      toast('Tax code created');
      await loadTaxCodes();
    } catch (err: any) { toast(err.message, 'error'); }
  }

  async function deleteTaxCode(id: string) {
    try {
      await apiFetch(`/finance/tax-codes/${id}`, { method: 'DELETE' });
      await loadTaxCodes();
    } catch (err: any) { toast(err.message, 'error'); }
  }

  if (loading) return <Spinner label="Loading invoices…" />;

  return (
    <div className="animate-fade-up">
      <PageHeader
        title="Invoices"
        description="Create customer invoices, track collections and record payments."
        actions={<>
          {canManage && (
            <button onClick={checkOverdue} className="btn-secondary" title="Check & mark overdue invoices">
              <AlertTriangle className="h-4 w-4" /> Check Overdue
            </button>
          )}
          {canManage && (
            <button onClick={() => { loadTaxCodes(); setShowTaxCodes(true); }} className="btn-secondary">
              <Percent className="h-4 w-4" /> Tax Codes
            </button>
          )}
          {canManage && (
            <button onClick={() => { setImportRes(null); setShowImport(true); }} className="btn-secondary">
              <Upload className="h-4 w-4" /> Import CSV
            </button>
          )}
          {canManage && (
            <button onClick={exportAll} className="btn-secondary"><Download className="h-4 w-4" /> Export CSV</button>
          )}
          {canManage && <button onClick={() => setShowOrder(true)} className="btn-secondary">Invoice a sales order</button>}
          {canManage && (
            <button onClick={() => setShowCreate(true)} className="btn-primary"><Plus className="h-4 w-4" /> New invoice</button>
          )}
        </>}
      />
      {error && <ErrorBanner message={error} onClose={() => setError(null)} />}
      {showOrder && <OrderInvoiceDialog onClose={() => setShowOrder(false)} onCreated={invoice => {
        setShowOrder(false);
        setStatus('ALL');
        setQuery(invoice.invoiceNumber);
        toast('Invoice ' + invoice.invoiceNumber + ' is available.');
        void load();
      }} />}

      <div className="mb-6 grid gap-4 sm:grid-cols-3">
        <KpiCard label={`Billed · ${cur}`} value={money(stats.billed, cur)} icon={ReceiptText} />
        <KpiCard label={`Collected · ${cur}`} value={money(stats.collected, cur)} icon={CircleDollarSign} tone="green" />
        <KpiCard label={`Balance due · ${cur}`} value={money(stats.bal, cur)} icon={Wallet} tone="amber" />
      </div>

      <section className="card overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="relative sm:w-72">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search invoice # or client" className="field pl-9" />
          </div>
          <div className="flex gap-1 overflow-x-auto rounded-lg bg-slate-100 p-1">
            {STATUSES.map((s) => (
              <button key={s} onClick={() => setStatus(s)}
                className={`whitespace-nowrap rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                  status === s ? 'bg-white text-brand-700 shadow-sm' : 'text-slate-600 hover:text-slate-900'}`}>
                {s === 'ALL' ? 'All' : s.replace('_', ' ').toLowerCase().replace(/^\w/, (c) => c.toUpperCase())}
              </button>
            ))}
          </div>
        </div>

        {filtered.length === 0 ? (
          <EmptyState icon={Receipt} title="No invoices found"
            description={invoices.length ? 'Try a different search or status filter.' : 'Create your first invoice to start billing clients.'}
            action={canManage && !invoices.length ? <button onClick={() => setShowCreate(true)} className="btn-primary"><Plus className="h-4 w-4" /> New invoice</button> : undefined} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead className="border-b border-slate-200 bg-slate-50/70">
                <tr>
                  <th className="th">Invoice</th><th className="th">Client</th><th className="th">Status</th>
                  <th className="th">Due</th><th className="th text-right">Total</th>
                  <th className="th text-right">Balance</th>{canManage && <th className="th text-right">Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filtered.map((inv) => {
                  const settled = inv.status === 'PAID' || inv.status === 'VOID';
                  return (
                    <tr key={inv.id} className="transition-colors hover:bg-slate-50/70">
                      <td className="td font-mono text-xs font-semibold text-slate-900">{inv.invoiceNumber}</td>
                      <td className="td font-medium text-slate-900">{inv.clientName}</td>
                      <td className="td"><StatusBadge status={inv.status} /></td>
                      <td className="td text-slate-500">{shortDate(inv.dueDate)}</td>
                      <td className="td tabular text-right font-semibold text-slate-900">{money(inv.totalAmount, inv.currency)}</td>
                      <td className={`td tabular text-right font-semibold ${Number(inv.balanceAmount) > 0 && inv.status !== 'VOID' ? 'text-amber-600' : 'text-slate-400'}`}>
                        {money(inv.balanceAmount, inv.currency)}
                      </td>
                      {canManage && (
                        <td className="td">
                          <div className="flex justify-end gap-1.5">
                            {inv.status === 'DRAFT' && (
                              <button onClick={() => setInvoiceStatus(inv, 'SENT', `${inv.invoiceNumber} marked as sent`)} className="btn-secondary btn-sm" title="Mark as sent">
                                <Send className="h-3.5 w-3.5" /> Send
                              </button>
                            )}
                            {!settled && inv.status !== 'DRAFT' && (
                              <button onClick={() => openPayment(inv)} className="btn-success btn-sm">
                                <CreditCard className="h-3.5 w-3.5" /> Record payment
                              </button>
                            )}
                            <button onClick={() => setPrintInv(inv)} className="btn-ghost btn-sm" title="Print / PDF" aria-label="Print invoice">
                              <Printer className="h-4 w-4" />
                            </button>
                            <button onClick={() => exportOne(inv)} className="btn-ghost btn-sm" title="Download CSV" aria-label="Download CSV">
                              <FileDown className="h-4 w-4" />
                            </button>
                            {!settled && Number(inv.paidAmount) === 0 && (
                              <button onClick={() => setInvoiceStatus(inv, 'VOID', `${inv.invoiceNumber} voided`)}
                                className="btn-ghost btn-sm text-rose-600 hover:bg-rose-50" title="Void invoice" aria-label="Void invoice">
                                <Ban className="h-4 w-4" />
                              </button>
                            )}
                          </div>
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Create invoice */}
      <Modal open={showCreate} onClose={() => setShowCreate(false)} size="xl" title="New invoice"
        subtitle="Totals are calculated automatically. The invoice is saved as a draft."
        footer={<>
          <button type="button" onClick={() => setShowCreate(false)} className="btn-secondary">Cancel</button>
          <button type="submit" form="invoice-form" disabled={saving} className="btn-primary">
            {saving ? 'Saving…' : 'Create invoice'}
          </button>
        </>}>
        <form id="invoice-form" onSubmit={createInvoice} className="space-y-6">
          <ProjectField value={project} onChange={(selected) => {
            setProject(selected);
            if (selected) {
              setClientName(selected.clientName);
              setClientEmail(selected.clientEmail);
            }
          }} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Invoice number" required>
              <input required value={invNum} onChange={(e) => setInvNum(e.target.value)} placeholder="INV-2026-003" className="field font-mono" />
            </Field>
            <Field label="Due date" required>
              <input type="date" required value={dueDate} onChange={(e) => setDueDate(e.target.value)} className="field" />
            </Field>
            <Field label="Client name" required>
              <input required value={clientName} onChange={(e) => setClientName(e.target.value)} placeholder="Kaveri Capital" className="field" />
            </Field>
            <Field label="Client email">
              <input type="email" value={clientEmail} onChange={(e) => setClientEmail(e.target.value)} placeholder="accounts@client.com" className="field" />
            </Field>
          </div>

          <div>
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900">Line items</h3>
              <button type="button" onClick={() => setLines((l) => [...l, blankLine()])} className="btn-ghost btn-sm text-brand-600">
                <Plus className="h-3.5 w-3.5" /> Add item
              </button>
            </div>
            <div className="hidden grid-cols-12 gap-2 px-1 pb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500 sm:grid">
              <span className="col-span-5">Description</span><span className="col-span-1">Qty</span>
              <span className="col-span-2">Unit price</span><span className="col-span-2">Tax %</span><span className="col-span-2 text-right">Amount</span>
            </div>
            <div className="space-y-2">
              {lines.map((l, i) => {
                const amount = Number(l.quantity || 0) * Number(l.unitPrice || 0);
                return (
                  <div key={i} className="grid grid-cols-12 items-center gap-2">
                    <input required placeholder="Description" value={l.description} onChange={(e) => updateLine(i, { description: e.target.value })} className="field col-span-12 sm:col-span-5" />
                    <input required type="number" min="0" step="0.01" aria-label="Quantity" value={l.quantity} onChange={(e) => updateLine(i, { quantity: e.target.value })} className="field col-span-3 sm:col-span-1" />
                    <input required type="number" min="0" step="0.01" aria-label="Unit price" placeholder="0.00" value={l.unitPrice} onChange={(e) => updateLine(i, { unitPrice: e.target.value })} className="field col-span-4 sm:col-span-2" />
                    <input type="number" min="0" step="0.01" aria-label="Tax percent" value={l.taxRatePercent} onChange={(e) => updateLine(i, { taxRatePercent: e.target.value })} className="field col-span-3 sm:col-span-2" />
                    <div className="col-span-2 flex items-center justify-end gap-1">
                      <span className="tabular hidden text-sm font-semibold text-slate-700 sm:inline">{money(amount, cur)}</span>
                      <button type="button" disabled={lines.length === 1} onClick={() => setLines((ls) => ls.filter((_, j) => j !== i))}
                        aria-label="Remove item" className="rounded p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-30">
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Notes">
              <textarea rows={4} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Payment terms, bank details, thank-you note…" className="field resize-none" />
            </Field>
            <dl className="space-y-2 rounded-lg bg-slate-50 p-4 text-sm">
              <div className="flex justify-between"><dt className="text-slate-500">Subtotal</dt><dd className="tabular font-medium">{money(totals.sub, cur)}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">Tax</dt><dd className="tabular font-medium">{money(totals.tax, cur)}</dd></div>
              <div className="flex justify-between border-t border-slate-200 pt-2 text-base"><dt className="font-bold">Total</dt><dd className="tabular font-bold text-slate-900">{money(totals.total, cur)}</dd></div>
            </dl>
          </div>
        </form>
      </Modal>

      {/* Record payment */}
      <Modal open={!!payFor} onClose={() => setPayFor(null)} title="Record payment"
        subtitle={payFor ? `${payFor.invoiceNumber} · ${payFor.clientName} · balance ${money(payFor.balanceAmount, payFor.currency)}` : ''}
        footer={<>
          <button type="button" onClick={() => setPayFor(null)} className="btn-secondary">Cancel</button>
          <button type="submit" form="payment-form" disabled={saving} className="btn-success">{saving ? 'Saving…' : 'Record payment'}</button>
        </>}>
        <form id="payment-form" onSubmit={recordPayment} className="space-y-4">
          <Field label="Amount received" required hint="Enter a smaller amount for a partial payment.">
            <input required type="number" min="0.01" step="0.01" max={payFor?.balanceAmount} value={payAmount} onChange={(e) => setPayAmount(e.target.value)} className="field" />
          </Field>
          <Field label="Payment method" required>
            <select value={payMethod} onChange={(e) => setPayMethod(e.target.value)} className="field">
              {METHODS.map((m) => <option key={m} value={m}>{m.replace('_', ' ')}</option>)}
            </select>
          </Field>
          <Field label="Reference number">
            <input value={payRef} onChange={(e) => setPayRef(e.target.value)} placeholder="UTR / cheque no. (optional)" className="field font-mono" />
          </Field>
        </form>
      </Modal>

      {/* Printable / PDF Invoice Preview */}
      <Modal open={!!printInv} onClose={() => setPrintInv(null)} size="xl" title={`Invoice ${printInv?.invoiceNumber ?? ''}`}
        footer={<>
          <button type="button" onClick={() => setPrintInv(null)} className="btn-secondary">Close</button>
          <button type="button" onClick={() => window.print()} className="btn-primary"><Printer className="h-4 w-4" /> Print / Save PDF</button>
        </>}>
        {printInv && (
          <div className="space-y-5 rounded-lg border border-slate-200 bg-white p-6 text-sm">
            <div className="flex justify-between border-b border-slate-200 pb-4">
              <div>
                <p className="text-lg font-bold text-slate-900">{user.tenantName}</p>
                <p className="text-xs text-slate-500">Tax Invoice · {printInv.invoiceNumber}</p>
              </div>
              <div className="text-right">
                <p className="font-semibold text-slate-900">Bill To: {printInv.clientName}</p>
                {printInv.clientEmail && <p className="text-xs text-slate-500">{printInv.clientEmail}</p>}
                <p className="text-xs text-slate-500">Due: {shortDate(printInv.dueDate)}</p>
              </div>
            </div>
            <table className="w-full text-left">
              <thead>
                <tr className="border-b border-slate-200 text-xs uppercase text-slate-500">
                  <th className="py-2">Description</th><th className="py-2 text-right">Qty</th>
                  <th className="py-2 text-right">Unit Price</th><th className="py-2 text-right">Tax %</th><th className="py-2 text-right">Line Total</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(printInv.items ?? []).map((it: any) => (
                  <tr key={it.id}>
                    <td className="py-2">{it.description}</td>
                    <td className="py-2 text-right tabular">{it.quantity}</td>
                    <td className="py-2 text-right tabular">{money(it.unitPrice, printInv.currency)}</td>
                    <td className="py-2 text-right tabular">{it.taxRatePercent}%</td>
                    <td className="py-2 text-right tabular font-semibold">{money(it.lineTotal, printInv.currency)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="flex justify-end border-t border-slate-200 pt-4">
              <div className="w-60 space-y-1">
                <div className="flex justify-between text-slate-600"><span>Subtotal</span><span className="tabular">{money(printInv.subtotalAmount, printInv.currency)}</span></div>
                <div className="flex justify-between text-slate-600"><span>Tax</span><span className="tabular">{money(printInv.taxAmount, printInv.currency)}</span></div>
                <div className="flex justify-between text-base font-bold text-slate-900"><span>Total</span><span className="tabular">{money(printInv.totalAmount, printInv.currency)}</span></div>
                <div className="flex justify-between text-xs text-slate-500"><span>Paid</span><span className="tabular">{money(printInv.paidAmount, printInv.currency)}</span></div>
              </div>
            </div>
          </div>
        )}
      </Modal>

      {/* CSV Import */}
      <Modal open={showImport} onClose={() => setShowImport(false)} title="Import invoices from CSV"
        subtitle="Columns: invoiceNumber, clientName, clientEmail, dueDate, currency, description, quantity, unitPrice, taxRatePercent"
        footer={<>
          <button type="button" onClick={() => setShowImport(false)} className="btn-secondary">Close</button>
          <button type="button" onClick={importCsv} disabled={saving} className="btn-primary">{saving ? 'Importing…' : 'Import CSV'}</button>
        </>}>
        <div className="space-y-3">
          <textarea rows={6} value={csvText} onChange={(e) => setCsvText(e.target.value)} className="field font-mono text-xs" />
          {importRes && (
            <div className="rounded-lg bg-slate-50 p-3 text-xs">
              <p className="font-semibold text-slate-800">Imported: {importRes.importedCount} · Errors: {importRes.errorCount}</p>
              {importRes.errors?.map((e: any) => (
                <p key={e.row} className="text-rose-600">Row {e.row}: {e.error}</p>
              ))}
            </div>
          )}
        </div>
      </Modal>

      {/* Tax Codes */}
      <Modal open={showTaxCodes} onClose={() => setShowTaxCodes(false)} title="Tax Codes"
        subtitle="Manage reusable tax rates for invoices and quotes."
        footer={<button type="button" onClick={() => setShowTaxCodes(false)} className="btn-secondary">Close</button>}>
        <form onSubmit={createTaxCode} className="mb-4 grid grid-cols-12 gap-2">

          <input required placeholder="Code (e.g. GST18)" value={taxCode} onChange={(e) => setTaxCode(e.target.value)} className="field col-span-4" />
          <input required placeholder="Name (e.g. GST 18%)" value={taxName} onChange={(e) => setTaxName(e.target.value)} className="field col-span-5" />
          <input required type="number" step="0.01" placeholder="%" value={taxRate} onChange={(e) => setTaxRate(e.target.value)} className="field col-span-2" />
          <button type="submit" className="btn-primary col-span-1 px-2" title="Add">+</button>
        </form>
        {taxCodes.length === 0 ? (
          <p className="text-xs text-slate-500">No tax codes configured yet.</p>
        ) : (
          <ul className="divide-y divide-slate-100">
            {taxCodes.map((tc) => (
              <li key={tc.id} className="flex items-center justify-between py-2 text-sm">
                <div><span className="font-mono font-semibold">{tc.code}</span> · {tc.name}</div>
                <div className="flex items-center gap-3">
                  <span className="tabular font-semibold">{tc.ratePercent}%</span>
                  <button onClick={() => deleteTaxCode(tc.id)} className="text-slate-400 hover:text-rose-600"><Trash2 className="h-4 w-4" /></button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Modal>
    </div>
  );
}
