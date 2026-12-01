'use client';

import { FormEvent, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/api';
import { money } from '@/lib/format';
import { ErrorBanner, Modal } from './ui';

type Order = { id: string; order_number: string; total_minor: number; currency: string; customer_name: string };
type Result = { id: string; invoiceNumber: string };
const path = '/sales-orders';

export function OrderInvoiceDialog({ onClose, onCreated }: {
  onClose: () => void; onCreated: (invoice: Result) => void;
}) {
  const [query, setQuery] = useState('');
  const [data, setData] = useState<{ items: Order[]; total: number } | null>(null);
  const [orderId, setOrderId] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => {
      apiFetch<{ items: Order[]; total: number }>(path + '?' + new URLSearchParams({ q: query }), { signal: controller.signal })
        .then(result => { if (!controller.signal.aborted) setData(result); })
        .catch(err => { if (!controller.signal.aborted) setError(err.message); });
    }, 180);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [query]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving || !orderId) return;
    const due = new FormData(event.currentTarget).get('due_on');
    setSaving(true);
    setError('');
    try {
      const draft = await apiFetch<Result>(path + '/' + encodeURIComponent(orderId) + '/invoice', {
        method: 'POST', body: JSON.stringify({ due_on: due }),
      });
      onCreated(draft);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not prepare a draft invoice.');
    } finally {
      setSaving(false);
    }
  }

  return <Modal open onClose={() => { if (!saving) onClose(); }} title="Invoice a sales order"
    subtitle="Create or retrieve a draft with the order’s customer, project, currency and amount. Review taxes and terms before sending.">
    <form className="space-y-3" onSubmit={submit}>
      {error && <ErrorBanner message={error} onClose={() => setError('')} />}
      <label className="block">Find by order number or customer<input className="field" maxLength={160} value={query}
        onChange={event => { setQuery(event.target.value); setData(null); setOrderId(''); setError(''); }} /></label>
      <label className="block">Sales order<select aria-label="Sales order" className="field" value={orderId} required
        onChange={event => setOrderId(event.target.value)} disabled={!data || saving}>
        <option value="">{data ? (data.items.length ? 'Choose a confirmed order' : 'No matching orders') : 'Loading orders…'}</option>
        {data?.items.map(order => <option key={order.id} value={order.id}>
          {order.order_number} · {order.customer_name} · {money(order.total_minor / 100, order.currency)}
        </option>)}
      </select></label>
      {data && data.total > data.items.length && <p className="text-sm text-slate-600">Narrow your search to see more orders.</p>}
      <label className="block">Invoice due date<input className="field" type="date" name="due_on" required /></label>
      <div className="flex justify-end">
        <button type="submit" className="btn-primary" disabled={saving || !orderId}>{saving ? 'Preparing…' : 'Prepare draft'}</button>
      </div>
    </form>
  </Modal>;
}
