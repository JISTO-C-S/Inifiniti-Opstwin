'use client';

import { FormEvent, useEffect, useRef, useState } from 'react';
import { apiFetch, AuthUser } from '@/lib/api';
import { ErrorBanner, Modal, PageHeader, Spinner, useToast } from './ui';

type Account = { id: string; code: string; name: string; type: string; debit: string; credit: string; balance: string };
type PostingLine = { accountId: string; debit: string; credit: string };
type Journal = { id: string; reference: string; memo: string; postedOn: string; lines: PostingLine[] };
type Report = { currency: string; currencies: string[]; accounts: Account[]; journals: Journal[] };

const root = '/finance/ledger';
const accountTypes = ['ASSET', 'LIABILITY', 'EQUITY', 'REVENUE', 'EXPENSE'];
const read = (form: FormData, name: string) => String(form.get(name) ?? '');

export function LedgerTab({ user }: { user: AuthUser }) {
  const toast = useToast();
  const [report, setReport] = useState<Report | null>(null);
  const [currency, setCurrency] = useState(user.defaultCurrency);
  const [through, setThrough] = useState('');
  const [error, setError] = useState('');
  const [formError, setFormError] = useState('');
  const [dialog, setDialog] = useState<'accounts' | 'journals' | null>(null);
  const nextLine = useRef(2);
  const [rows, setRows] = useState([0, 1]);
  const [saving, setSaving] = useState(false);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ currency });
    if (through) params.set('through', through);
    setError('');
    apiFetch<Report>(root + '?' + params, { signal: controller.signal })
      .then(next => { if (!controller.signal.aborted) setReport(next); })
      .catch(err => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [currency, through, revision]);

  function open(kind: 'accounts' | 'journals') {
    setFormError('');
    setRows([0, 1]);
    nextLine.current = 2;
    setDialog(kind);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (dialog === null || saving) return;
    const form = new FormData(event.currentTarget);
    const values = dialog === 'accounts' ? {
      code: read(form, 'code'), name: read(form, 'name'), type: read(form, 'type'),
    } : {
      reference: read(form, 'reference'), memo: read(form, 'memo'), postedOn: read(form, 'postedOn'),
      lines: rows.map(id => ({ accountId: read(form, 'account-' + id), debit: read(form, 'debit-' + id) || '0',
        credit: read(form, 'credit-' + id) || '0' })),
    };
    setSaving(true);
    setFormError('');
    try {
      await apiFetch(root + '/' + dialog, { method: 'POST', body: JSON.stringify(values) });
      if (dialog === 'journals') {
        setCurrency(user.defaultCurrency);
        setThrough('');
      }
      setRevision(value => value + 1);
      setDialog(null);
      toast(dialog === 'accounts' ? 'Ledger account created' : 'Journal posted');
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Unable to save this ledger record.');
    } finally {
      setSaving(false);
    }
  }

  const accounts = report?.accounts ?? [];
  const names = new Map(accounts.map(account => [account.id, account.code + ' · ' + account.name]));
  return <>
    <PageHeader title="General ledger" description="Set up accounts, post balanced journals, and review account balances."
      actions={<>
        <button className="btn-secondary" onClick={() => open('accounts')}>New account</button>
        <button className="btn-primary" disabled={accounts.length < 2} onClick={() => open('journals')}>New journal</button>
      </>} />
    {error && <ErrorBanner message={error} />}
    {!report && !error && <Spinner label="Loading ledger…" />}
    {report && <>
      <section className="card mb-5 overflow-hidden">
        <div className="flex flex-wrap items-end gap-4 border-b border-slate-100 p-4">
          <h2 className="mr-auto self-center font-semibold">Trial balance · {report.currency}</h2>
          <label className="text-sm">Currency<select className="field" value={currency} onChange={event => setCurrency(event.target.value)}>
            {report.currencies.map(value => <option key={value}>{value}</option>)}
          </select></label>
          <label className="text-sm">Through date<input className="field" type="date" value={through} onChange={event => setThrough(event.target.value)} /></label>
        </div>
        {accounts.length ? <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50"><tr>{['Code', 'Account', 'Type', 'Debit', 'Credit', 'Net balance'].map(label =>
              <th key={label} className="p-3">{label}</th>)}</tr></thead>
            <tbody>{accounts.map(row => <tr key={row.id} className="border-t border-slate-100">
              <td className="p-3">{row.code}</td><td className="p-3">{row.name}</td><td className="p-3">{row.type}</td>
              <td className="p-3 tabular">{row.debit}</td><td className="p-3 tabular">{row.credit}</td>
              <td className="p-3 tabular">{row.balance}</td>
            </tr>)}</tbody>
          </table>
        </div> : <p className="p-4 text-sm text-slate-600">Add at least two accounts to post a journal.</p>}
      </section>
      <section className="card p-4"><h2 className="mb-3 font-semibold">Latest posted journals</h2>
        {report.journals.length ? report.journals.map(journal => <details key={journal.id}
          className="border-t border-slate-100 py-3 text-sm">
          <summary className="cursor-pointer font-medium">{journal.reference} · {journal.postedOn.slice(0, 10)} · {journal.memo}</summary>
          <ul className="mt-2 space-y-1 pl-4">{journal.lines.map((line, index) => <li key={index}>
            {names.get(line.accountId)} · Debit {line.debit} · Credit {line.credit}
          </li>)}</ul>
        </details>) : <p className="text-sm text-slate-600">No posted journals match this report.</p>}
      </section>
    </>}
    <Modal open={dialog !== null} onClose={() => { if (!saving) setDialog(null); }}
      title={dialog === 'accounts' ? 'New ledger account' : 'Post journal'}
      subtitle={dialog === 'journals' ? 'Check that debits equal credits before posting in ' + user.defaultCurrency + '.' : undefined} size="lg">
      <form onSubmit={submit} className="space-y-3">
        {formError && <ErrorBanner message={formError} />}
        {dialog === 'accounts' ? <>
          <label className="block">Account code<input className="field" name="code" required maxLength={30} /></label>
          <label className="block">Account name<input className="field" name="name" required maxLength={120} /></label>
          <label className="block">Account type<select aria-label="Account type" className="field" name="type">{accountTypes.map(type =>
            <option key={type} value={type}>{type[0] + type.slice(1).toLowerCase()}</option>)}</select></label>
        </> : <>
          <label className="block">Reference<input className="field" name="reference" required maxLength={80} /></label>
          <label className="block">Memo<input className="field" name="memo" required maxLength={200} /></label>
          <label className="block">Posting date<input className="field" name="postedOn" type="date" required /></label>
          {rows.map((id, index) => <fieldset key={id} className="grid gap-2 rounded border border-slate-200 p-3 sm:grid-cols-3">
            <legend className="px-1 text-sm font-medium">Line {index + 1}</legend>
            <label>Account<select aria-label="Account" className="field" name={'account-' + id} required>
              <option value="">Choose an account</option>{accounts.map(account =>
                <option key={account.id} value={account.id}>{account.code} · {account.name}</option>)}
            </select></label>
            {['Debit', 'Credit'].map(side => <label key={side}>{side}<input type="number" min="0" step="0.01"
              name={side.toLowerCase() + '-' + id} placeholder="0.00" className="field" /></label>)}
            {rows.length > 2 && <button className="btn-secondary" type="button"
              onClick={() => setRows(values => values.filter(value => value !== id))}>Remove line</button>}
          </fieldset>)}
          <button className="btn-secondary" type="button" disabled={rows.length >= 60} onClick={() => {
            const id = nextLine.current++;
            setRows(values => [...values, id]);
          }}>Add line</button>
        </>}
        <div className="flex justify-end">
          <button className="btn-primary" type="submit" disabled={saving}>
            {saving ? 'Saving…' : dialog === 'accounts' ? 'Save account' : 'Post journal'}
          </button>
        </div>
      </form>
    </Modal>
  </>;
}
