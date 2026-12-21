import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Breadcrumb, Button, Card, WideModal } from '@/shared/ui';
import { PageHeader } from '@/shared/ui/PageHeader';
import { useAuthStore } from '@/stores/useAuthStore';
import { useManagedCapabilities } from '@/features/n9-access-control/useManagedCapabilities';
import { ProjectCard } from './ProjectsPage';
import { projectsApi, type Project } from './api';
import { invalidateProjectLists } from './invalidateProjectLists';

export function ManagedProjectsPage() {
  const { t } = useTranslation();
  const userId = useAuthStore(s => s.userId);
  const client = useQueryClient();
  const [selected, setSelected] = useState('');
  const [name, setName] = useState('');
  const [editing, setEditing] = useState(false);
  const queryKey = ['projects', 'managed-pilot', userId];
  const projects = useQuery({ queryKey, queryFn: projectsApi.list, retry: false, gcTime: 0 });
  const rows = projects.isError ? [] : projects.data ?? [];
  const allows = useManagedCapabilities(rows.map(p => ({ kind: 'project', id: p.id })));
  const detail = useQuery({
    queryKey: [...queryKey, selected],
    queryFn: () => projectsApi.get(selected),
    enabled: rows.some(p => p.id === selected),
    retry: false,
    gcTime: 0,
  });
  const update = useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) => projectsApi.update(id, { name }),
    onSuccess: async () => {
      setEditing(false);
      invalidateProjectLists(client);
    },
  });
  const open = (project: Project, edit: boolean) => {
    update.reset();
    setSelected(project.id);
    setName(project.name);
    setEditing(edit);
  };
  const close = () => {
    if (update.isPending) return;
    setSelected('');
    setEditing(false);
    update.reset();
  };
  const mayEdit = editing && allows('project', selected, 'projects.update');
  return <div className="space-y-4">
    <Breadcrumb items={[{ label: t('projects.title', { defaultValue: 'Projects' }) }]} />
    <PageHeader srTitle={t('projects.title', { defaultValue: 'Projects' })} />
    {projects.isPending && <p role="status">{t('common.loading', { defaultValue: 'Loading...' })}</p>}
    {projects.error && <p role="alert">{projects.error.message}</p>}
    {!projects.isError && !projects.isPending && rows.length === 0 && <p>{t('projects.no_projects', { defaultValue: 'No projects' })}</p>}
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      {rows.map(project => <ProjectCard key={project.id} project={project} managedActions={<div className="flex gap-2">
        <Button size="sm" variant="secondary" onClick={() => open(project, false)}>{t('common.open', { defaultValue: 'Open' })}</Button>
        <Button size="sm" disabled={!allows('project', project.id, 'projects.update')} onClick={() => open(project, true)}>{t('common.edit', { defaultValue: 'Edit' })}</Button>
      </div>} />)}
    </div>
    {selected && <WideModal open title={t('projects.title', { defaultValue: 'Projects' })} onClose={close}>
      {detail.isPending && <p role="status">{t('common.loading', { defaultValue: 'Loading...' })}</p>}
      {detail.error && <p role="alert">{detail.error.message}</p>}
      {!detail.isError && detail.data && rows.some(p => p.id === selected) && <Card padding="sm" className="space-y-3">
        <form className="space-y-3" onSubmit={event => {
          event.preventDefault();
          if (mayEdit && name.trim() && !update.isPending) update.mutate({ id: selected, name: name.trim() });
        }}>
          <label className="oe-label">{t('common.name', { defaultValue: 'Name' })}
            <input className="oe-input w-full" value={editing ? name : detail.data.name} readOnly={!mayEdit} disabled={update.isPending} onChange={event => setName(event.target.value)} />
          </label>
          {detail.data.description && <p>{detail.data.description}</p>}
          {update.error && <p role="alert">{update.error.message}</p>}
          {mayEdit && <Button size="sm" type="submit" loading={update.isPending} disabled={!name.trim()}>{t('common.save', { defaultValue: 'Save' })}</Button>}
          <Button size="sm" type="button" variant="secondary" onClick={close}>{t('common.close', { defaultValue: 'Close' })}</Button>
        </form>
      </Card>}
    </WideModal>}
  </div>;
}
