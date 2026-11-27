'use client';

import React, { useEffect, useState } from 'react';
import { apiFetch, AuthUser, setWorkspace } from '@/lib/api';
import { OverviewTab } from '@/components/OverviewTab';
import { InvoicesTab } from '@/components/InvoicesTab';
import { QuotesTab } from '@/components/QuotesTab';
import { VendorBillsTab } from '@/components/VendorBillsTab';
import { ExpensesTab } from '@/components/ExpensesTab';
import { ApprovalsTab } from '@/components/ApprovalsTab';
import { ErrorBanner, Spinner, ToastProvider } from '@/components/ui';
import { ROLE_LABELS, initials, timeAgo } from '@/lib/format';
import {
  Bell, BellOff, ClipboardCheck, FileCheck2, FileSpreadsheet, LayoutDashboard, ArrowLeft, Menu, ReceiptText, Wallet,
} from 'lucide-react';

type Tab = 'overview' | 'invoices' | 'quotes' | 'vendor-bills' | 'expenses' | 'approvals';

export default function HomePage() {
  return (
    <ToastProvider>
      <App />
    </ToastProvider>
  );
}

function App() {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>('overview');
  const [menuOpen, setMenuOpen] = useState(false);
  const [notifications, setNotifications] = useState<any[]>([]);
  const [unread, setUnread] = useState(0);
  const [showNotifs, setShowNotifs] = useState(false);

  useEffect(() => {
    apiFetch<AuthUser>('/session').then((profile) => {
      setWorkspace(profile.tenantId);
      const requested = new URLSearchParams(window.location.search).get('tab');
      if (requested === 'quotes' && ['COMPANY_OWNER', 'COMPANY_ADMIN', 'FINANCE_USER', 'PROJECT_MANAGER'].includes(profile.role)) {
        setTab('quotes');
      }
      setUser(profile);
    }).catch((err) => setError(err.message));
  }, []);

  async function loadNotifications() {
    try {
      const res = await apiFetch<{ items: any[]; unreadCount: number }>('/notifications?limit=20');
      setNotifications(res.items);
      setUnread(res.unreadCount);
    } catch (err: any) {
      setError(err.message);
    }
  }

  useEffect(() => {
    if (!user) return;
    loadNotifications();
    const timer = setInterval(loadNotifications, 30000);
    return () => clearInterval(timer);
  }, [user, tab]);

  async function markAllRead() {
    try {
      await apiFetch('/notifications/read-all', { method: 'POST' });
      await loadNotifications();
    } catch (err: any) {
      setError(err.message);
    }
  }

  if (!user) return error ? (
    <main className="mx-auto max-w-lg p-6">
      <ErrorBanner message={error} />
      <a href="/" className="btn-secondary">Back to CRM</a>
    </main>
  ) : <Spinner label="Opening Finance…" />;

  const canSeeInvoices = ['COMPANY_OWNER', 'COMPANY_ADMIN', 'FINANCE_USER', 'PROJECT_MANAGER'].includes(user.role);
  const canSeeBills = ['COMPANY_OWNER', 'COMPANY_ADMIN', 'FINANCE_USER', 'DEPARTMENT_MANAGER'].includes(user.role);
  const nav: { id: Tab; label: string; icon: React.ElementType }[] = [
    { id: 'overview', label: 'Overview', icon: LayoutDashboard },
    ...(canSeeInvoices ? [
      { id: 'quotes' as Tab, label: 'Quotes', icon: FileCheck2 },
      { id: 'invoices' as Tab, label: 'Invoices', icon: ReceiptText },
    ] : []),
    ...(canSeeBills ? [{ id: 'vendor-bills' as Tab, label: 'Vendor Bills', icon: FileSpreadsheet }] : []),
    { id: 'expenses', label: 'Expenses', icon: Wallet },
    { id: 'approvals', label: 'Approvals', icon: ClipboardCheck },
  ];
  const current = nav.find((n) => n.id === tab) ?? nav[0];

  const sidebar = (
    <div className="flex h-full flex-col bg-ink-900 text-slate-300">
      <div className="flex items-center gap-3 px-5 py-5">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-600 text-white shadow-lg shadow-brand-600/30">
          <img src="/static/assets/infiniti-logo.jpg" alt="" className="h-9 w-9 rounded-lg object-cover" />
        </div>
        <div className="min-w-0">
          <p className="text-sm font-bold tracking-wide text-white">OPSTWIN</p>
          <p className="truncate text-[11px] text-slate-400">Finance &amp; Approvals</p>
        </div>
      </div>

      <nav className="mt-2 flex-1 space-y-1 px-3">
        <p className="px-3 pb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">Workspace</p>
        {nav.map(({ id, label, icon: Icon }) => {
          const active = id === tab;
          return (
            <button
              key={id}
              onClick={() => { setTab(id); setMenuOpen(false); }}
              aria-current={active ? 'page' : undefined}
              className={`group flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
                active ? 'bg-white/10 text-white' : 'hover:bg-white/5 hover:text-white'}`}
            >
              <Icon className={`h-[18px] w-[18px] ${active ? 'text-brand-200' : 'text-slate-400 group-hover:text-slate-200'}`} />
              {label}
              {active && <span className="ml-auto h-1.5 w-1.5 rounded-full bg-brand-500" />}
            </button>
          );
        })}
      </nav>

      <div className="border-t border-white/10 p-4">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-brand-600 text-xs font-bold text-white">
            {initials(user.fullName)}
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold text-white">{user.fullName}</p>
            <p className="truncate text-xs text-slate-400">{ROLE_LABELS[user.role] ?? user.role}</p>
          </div>
          <a href="/" title="Back to CRM" aria-label="Back to CRM"
            className="rounded-lg p-2 text-slate-400 transition hover:bg-white/10 hover:text-white">
            <ArrowLeft className="h-4 w-4" />
          </a>
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen lg:pl-64">
      {/* Desktop sidebar */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 lg:block">{sidebar}</aside>

      {/* Mobile drawer */}
      {menuOpen && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-slate-900/50 animate-fade-in" onClick={() => setMenuOpen(false)} />
          <div className="absolute inset-y-0 left-0 w-72 animate-fade-in shadow-pop">{sidebar}</div>
        </div>
      )}

      {/* Top bar */}
      <header className="sticky top-0 z-20 flex h-16 items-center justify-between border-b border-slate-200 bg-white/85 px-4 backdrop-blur sm:px-8">
        <div className="flex items-center gap-3">
          <button onClick={() => setMenuOpen(true)} aria-label="Open menu" className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 lg:hidden">
            <Menu className="h-5 w-5" />
          </button>
          <div>
            <p className="text-xs font-medium text-slate-500">{user.tenantName}</p>
            <p className="text-sm font-bold text-slate-900">{current.label}</p>
          </div>
        </div>

        <div className="relative">
          <button onClick={() => setShowNotifs((s) => !s)} aria-label="Notifications"
            className={`relative rounded-lg p-2.5 transition ${showNotifs ? 'bg-brand-50 text-brand-600' : 'text-slate-600 hover:bg-slate-100'}`}>
            <Bell className="h-5 w-5" />
            {unread > 0 && (
              <span className="absolute right-1 top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-500 px-1 text-[10px] font-bold text-white ring-2 ring-white">
                {unread > 9 ? '9+' : unread}
              </span>
            )}
          </button>

          {showNotifs && (
            <>
              <div className="fixed inset-0 z-30" onClick={() => setShowNotifs(false)} />
              <div className="absolute right-0 z-40 mt-2 w-[22rem] max-w-[calc(100vw-2rem)] overflow-hidden rounded-xl border border-slate-200 bg-white shadow-pop animate-scale-in">
                <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
                  <p className="text-sm font-bold text-slate-900">Notifications</p>
                  {unread > 0 && (
                    <button onClick={markAllRead} className="text-xs font-semibold text-brand-600 hover:text-brand-700">Mark all read</button>
                  )}
                </div>
                <div className="max-h-96 overflow-y-auto">
                  {notifications.length === 0 ? (
                    <div className="flex flex-col items-center px-6 py-10 text-center text-slate-400">
                      <BellOff className="mb-2 h-6 w-6" />
                      <p className="text-sm">You’re all caught up</p>
                    </div>
                  ) : (
                    <ul className="divide-y divide-slate-100">
                      {notifications.map((n) => (
                        <li key={n.id} className={`flex gap-3 px-4 py-3 ${n.isRead ? '' : 'bg-brand-50/50'}`}>
                          <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${n.isRead ? 'bg-transparent' : 'bg-brand-500'}`} />
                          <div className="min-w-0">
                            <p className="text-sm font-semibold text-slate-900">{n.title}</p>
                            <p className="mt-0.5 text-xs leading-relaxed text-slate-600">{n.message}</p>
                            <p className="mt-1 text-[11px] text-slate-400">{timeAgo(n.createdAt)}</p>
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            </>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-8">
        {error && <ErrorBanner message={error} onClose={() => setError(null)} />}
        {tab === 'overview' && <OverviewTab user={user} onNavigate={(t) => setTab(t)} />}
        {tab === 'quotes' && canSeeInvoices && <QuotesTab user={user} />}
        {tab === 'invoices' && canSeeInvoices && <InvoicesTab user={user} />}
        {tab === 'vendor-bills' && canSeeBills && <VendorBillsTab user={user} />}
        {tab === 'expenses' && <ExpensesTab user={user} />}
        {tab === 'approvals' && <ApprovalsTab user={user} />}
      </main>
    </div>
  );
}
