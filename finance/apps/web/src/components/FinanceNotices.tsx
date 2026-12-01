import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/api';
import { timeAgo } from '@/lib/format';
import { EmptyState, ErrorBanner, PageHeader, Spinner } from './ui';

type Notice = { id: string; title: string; message: string; createdAt: string; isRead: boolean };
type Feed = { items: Notice[]; unreadCount: number; meta: { total: number } };
const limit = 20;

export function FinanceNotices() {
  const [feed, setFeed] = useState<Feed>();
  const [page, setPage] = useState(1);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [revision, reload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    apiFetch<Feed>('/notifications?limit=' + limit + '&page=' + page, { signal: controller.signal }).then(setFeed)
      .catch((err: Error) => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [page, revision]);

  async function markAllRead() {
    setSaving(true);
    try {
      await apiFetch('/notifications/read-all', { method: 'POST' });
      reload(value => value + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not mark notifications as read.');
    } finally {
      setSaving(false);
    }
  }

  return <>
    <PageHeader title="Finance notifications" actions={
      <button className="btn-secondary" disabled={saving || !feed?.unreadCount} onClick={markAllRead}>Mark all read</button>
    } />
    {error && <ErrorBanner message={error} onClose={() => setError('')} />}
    {!feed && !error && <Spinner label="Loading notifications…" />}
    {feed && <section className="card">
      {feed.items.length === 0 ? <EmptyState title="No Finance notifications" /> :
        <ul className="divide-y divide-slate-100">
          {feed.items.map(item => <li key={item.id} className="p-4">
            <p className="text-sm font-semibold">{item.title}{!item.isRead && <span className="ml-2 text-brand-600">Unread</span>}</p>
            <p className="mt-1 text-sm text-slate-600">{item.message}</p>
            <p className="mt-1 text-xs text-slate-500">{timeAgo(item.createdAt)}</p>
          </li>)}
        </ul>}
      {(page > 1 || feed.meta.total > limit) && <div className="flex gap-2 p-4">
        <button className="btn-secondary" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
        <button className="btn-secondary" disabled={page * limit >= feed.meta.total} onClick={() => setPage(page + 1)}>Next</button>
      </div>}
    </section>}
  </>;
}
