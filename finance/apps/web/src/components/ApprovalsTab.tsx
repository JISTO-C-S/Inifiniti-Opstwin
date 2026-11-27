'use client';

import React, { useEffect, useState } from 'react';
import { apiFetch, AuthUser } from '@/lib/api';
import { CheckCircle2, ClipboardCheck, Settings2, ShieldAlert, ThumbsDown, ThumbsUp, Trash2, XCircle } from 'lucide-react';
import { money, shortDate, timeAgo, titleCase } from '@/lib/format';
import { EmptyState, ErrorBanner, Modal, PageHeader, Spinner, StatusBadge, useToast } from './ui';

const FILTERS = ['PENDING', 'APPROVED', 'REJECTED', 'CANCELLED', 'ALL'];
const RULE_ROLES = ['DEPARTMENT_MANAGER', 'FINANCE_USER', 'COMPANY_ADMIN', 'COMPANY_OWNER'];

export function ApprovalsTab({ user }: { user: AuthUser }) {
  const toast = useToast();
  const canDecide = ['COMPANY_OWNER', 'COMPANY_ADMIN', 'DEPARTMENT_MANAGER', 'FINANCE_USER'].includes(user.role);
  const canManageRules = ['COMPANY_OWNER', 'COMPANY_ADMIN'].includes(user.role);
  const [items, setItems] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState('PENDING');
  const [modal, setModal] = useState<{ req: any; decision: 'APPROVED' | 'REJECTED' } | null>(null);
  const [reason, setReason] = useState('');
  const [saving, setSaving] = useState(false);

  const [showRules, setShowRules] = useState(false);
  const [rules, setRules] = useState<any[]>([]);
  const [ruleName, setRuleName] = useState('');
  const [ruleEntity, setRuleEntity] = useState<'EXPENSE' | 'VENDOR_BILL'>('EXPENSE');
  const [ruleMin, setRuleMin] = useState('0');
  const [ruleRoles, setRuleRoles] = useState<string[]>(['DEPARTMENT_MANAGER', 'FINANCE_USER']);

  async function load() {
    setError(null);
    try {
      const res = await apiFetch<{ items: any[] }>('/approvals?limit=100');
      setItems(res.items);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => { load(); }, [user.tenantId]);

  async function decide() {
    if (!modal || !reason.trim()) return;
    setSaving(true);
    try {
      await apiFetch(`/approvals/${modal.req.id}/decision`, {
        method: 'POST',
        body: JSON.stringify({ decision: modal.decision, reason: reason.trim() }),
      });
      toast(`Request ${modal.decision === 'APPROVED' ? 'approved' : 'rejected'}`);
      setModal(null);
      setReason('');
      await load();
    } catch (err: any) {
      toast(err.message, 'error');
    } finally {
      setSaving(false);
    }
  }

  async function cancelReq(req: any) {
    try {
      await apiFetch(`/approvals/${req.id}/cancel`, {
        method: 'POST', body: JSON.stringify({ reason: 'Cancelled by user' }),
      });
      toast('Approval request cancelled');
      await load();
    } catch (err: any) {
      toast(err.message, 'error');
    }
  }

  async function loadRules() {
    try {
      const res = await apiFetch<{ items: any[] }>('/approvals/rules');
      setRules(res.items);
    } catch {}
  }

  async function createRule(e: React.FormEvent) {
    e.preventDefault();
    if (ruleRoles.length === 0) return;
    try {
      await apiFetch('/approvals/rules', {
        method: 'POST',
        body: JSON.stringify({
          name: ruleName.trim(),
          entityType: ruleEntity,
          minAmount: String(ruleMin || 0),
          requiredRoles: ruleRoles,
        }),
      });
      setRuleName('');
      toast('Approval rule created');
      await loadRules();
    } catch (err: any) {
      toast(err.message, 'error');
    }
  }

  async function deleteRule(id: string) {
    try {
      await apiFetch(`/approvals/rules/${id}`, { method: 'DELETE' });
      await loadRules();
    } catch (err: any) {
      toast(err.message, 'error');
    }
  }

  const pending = items.filter((i) => i.status === 'PENDING').length;
  const shown = items.filter((i) => filter === 'ALL' || i.status === filter);
  const approving = modal?.decision === 'APPROVED';

  if (loading) return <Spinner label="Loading approvals…" />;

  return (
    <div className="animate-fade-up">
      <PageHeader title="Approvals"
        description="Review expense & vendor bill requests. Requesters cannot approve their own claims, and every decision is recorded."
        actions={canManageRules ? (
          <button onClick={() => { loadRules(); setShowRules(true); }} className="btn-secondary">
            <Settings2 className="h-4 w-4" /> Approval Rules
          </button>
        ) : undefined} />
      {error && <ErrorBanner message={error} onClose={() => setError(null)} />}

      <div className="mb-4 flex gap-1 overflow-x-auto rounded-lg bg-slate-100 p-1 sm:w-fit">
        {FILTERS.map((s) => (
          <button key={s} onClick={() => setFilter(s)}
            className={`flex items-center gap-2 whitespace-nowrap rounded-md px-3.5 py-1.5 text-xs font-semibold transition ${
              filter === s ? 'bg-white text-brand-700 shadow-sm' : 'text-slate-600 hover:text-slate-900'}`}>
            {titleCase(s)}
            {s === 'PENDING' && pending > 0 && (
              <span className="rounded-full bg-amber-500 px-1.5 py-px text-[10px] font-bold text-white">{pending}</span>
            )}
          </button>
        ))}
      </div>

      {shown.length === 0 ? (
        <div className="card"><EmptyState icon={ClipboardCheck} title={filter === 'PENDING' ? 'You’re all caught up' : 'No requests here'}
          description={filter === 'PENDING' ? 'There are no requests waiting for a decision.' : 'Nothing matches this filter.'} /></div>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {shown.map((req) => {
            const exp = req.expense;
            const bill = req.vendorBill;
            const isPending = req.status === 'PENDING';
            const own = req.requesterId === user.id;
            const itemTitle = exp?.title ?? (bill ? `Bill ${bill.billNumber} — ${bill.vendorName}` : 'Approval request');
            const itemAmount = exp ? money(exp.amount, exp.currency) : bill ? money(bill.totalAmount, bill.currency) : '—';
            const itemMetaTop = exp ? titleCase(exp.category) : bill ? 'Vendor Bill' : '';
            const itemDate = exp ? shortDate(exp.expenseDate) : bill ? shortDate(bill.dueDate) : '';
            return (
              <article key={req.id} className="card flex flex-col p-5">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <h3 className="truncate text-sm font-bold text-slate-900">{itemTitle}</h3>
                    <p className="mt-0.5 text-xs text-slate-500">
                      {req.requester?.fullName} · {timeAgo(req.createdAt)}
                      {(req.totalSteps ?? 1) > 1 && ` · Step ${req.currentStep ?? 1}/${req.totalSteps}`}
                    </p>
                  </div>
                  <StatusBadge status={req.status} />
                </div>

                <div className="mt-4 flex items-end justify-between rounded-lg bg-slate-50 px-4 py-3">
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Amount</p>
                    <p className="tabular text-xl font-bold text-slate-900">{itemAmount}</p>
                  </div>
                  {(exp || bill) && (
                    <div className="text-right text-xs text-slate-500">
                      <p className="font-semibold text-slate-700">{itemMetaTop}</p>
                      <p>{itemDate}</p>
                    </div>
                  )}
                </div>

                {!isPending && req.reason && (
                  <p className="mt-3 border-l-2 border-slate-200 pl-3 text-xs italic text-slate-600">“{req.reason}”</p>
                )}

                {isPending && (canDecide || own) && (
                  <div className="mt-4 flex flex-wrap items-center justify-end gap-2 border-t border-slate-100 pt-4">
                    {(own || canManageRules) && (
                      <button onClick={() => cancelReq(req)} className="btn-ghost btn-sm text-slate-500 hover:text-rose-600">
                        Cancel
                      </button>
                    )}
                    {canDecide && (own ? (
                      <span className="inline-flex items-center gap-1.5 rounded-lg bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-700 ring-1 ring-inset ring-amber-600/20">
                        <ShieldAlert className="h-3.5 w-3.5" /> You can’t approve your own request
                      </span>
                    ) : (
                      <>
                        <button onClick={() => { setModal({ req, decision: 'REJECTED' }); setReason(''); }} className="btn-secondary btn-sm text-rose-700 hover:bg-rose-50">
                          <ThumbsDown className="h-3.5 w-3.5" /> Reject
                        </button>
                        <button onClick={() => { setModal({ req, decision: 'APPROVED' }); setReason(''); }} className="btn-success btn-sm">
                          <ThumbsUp className="h-3.5 w-3.5" /> Approve
                        </button>
                      </>
                    ))}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}

      <Modal open={!!modal} onClose={() => setModal(null)}
        title={approving ? 'Approve request' : 'Reject request'}
        subtitle={modal ? `${modal.req.expense?.title ?? 'Expense'} · ${modal.req.expense ? money(modal.req.expense.amount, modal.req.expense.currency) : ''}` : ''}
        footer={<>
          <button onClick={() => setModal(null)} className="btn-secondary">Cancel</button>
          <button onClick={decide} disabled={!reason.trim() || saving} className={approving ? 'btn-success' : 'btn-danger'}>
            {approving ? <CheckCircle2 className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}
            {saving ? 'Saving…' : approving ? 'Confirm approval' : 'Confirm rejection'}
          </button>
        </>}>
        <label className="label" htmlFor="reason">Reason <span className="text-rose-500">*</span></label>
        <textarea id="reason" rows={4} autoFocus value={reason} onChange={(e) => setReason(e.target.value)}
          placeholder={approving ? 'Add an approval note…' : 'Explain why this request is being rejected…'} className="field resize-none" />
        <p className="mt-1.5 text-xs text-slate-500">A reason is required and is shared with the requester.</p>
      </Modal>

      <Modal open={showRules} onClose={() => setShowRules(false)} title="Configurable Approval Rules"
        subtitle="Define multi-step approval chains by entity type and minimum amount."
        footer={<button onClick={() => setShowRules(false)} className="btn-secondary">Close</button>}>
        <form onSubmit={createRule} className="mb-4 space-y-3 rounded-lg bg-slate-50 p-3">
          <div className="grid gap-2 sm:grid-cols-3">
            <input required placeholder="Rule name" value={ruleName} onChange={(e) => setRuleName(e.target.value)} className="field" />
            <select value={ruleEntity} onChange={(e) => setRuleEntity(e.target.value as any)} className="field">
              <option value="EXPENSE">Expense</option>
              <option value="VENDOR_BILL">Vendor Bill</option>
            </select>
            <input type="number" min="0" placeholder={`Min amount (${user.defaultCurrency}, e.g. 5000)`} value={ruleMin} onChange={(e) => setRuleMin(e.target.value)} className="field" />
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-semibold text-slate-600">Chain roles:</span>
            {RULE_ROLES.map((r) => {
              const active = ruleRoles.includes(r);
              return (
                <button type="button" key={r}
                  onClick={() => setRuleRoles((prev) => active ? prev.filter((x) => x !== r) : [...prev, r])}
                  className={`rounded-md px-2 py-1 font-semibold ${active ? 'bg-brand-600 text-white' : 'bg-white text-slate-600 ring-1 ring-slate-200'}`}>
                  {titleCase(r)}
                </button>
              );
            })}
            <button type="submit" className="btn-primary btn-sm ml-auto">Add Rule</button>
          </div>
        </form>
        {rules.length === 0 ? (
          <p className="text-xs text-slate-500">No custom rules configured (single-step approval is active by default).</p>
        ) : (
          <ul className="divide-y divide-slate-100">
            {rules.map((r) => (
              <li key={r.id} className="flex items-center justify-between py-2 text-xs">
                <div>
                  <p className="font-semibold text-slate-900">{r.name} ({titleCase(r.entityType)} ≥ {r.minAmount})</p>
                  <p className="text-slate-500">Steps: {(r.requiredRoles ?? []).map(titleCase).join(' → ')}</p>
                </div>
                <button onClick={() => deleteRule(r.id)} className="text-slate-400 hover:text-rose-600"><Trash2 className="h-4 w-4" /></button>
              </li>
            ))}
          </ul>
        )}
      </Modal>
    </div>
  );
}
