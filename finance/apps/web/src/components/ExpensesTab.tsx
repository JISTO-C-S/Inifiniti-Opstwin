'use client';

import React, { useEffect, useState } from 'react';
import { apiFetch, AuthUser } from '@/lib/api';
import { ProjectField, ProjectOption } from './ProjectField';
import {
  Briefcase, Building, CheckCircle2, Laptop, MoreHorizontal, Monitor, Plane, Plus, Search, SendHorizonal, Upload, Utensils, Wallet,
} from 'lucide-react';
import { money, shortDate, titleCase } from '@/lib/format';
import { EmptyState, ErrorBanner, Field, Modal, PageHeader, Spinner, StatusBadge, useToast } from './ui';

const CATEGORIES = ['TRAVEL', 'SOFTWARE', 'EQUIPMENT', 'MEALS', 'CONTRACTOR', 'OFFICE', 'OTHER'];
const CAT_ICON: Record<string, React.ElementType> = {
  TRAVEL: Plane, SOFTWARE: Laptop, EQUIPMENT: Monitor, MEALS: Utensils,
  CONTRACTOR: Briefcase, OFFICE: Building, OTHER: MoreHorizontal,
};
const FILTERS = ['ALL', 'DRAFT', 'PENDING_APPROVAL', 'APPROVED', 'REIMBURSED', 'REJECTED'];

export function ExpensesTab({ user }: { user: AuthUser }) {
  const toast = useToast();
  const cur = user.defaultCurrency;
  const canReimburse = ['COMPANY_OWNER', 'COMPANY_ADMIN', 'FINANCE_USER'].includes(user.role);
  const [expenses, setExpenses] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('ALL');

  const [showCreate, setShowCreate] = useState(false);
  const [project, setProject] = useState<ProjectOption | null>(null);
  const [saving, setSaving] = useState(false);
  const [title, setTitle] = useState('');
  const [amount, setAmount] = useState('');
  const [category, setCategory] = useState('TRAVEL');
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [notes, setNotes] = useState('');

  const [showImport, setShowImport] = useState(false);
  const [csvText, setCsvText] = useState('title,category,amount,currency,expenseDate,notes\nClient lunch,MEALS,1250.00,INR,2026-11-25,Team meeting');
  const [importRes, setImportRes] = useState<any | null>(null);

  async function load() {
    setError(null);
    try {
      const res = await apiFetch<{ items: any[] }>('/finance/expenses?limit=100');
      setExpenses(res.items);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => { load(); }, [user.tenantId]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      await apiFetch('/finance/expenses', {
        method: 'POST',
        body: JSON.stringify({
          ...(project ? { projectId: project.id } : {}),
          title: title.trim(), amount: String(amount), category, currency: cur,
          expenseDate: new Date(date).toISOString(),
          ...(notes.trim() ? { notes: notes.trim() } : {}),
        }),
      });
      toast('Expense saved as draft');
      setShowCreate(false);
      setProject(null);
      setTitle(''); setAmount(''); setNotes('');
      await load();
    } catch (err: any) {
      setError(err.message);
      setShowCreate(false);
    } finally {
      setSaving(false);
    }
  }

  async function submit(exp: any) {
    try {
      await apiFetch(`/approvals/expenses/${exp.id}/submit`, {
        method: 'POST', body: JSON.stringify({ reason: 'Submitted for approval' }),
      });
      toast(`“${exp.title}” sent for approval`);
      await load();
    } catch (err: any) {
      toast(err.message, 'error');
    }
  }

  async function reimburse(exp: any) {
    try {
      await apiFetch(`/finance/expenses/${exp.id}/reimburse`, { method: 'POST' });
      toast(`“${exp.title}” marked reimbursed`);
      await load();
    } catch (err: any) {
      toast(err.message, 'error');
    }
  }

  async function importCsv() {
    setSaving(true);
    try {
      const res = await apiFetch('/finance/expenses/import', {
        method: 'POST', body: JSON.stringify({ csvContent: csvText }),
      });
      setImportRes(res);
      toast(`Imported ${res.importedCount} expense(s)`);
      await load();
    } catch (err: any) {
      toast(err.message, 'error');
    } finally {
      setSaving(false);
    }
  }

  const filtered = expenses.filter((x) => {
    const q = query.trim().toLowerCase();
    return (filter === 'ALL' || x.status === filter) && (!q || x.title.toLowerCase().includes(q));
  });

  if (loading) return <Spinner label="Loading expenses…" />;

  return (
    <div className="animate-fade-up">
      <PageHeader title="Expenses" description="Record business expenses and submit them for approval."
        actions={<>
          <button onClick={() => { setImportRes(null); setShowImport(true); }} className="btn-secondary"><Upload className="h-4 w-4" /> Import CSV</button>
          <button onClick={() => setShowCreate(true)} className="btn-primary"><Plus className="h-4 w-4" /> New expense</button>
        </>} />
      {error && <ErrorBanner message={error} onClose={() => setError(null)} />}

      <section className="card overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="relative sm:w-72">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search expenses" className="field pl-9" />
          </div>
          <div className="flex gap-1 overflow-x-auto rounded-lg bg-slate-100 p-1">
            {FILTERS.map((s) => (
              <button key={s} onClick={() => setFilter(s)}
                className={`whitespace-nowrap rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                  filter === s ? 'bg-white text-brand-700 shadow-sm' : 'text-slate-600 hover:text-slate-900'}`}>
                {s === 'ALL' ? 'All' : s === 'PENDING_APPROVAL' ? 'Pending' : titleCase(s)}
              </button>
            ))}
          </div>
        </div>

        {filtered.length === 0 ? (
          <EmptyState icon={Wallet} title="No expenses found"
            description={expenses.length ? 'Try a different search or filter.' : 'Record an expense to get started.'} />
        ) : (
          <ul className="divide-y divide-slate-100">
            {filtered.map((exp) => {
              const Icon = CAT_ICON[exp.category] ?? MoreHorizontal;
              return (
                <li key={exp.id} className="flex flex-wrap items-center gap-4 px-5 py-4 transition-colors hover:bg-slate-50/70">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-600">
                    <Icon className="h-5 w-5" />
                  </div>
                  <div className="min-w-0 flex-1 basis-48">
                    <p className="truncate text-sm font-semibold text-slate-900">{exp.title}</p>
                    <p className="text-xs text-slate-500">
                      {titleCase(exp.category)} · {shortDate(exp.expenseDate)}{exp.incurredBy?.fullName ? ` · ${exp.incurredBy.fullName}` : ''}
                    </p>
                  </div>
                  <span className="tabular text-sm font-bold text-slate-900">{money(exp.amount, exp.currency)}</span>
                  <div className="flex w-44 items-center justify-end gap-2">
                    {exp.status === 'DRAFT' ? (
                      <button onClick={() => submit(exp)} className="btn-primary btn-sm">
                        <SendHorizonal className="h-3.5 w-3.5" /> Submit
                      </button>
                    ) : exp.status === 'APPROVED' && canReimburse ? (
                      <>
                        <StatusBadge status={exp.status} />
                        <button onClick={() => reimburse(exp)} className="btn-success btn-sm" title="Mark reimbursed">
                          <CheckCircle2 className="h-3.5 w-3.5" /> Reimburse
                        </button>
                      </>
                    ) : <StatusBadge status={exp.status} />}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <Modal open={showCreate} onClose={() => setShowCreate(false)} title="New expense"
        subtitle="Saved as a draft until you submit it for approval."
        footer={<>
          <button type="button" onClick={() => setShowCreate(false)} className="btn-secondary">Cancel</button>
          <button type="submit" form="expense-form" disabled={saving} className="btn-primary">{saving ? 'Saving…' : 'Save expense'}</button>
        </>}>
        <form id="expense-form" onSubmit={create} className="space-y-4">
          <ProjectField value={project} onChange={setProject} />
          <Field label="Title" required>
            <input required value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Flight to client workshop" className="field" />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={`Amount (${cur})`} required>
              <input required type="number" min="0.01" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="0.00" className="field" />
            </Field>
            <Field label="Date" required>
              <input required type="date" value={date} onChange={(e) => setDate(e.target.value)} className="field" />
            </Field>
          </div>
          <Field label="Category" required>
            <select value={category} onChange={(e) => setCategory(e.target.value)} className="field">
              {CATEGORIES.map((c) => <option key={c} value={c}>{titleCase(c)}</option>)}
            </select>
          </Field>
          <Field label="Notes">
            <textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} className="field resize-none" placeholder="Business purpose (optional)" />
          </Field>
        </form>
      </Modal>

      <Modal open={showImport} onClose={() => setShowImport(false)} title="Import expenses from CSV"
        subtitle="Columns: title, category, amount, currency, expenseDate, notes"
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
    </div>
  );
}
