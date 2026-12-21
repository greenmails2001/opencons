import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { boqApi } from '@/features/boq/api';
import { projectsApi } from '@/features/projects/api';
import { Badge, Button, Card } from '@/shared/ui';
import type { PilotScope } from './api';

export function ManagedPilot({ userId, scope }: { userId: string; scope: PilotScope }) {
  const { t } = useTranslation();
  const [projectId, setProjectId] = useState('');
  const queryKey = ['n9-managed-pilot', userId, scope];
  const options = { retry: false, gcTime: 0 } as const;
  const projects = useQuery({
    ...options, queryKey: [...queryKey, 'projects'], queryFn: projectsApi.list,
  });
  const selected = !projects.isError && !!projects.data?.some((project) => project.id === projectId);
  const project = useQuery({
    ...options, queryKey: [...queryKey, 'project', projectId], queryFn: () => projectsApi.get(projectId),
    enabled: selected,
  });
  const detail = selected && !project.isError ? project.data : undefined;
  const boqs = useQuery({
    ...options, queryKey: [...queryKey, 'boqs', projectId], queryFn: () => boqApi.list(projectId),
    enabled: Boolean(detail) && scope === 'projects-boq',
  });
  const loading = t('common.loading', { defaultValue: 'Loading...' });

  return <>
    {projects.isPending && <p role="status">{loading}</p>}
    {projects.error && <p role="alert">{projects.error.message}</p>}
    {!projects.isError && projects.data && <label className="oe-label">
      {t('n9_access.select_project', { defaultValue: 'Select a project' })}
      <select className="oe-select w-full" value={selected ? projectId : ''} onChange={(event) => setProjectId(event.target.value)}>
        <option value="">{t('n9_access.select_project', { defaultValue: 'Select a project' })}</option>
        {projects.data.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>
    </label>}
    {projects.data?.length === 0 && !projects.isError &&
      <p role="status">{t('n9_access.no_visible_projects', { defaultValue: 'No projects are assigned to this account.' })}</p>}
    {selected && project.isPending && <p role="status">{loading}</p>}
    {selected && project.error && <p role="alert">{project.error.message}</p>}
    {detail && <Card padding="sm" className="space-y-2">
      <h2 className="oe-card-title">{detail.name}</h2>
      <Badge size="sm">{detail.status}</Badge>
      {detail.description && <p>{detail.description}</p>}
      {scope === 'projects-boq' && <>
        <h3 className="oe-card-title">BOQ</h3>
        {boqs.isPending && <p role="status">{loading}</p>}
        {boqs.error && <p role="alert">{boqs.error.message}</p>}
        {!boqs.isError && boqs.data && (boqs.data.length > 0
          ? <div className="overflow-x-auto">
            <table className="oe-table oe-table-compact">
              <thead><tr><th scope="col">{t('common.name', { defaultValue: 'Name' })}</th></tr></thead>
              <tbody>{boqs.data.map((bill) => <tr key={bill.id}><td>{bill.name}</td></tr>)}</tbody>
            </table>
          </div>
          : <p>{t('n9_access.no_boqs', { defaultValue: 'No BOQs in this project.' })}</p>)}
      </>}
    </Card>}
    {projects.isError && <Button size="sm" variant="secondary" onClick={() => void projects.refetch()}>
      {t('common.retry', { defaultValue: 'Retry' })}
    </Button>}
  </>;
}
