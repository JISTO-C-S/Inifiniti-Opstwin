'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { apiFetch, AuthUser } from '@/lib/api';
import { ProjectField, ProjectOption } from './ProjectField';
import { ArrowRightLeft, FileCheck2, Plus, Search, Send, Trash2 } from 'lucide-react';
import { money, shortDate, titleCase } from '@/lib/format';
import { EmptyState, ErrorBanner, Field, Modal, PageHeader, Spinner, StatusBadge, useToast } from './ui';

interface Line { description: string; quantity: string; unitPrice: string; taxRatePercent: string }
const blankLine = (): Line => ({ description: '', quantity: '1', unitPrice: '', taxRatePercent: '18' });
const STATUSES = ['ALL', 'DRAFT', 'SENT', 'ACCEPTED', 'REJECTED', 'CONVERTED'];

export function QuotesTab({ user }: { user: AuthUser }) {
  const toast = useToast();
  const cur = user.defaultCurrency;
  const canConvert = ['COMPANY_OWNER', 'COMPANY_ADMIN', 'FINANCE_USER'].includes(user.role);

  const [quotes, setQuotes] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('ALL');

  const [showCreate, setShowCreate] = useState(false);
  const [project, setProject] = useState<ProjectOption | null>(null);
  const [saving, setSaving] = useState(false);
  const [quoteNum, setQuoteNum] = useState('');
  const [clientName, setClientName] = useState('');
  const [clientEmail, setClientEmail] = useState('');
  const [validUntil, setValidUntil] = useState('');
  const [notes, setNotes] = useState('');
  const [lines, setLines] = useState<Line[]>([blankLine()]);

  async function load() {
    setError(null);
    try {
      const res = await apiFetch<{ items: any[] }>('/finance/quotes?limit=100');
      setQuotes(res.items);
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

  const filtered = quotes.filter((q) => {
    const s = query.trim().toLowerCase();
    return (status === 'ALL' || q.status === status) &&
      (!s || q.quoteNumber.toLowerCase().includes(s) || q.clientName.toLowerCase().includes(s));
  });

  async function createQuote(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      await apiFetch('/finance/quotes', {
        method: 'POST',
        body: JSON.stringify({
          ...(project ? { projectId: project.id } : {}),
          quoteNumber: quoteNum.trim(),
          clientName: clientName.trim(),
          ...(clientEmail.trim() ? { clientEmail: clientEmail.trim() } : {}),
          ...(notes.trim() ? { notes: notes.trim() } : {}),
          validUntil: new Date(validUntil).toISOString(),
          currency: cur,
          items: lines.map((l) => ({
            description: l.description.trim(),
            quantity: String(l.quantity),
            unitPrice: String(l.unitPrice),
            taxRatePercent: String(l.taxRatePercent || 0),
          })),
        }),
      });
      toast(`Quote ${quoteNum.trim()} created`);
      setShowCreate(false);
      setProject(null);
      setQuoteNum(''); setClientName(''); setClientEmail(''); setValidUntil(''); setNotes('');
      setLines([blankLine()]);
      await load();
    } catch (err: any) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function updateStatus(q: any, nextStatus: string) {
    try {
      await apiFetch(`/finance/quotes/${q.id}/status`, {
        method: 'PATCH', body: JSON.stringify({ status: nextStatus }),
      });
      toast(`Quote ${q.quoteNumber} marked ${titleCase(nextStatus)}`);
      await load();
    } catch (err: any) {
      toast(err.message, 'error');
    }
  }

  async function convertToInvoice(q: any) {
    try {
      const inv = await apiFetch(`/finance/quotes/${q.id}/convert`, { method: 'POST' });
      toast(`Converted to draft invoice ${inv.invoiceNumber}`);
      await load();
    } catch (err: any) {
      toast(err.message, 'error');
    }
  }

  if (loading) return <Spinner label="Loading quotes…" />;

  return (
    <div className="animate-fade-up">
      <PageHeader
        title="Quotes & Estimates"
        description="Create client proposals and convert accepted quotes directly into invoices."
        actions={<button onClick={() => setShowCreate(true)} className="btn-primary"><Plus className="h-4 w-4" /> New quote</button>}
      />
      {error && <ErrorBanner message={error} onClose={() => setError(null)} />}

      <section className="card overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="relative sm:w-72">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search quote # or client" className="field pl-9" />
          </div>
          <div className="flex gap-1 overflow-x-auto rounded-lg bg-slate-100 p-1">
            {STATUSES.map((s) => (
              <button key={s} onClick={() => setStatus(s)}
                className={`whitespace-nowrap rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                  status === s ? 'bg-white text-brand-700 shadow-sm' : 'text-slate-600 hover:text-slate-900'}`}>
                {s === 'ALL' ? 'All' : titleCase(s)}
              </button>
            ))}
          </div>
        </div>

        {filtered.length === 0 ? (
          <EmptyState icon={FileCheck2} title="No quotes found" description="Create a quote to send estimates to clients." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead className="border-b border-slate-200 bg-slate-50/70">
                <tr>
                  <th className="th">Quote</th><th className="th">Client</th><th className="th">Status</th>
                  <th className="th">Valid until</th><th className="th text-right">Total</th><th className="th text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filtered.map((q) => (
                  <tr key={q.id} className="hover:bg-slate-50/70">
                    <td className="td font-mono text-xs font-semibold text-slate-900">{q.quoteNumber}</td>
                    <td className="td font-medium text-slate-900">{q.clientName}</td>
                    <td className="td"><StatusBadge status={q.status} /></td>
                    <td className="td text-slate-500">{shortDate(q.validUntil)}</td>
                    <td className="td tabular text-right font-semibold text-slate-900">{money(q.totalAmount, q.currency)}</td>
                    <td className="td">
                      <div className="flex justify-end gap-1.5">
                        {q.status === 'DRAFT' && (
                          <button onClick={() => updateStatus(q, 'SENT')} className="btn-secondary btn-sm">
                            <Send className="h-3.5 w-3.5" /> Send
                          </button>
                        )}
                        {q.status === 'SENT' && (
                          <button onClick={() => updateStatus(q, 'ACCEPTED')} className="btn-secondary btn-sm">
                            Accept
                          </button>
                        )}
                        {canConvert && q.status !== 'CONVERTED' && q.status !== 'REJECTED' && (
                          <button onClick={() => convertToInvoice(q)} className="btn-success btn-sm">
                            <ArrowRightLeft className="h-3.5 w-3.5" /> Convert to Invoice
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <Modal open={showCreate} onClose={() => setShowCreate(false)} title="New quote" size="xl"
        subtitle="Totals and tax are calculated automatically."
        footer={<>
          <button type="button" onClick={() => setShowCreate(false)} className="btn-secondary">Cancel</button>
          <button type="submit" form="quote-form" disabled={saving} className="btn-primary">{saving ? 'Creating…' : 'Create quote'}</button>
        </>}>
        <form id="quote-form" onSubmit={createQuote} className="space-y-4">
          <ProjectField value={project} required={user.role === 'PROJECT_MANAGER'} onChange={(selected) => {
            setProject(selected);
            if (selected) {
              setClientName(selected.clientName);
              setClientEmail(selected.clientEmail);
            }
          }} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Quote number" required><input required value={quoteNum} onChange={(e) => setQuoteNum(e.target.value)} placeholder="QT-2026-001" className="field" /></Field>
            <Field label="Valid until" required><input required type="date" value={validUntil} onChange={(e) => setValidUntil(e.target.value)} className="field" /></Field>
            <Field label="Client name" required><input required value={clientName} onChange={(e) => setClientName(e.target.value)} placeholder="Kaveri Capital" className="field" /></Field>
            <Field label="Client email"><input type="email" value={clientEmail} onChange={(e) => setClientEmail(e.target.value)} placeholder="accounts@client.com" className="field" /></Field>
          </div>
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-600">Line items</span>
              <button type="button" onClick={() => setLines((ls) => [...ls, blankLine()])} className="text-xs font-semibold text-brand-600">+ Add line</button>
            </div>
            {lines.map((l, idx) => (
              <div key={idx} className="grid grid-cols-12 items-center gap-2">
                <input required placeholder="Description" value={l.description} onChange={(e) => setLines((ls) => ls.map((x, i) => i === idx ? { ...x, description: e.target.value } : x))} className="field col-span-5" />
                <input required type="number" step="0.01" placeholder="Qty" value={l.quantity} onChange={(e) => setLines((ls) => ls.map((x, i) => i === idx ? { ...x, quantity: e.target.value } : x))} className="field col-span-2" />
                <input required type="number" step="0.01" placeholder="Price" value={l.unitPrice} onChange={(e) => setLines((ls) => ls.map((x, i) => i === idx ? { ...x, unitPrice: e.target.value } : x))} className="field col-span-3" />
                <input type="number" step="0.01" placeholder="Tax %" value={l.taxRatePercent} onChange={(e) => setLines((ls) => ls.map((x, i) => i === idx ? { ...x, taxRatePercent: e.target.value } : x))} className="field col-span-1" />
                <button type="button" disabled={lines.length === 1} onClick={() => setLines((ls) => ls.filter((_, i) => i !== idx))} className="col-span-1 p-2 text-slate-400 hover:text-rose-600 disabled:opacity-30">
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))}
          </div>
          <div className="flex justify-end gap-6 rounded-lg bg-slate-50 px-4 py-3 text-sm">
            <span className="text-slate-500">Subtotal: <strong className="text-slate-900">{money(totals.sub, cur)}</strong></span>
            <span className="text-slate-500">Tax: <strong className="text-slate-900">{money(totals.tax, cur)}</strong></span>
            <span className="text-slate-500">Total: <strong className="text-brand-700">{money(totals.total, cur)}</strong></span>
          </div>
          <Field label="Notes"><textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} className="field resize-none" /></Field>
        </form>
      </Modal>
    </div>
  );
}
