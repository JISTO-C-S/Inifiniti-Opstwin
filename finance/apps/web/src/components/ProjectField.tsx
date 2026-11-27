'use client';

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/api';
import { Field } from './ui';

export interface ProjectOption {
  id: string;
  name: string;
  clientName: string;
  clientEmail: string;
}

export function ProjectField({ value, onChange, required = false }: {
  value: ProjectOption | null;
  onChange: (project: ProjectOption | null) => void;
  required?: boolean;
}) {
  const [options, setOptions] = useState<ProjectOption[]>([]);
  const [query, setQuery] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    const abort = new AbortController();
    setError('');
    const timer = setTimeout(() => {
      apiFetch<{ items: ProjectOption[] }>('/project-options?q=' + encodeURIComponent(query), { signal: abort.signal })
        .then((result) => setOptions(result.items))
        .catch((err: Error) => { if (!abort.signal.aborted) setError(err.message); });
    }, 180);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [query]);

  const choices = value && !options.some((project) => project.id === value.id) ? [value, ...options] : options;
  return (
    <div className="space-y-2">
      <input className="field" aria-label="Search CRM projects" placeholder="Search projects or clients"
        value={query} onChange={(event) => setQuery(event.target.value)} />
      <Field label="CRM project" required={required} hint={error || undefined}>
        <select aria-label="CRM project" required={required} value={value?.id ?? ''} className="field" onChange={(event) =>
          onChange(choices.find((project) => project.id === event.target.value) ?? null)}>
          <option value="">{required ? 'Select a project' : 'No linked project'}</option>
          {choices.map((project) => <option key={project.id} value={project.id}>{project.name} · {project.clientName}</option>)}
        </select>
      </Field>
    </div>
  );
}
