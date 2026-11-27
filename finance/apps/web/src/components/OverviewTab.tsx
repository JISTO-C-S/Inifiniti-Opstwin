'use client';

import React, { useEffect, useState } from 'react';
import { apiFetch, AuthUser } from '@/lib/api';
import {
  ArrowRight, CircleDollarSign, FileClock, ReceiptText, RefreshCw, TrendingUp, Wallet,
} from 'lucide-react';
import { money, shortDate } from '@/lib/format';
import { EmptyState, ErrorBanner, KpiCard, PageHeader, Spinner, StatusBadge } from './ui';

interface Props { user: AuthUser; onNavigate: (tab: 'invoices' | 'expenses' | 'approvals') => void }

export function OverviewTab({ user, onNavigate }: Props) {
  const [summary, setSummary] = useState<any>(null);
  const [reports, setReports] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cur = user.defaultCurrency;

  async function load(refresh = false) {
    refresh ? setRefreshing(true) : setLoading(true);
    setError(null);
    try {
      const [s, r] = await Promise.all([
        apiFetch('/dashboard/summary'),
        apiFetch('/dashboard/reports'),
      ]);
      setSummary(s);
      setReports(r);
    } catch (e: any) {
      setError(e.message || 'Failed to load overview');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }
  useEffect(() => { load(); }, [user.tenantId]);

  if (loading) return <Spinner label="Loading financial overview…" />;

  const k = summary?.kpis ?? {};
  const f = reports?.financialSummary ?? {};
  const invoiced = Number(f.totalInvoiced ?? 0);
  const collected = Number(f.totalCollected ?? 0);
  const pct = invoiced > 0 ? Math.min(100, Math.round((collected / invoiced) * 100)) : 0;
  const categories: { category: string; amount: string }[] = reports?.expensesByCategory ?? [];
  const maxCat = Math.max(1, ...categories.map((c) => Number(c.amount)));

  return (
    <div className="animate-fade-up">
      <PageHeader
        title={`Welcome back, ${user.fullName.split(' ')[0]}`}
        description={`Financial snapshot for ${user.tenantName}.`}
        actions={
          <button onClick={() => load(true)} disabled={refreshing} className="btn-secondary">
            <RefreshCw className={`h-4 w-4 ${refreshing ? 'animate-spin' : ''}`} /> Refresh
          </button>
        }
      />
      {error && <ErrorBanner message={error} onClose={() => setError(null)} />}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Total invoiced" value={money(f.totalInvoiced, cur)} icon={ReceiptText} hint="Excludes voided invoices" />
        <KpiCard label="Collected" value={money(f.totalCollected, cur)} icon={CircleDollarSign} tone="green" hint={`${pct}% of invoiced`} />
        <KpiCard label="Outstanding" value={money(k.totalOutstandingAmount ?? f.totalOutstanding, cur)} icon={Wallet} tone="amber" hint={`${k.outstandingInvoicesCount ?? 0} open invoice(s)`} />
        <KpiCard label="Pending approvals" value={k.pendingApprovalsCount ?? 0} icon={FileClock} tone="rose" hint={`${money(f.totalPendingExpenses, cur)} awaiting decision`} />
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        {/* Collection progress + categories */}
        <div className="space-y-6 lg:col-span-1">
          <section className="card p-5">
            <div className="flex items-center gap-2">
              <TrendingUp className="h-4 w-4 text-brand-600" />
              <h2 className="text-sm font-bold text-slate-900">Collection progress</h2>
            </div>
            <div className="mt-4 flex items-end justify-between">
              <span className="tabular text-3xl font-bold text-slate-900">{pct}%</span>
              <span className="text-xs text-slate-500">{money(f.totalCollected, cur)} of {money(f.totalInvoiced, cur)}</span>
            </div>
            <div className="mt-3 h-2.5 overflow-hidden rounded-full bg-slate-100">
              <div className="h-full rounded-full bg-gradient-to-r from-brand-500 to-emerald-500 transition-all duration-700" style={{ width: `${pct}%` }} />
            </div>
          </section>

          <section className="card p-5">
            <h2 className="text-sm font-bold text-slate-900">Expenses by category</h2>
            <p className="text-xs text-slate-500">Approved spend: {money(f.totalApprovedExpenses, cur)}</p>
            {categories.length === 0 ? (
              <p className="py-6 text-center text-sm text-slate-400">No expenses recorded yet.</p>
            ) : (
              <ul className="mt-4 space-y-3">
                {categories.map((c) => (
                  <li key={c.category}>
                    <div className="mb-1 flex justify-between text-xs">
                      <span className="font-semibold capitalize text-slate-700">{c.category.toLowerCase()}</span>
                      <span className="tabular text-slate-500">{money(c.amount, cur)}</span>
                    </div>
                    <div className="h-1.5 rounded-full bg-slate-100">
                      <div className="h-full rounded-full bg-brand-500" style={{ width: `${(Number(c.amount) / maxCat) * 100}%` }} />
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>

        {/* Lists */}
        <div className="space-y-6 lg:col-span-2">
          <section className="card overflow-hidden">
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
              <h2 className="text-sm font-bold text-slate-900">Outstanding invoices</h2>
              <button onClick={() => onNavigate('invoices')} className="inline-flex items-center gap-1 text-xs font-semibold text-brand-600 hover:text-brand-700">
                View all <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
            {(summary?.outstandingInvoices ?? []).length === 0 ? (
              <EmptyState title="Nothing outstanding" description="All invoices are settled." />
            ) : (
              <ul className="divide-y divide-slate-100">
                {summary.outstandingInvoices.map((inv: any) => (
                  <li key={inv.id} className="flex items-center justify-between gap-4 px-5 py-3.5">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-slate-900">{inv.clientName}</p>
                      <p className="font-mono text-xs text-slate-500">{inv.invoiceNumber} · due {shortDate(inv.dueDate)}</p>
                    </div>
                    <div className="flex items-center gap-4">
                      <StatusBadge status={inv.status} />
                      <span className="tabular w-28 text-right text-sm font-bold text-slate-900">
                        {money(Number(inv.totalAmount) - Number(inv.paidAmount), inv.currency)}
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="card overflow-hidden">
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
              <h2 className="text-sm font-bold text-slate-900">Awaiting approval</h2>
              <button onClick={() => onNavigate('approvals')} className="inline-flex items-center gap-1 text-xs font-semibold text-brand-600 hover:text-brand-700">
                Open queue <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
            {(summary?.pendingApprovals ?? []).length === 0 ? (
              <EmptyState title="Queue is clear" description="No requests are waiting for a decision." />
            ) : (
              <ul className="divide-y divide-slate-100">
                {summary.pendingApprovals.map((a: any) => (
                  <li key={a.id} className="flex items-center justify-between gap-4 px-5 py-3.5">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-slate-900">{a.expense?.title ?? 'Expense request'}</p>
                      <p className="text-xs text-slate-500">Requested by {a.requester?.fullName}</p>
                    </div>
                    <span className="tabular text-sm font-bold text-slate-900">
                      {a.expense ? money(a.expense.amount, a.expense.currency) : '—'}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
