'use client';

import React, { useEffect, useState } from 'react';
import { apiFetch, AuthUser, setWorkspace } from '@/lib/api';
import { InvoicesTab } from '@/components/InvoicesTab';
import { QuotesTab } from '@/components/QuotesTab';
import { VendorBillsTab } from '@/components/VendorBillsTab';
import { ExpensesTab } from '@/components/ExpensesTab';
import { LedgerTab } from '@/components/LedgerTab';
import { ApprovalsTab } from '@/components/ApprovalsTab';
import { FinanceNotices } from '@/components/FinanceNotices';
import { ErrorBanner, Spinner, ToastProvider } from '@/components/ui';

const managers = ['COMPANY_OWNER', 'COMPANY_ADMIN', 'FINANCE_USER'];
const sections: Record<string, { view: React.ComponentType<{ user: AuthUser }>; roles?: string[] }> = {
  quotes: { view: QuotesTab, roles: [...managers, 'PROJECT_MANAGER'] },
  invoices: { view: InvoicesTab, roles: [...managers, 'PROJECT_MANAGER'] },
  'vendor-bills': { view: VendorBillsTab, roles: [...managers, 'DEPARTMENT_MANAGER'] },
  ledger: { view: LedgerTab, roles: managers },
  expenses: { view: ExpensesTab },
  approvals: { view: ApprovalsTab },
  notifications: { view: FinanceNotices },
};

export default function FinanceContent() {
  const [workspace, setProfile] = useState<{ user: AuthUser; section: string } | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const query = new URLSearchParams(window.location.search);
    const section = query.get('tab') ?? '';
    if (window.parent === window) {
      window.location.replace(Object.hasOwn(sections, section) ? '/#finance-' + section : '/#overview');
      return;
    }
    const controller = new AbortController();
    apiFetch<AuthUser>('/session', {
      headers: { 'X-Workspace-ID': query.get('workspace') ?? '' }, signal: controller.signal,
    }).then((user) => {
      if (user.tenantId !== query.get('workspace')) {
        throw new Error('Workspace changed. Reopen this section from the sidebar.');
      }
      setWorkspace(user.tenantId);
      setProfile({ user, section });
    }).catch((err: Error) => {
      if (!controller.signal.aborted) setError(err.message);
    });
    return () => controller.abort();
  }, []);

  if (error) return <ErrorBanner message={error} />;
  if (!workspace) return <Spinner label="Opening Finance…" />;
  const { section, user } = workspace;
  const selected = Object.hasOwn(sections, section) ? sections[section] : undefined;
  if (!selected || (selected.roles && !selected.roles.includes(user.role))) {
    return <ErrorBanner message="This Finance section is unavailable for your workspace role." />;
  }

  const Section = selected.view;
  return (
    <ToastProvider>
      <main className="finance-content"><Section user={user} /></main>
    </ToastProvider>
  );
}
