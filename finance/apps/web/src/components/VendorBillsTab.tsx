'use client';

import React, { useEffect, useState } from 'react';
import { apiFetch, AuthUser } from '@/lib/api';
import { ProjectField, ProjectOption } from './ProjectField';
import { CreditCard, FileSpreadsheet, Plus, Search, SendHorizonal } from 'lucide-react';
import { money, shortDate, titleCase } from '@/lib/format';
import { EmptyState, ErrorBanner, Field, Modal, PageHeader, Spinner, StatusBadge, useToast } from './ui';

const STATUSES = ['ALL', 'DRAFT', 'PENDING_APPROVAL', 'APPROVED', 'PAID', 'REJECTED'];

export function VendorBillsTab({ user }: { user: AuthUser }) {
  const toast = useToast();
  const cur = user.defaultCurrency;
  const canPay = ['COMPANY_OWNER', 'COMPANY_ADMIN', 'FINANCE_USER'].includes(user.role);

  const [bills, setBills] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('ALL');

  const [showCreate, setShowCreate] = useState(false);
  const [project, setProject] = useState<ProjectOption | null>(null);
  const [saving, setSaving] = useState(false);
  const [billNumber, setBillNumber] = useState('');
  const [vendorName, setVendorName] = useState('');
  const [vendorEmail, setVendorEmail] = useState('');
  const [dueDate, setDueDate] = useState('');
  const [subtotal, setSubtotal] = useState('');
  const [tax, setTax] = useState('0');
  const [notes, setNotes] = useState('');

  async function load() {
    setError(null);
    try {
      const res = await apiFetch<{ items: any[] }>('/finance/vendor-bills?limit=100');
      setBills(res.items);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => { load(); }, [user.tenantId]);

  const filtered = bills.filter((b) => {
    const s = query.trim().toLowerCase();
    return (status === 'ALL' || b.status === status) &&
      (!s || b.billNumber.toLowerCase().includes(s) || b.vendorName.toLowerCase().includes(s));
  });

  async function createBill(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      await apiFetch('/finance/vendor-bills', {
        method: 'POST',
        body: JSON.stringify({
          ...(project ? { projectId: project.id } : {}),
          billNumber: billNumber.trim(),
          vendorName: vendorName.trim(),
          ...(vendorEmail.trim() ? { vendorEmail: vendorEmail.trim() } : {}),
          dueDate: new Date(dueDate).toISOString(),
          currency: cur,
          subtotalAmount: String(subtotal),
          taxAmount: String(tax || 0),
          ...(notes.trim() ? { notes: notes.trim() } : {}),
        }),
      });
      toast(`Vendor bill ${billNumber.trim()} saved`);
      setShowCreate(false);
      setProject(null);
      setBillNumber(''); setVendorName(''); setVendorEmail(''); setDueDate(''); setSubtotal(''); setTax('0'); setNotes('');
      await load();
    } catch (err: any) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function submitForApproval(bill: any) {
    try {
      await apiFetch(`/approvals/vendor-bills/${bill.id}/submit`, {
        method: 'POST', body: JSON.stringify({ reason: `Vendor bill ${bill.billNumber}` }),
      });
      toast(`Bill ${bill.billNumber} submitted for approval`);
      await load();
    } catch (err: any) {
      toast(err.message, 'error');
    }
  }

  async function payFull(bill: any) {
    const remaining = (Number(bill.totalAmount) - Number(bill.paidAmount)).toFixed(2);
    try {
      await apiFetch(`/finance/vendor-bills/${bill.id}/pay`, {
        method: 'POST', body: JSON.stringify({ amount: remaining }),
      });
      toast(`Bill ${bill.billNumber} marked paid`);
      await load();
    } catch (err: any) {
      toast(err.message, 'error');
    }
  }

  if (loading) return <Spinner label="Loading vendor bills…" />;

  return (
    <div className="animate-fade-up">
      <PageHeader
        title="Vendor Bills"
        description="Track supplier bills (accounts payable), route for approval, and record payments."
        actions={<button onClick={() => setShowCreate(true)} className="btn-primary"><Plus className="h-4 w-4" /> New vendor bill</button>}
      />
      {error && <ErrorBanner message={error} onClose={() => setError(null)} />}

      <section className="card overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="relative sm:w-72">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search bill # or vendor" className="field pl-9" />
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
          <EmptyState icon={FileSpreadsheet} title="No vendor bills found" description="Record a supplier bill to manage accounts payable." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead className="border-b border-slate-200 bg-slate-50/70">
                <tr>
                  <th className="th">Bill #</th><th className="th">Vendor</th><th className="th">Status</th>
                  <th className="th">Due</th><th className="th text-right">Total</th><th className="th text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filtered.map((b) => (
                  <tr key={b.id} className="hover:bg-slate-50/70">
                    <td className="td font-mono text-xs font-semibold text-slate-900">{b.billNumber}</td>
                    <td className="td font-medium text-slate-900">{b.vendorName}</td>
                    <td className="td"><StatusBadge status={b.status} /></td>
                    <td className="td text-slate-500">{shortDate(b.dueDate)}</td>
                    <td className="td tabular text-right font-semibold text-slate-900">{money(b.totalAmount, b.currency)}</td>
                    <td className="td">
                      <div className="flex justify-end gap-1.5">
                        {(b.status === 'DRAFT' || b.status === 'REJECTED') && (
                          <button onClick={() => submitForApproval(b)} className="btn-primary btn-sm">
                            <SendHorizonal className="h-3.5 w-3.5" /> Submit
                          </button>
                        )}
                        {canPay && b.status === 'APPROVED' && (
                          <button onClick={() => payFull(b)} className="btn-success btn-sm">
                            <CreditCard className="h-3.5 w-3.5" /> Mark Paid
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

      <Modal open={showCreate} onClose={() => setShowCreate(false)} title="New vendor bill"
        footer={<>
          <button type="button" onClick={() => setShowCreate(false)} className="btn-secondary">Cancel</button>
          <button type="submit" form="bill-form" disabled={saving} className="btn-primary">{saving ? 'Saving…' : 'Save bill'}</button>
        </>}>
        <form id="bill-form" onSubmit={createBill} className="space-y-4">
          <ProjectField value={project} onChange={setProject} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Bill number" required><input required value={billNumber} onChange={(e) => setBillNumber(e.target.value)} placeholder="BILL-2026-001" className="field" /></Field>
            <Field label="Due date" required><input required type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} className="field" /></Field>
            <Field label="Vendor name" required><input required value={vendorName} onChange={(e) => setVendorName(e.target.value)} placeholder="AWS India" className="field" /></Field>
            <Field label="Vendor email"><input type="email" value={vendorEmail} onChange={(e) => setVendorEmail(e.target.value)} className="field" /></Field>
            <Field label={`Subtotal (${cur})`} required><input required type="number" step="0.01" value={subtotal} onChange={(e) => setSubtotal(e.target.value)} className="field" /></Field>
            <Field label={`Tax (${cur})`}><input type="number" step="0.01" value={tax} onChange={(e) => setTax(e.target.value)} className="field" /></Field>
          </div>
          <Field label="Notes"><textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} className="field resize-none" /></Field>
        </form>
      </Modal>
    </div>
  );
}
