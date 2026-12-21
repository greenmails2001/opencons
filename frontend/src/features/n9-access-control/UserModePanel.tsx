import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Badge, Button, Card } from '@/shared/ui';
import { ConfirmDialog } from '@/shared/ui/ConfirmDialog';
import { normalizeRole } from '@/shared/lib/roles';
import { useState } from 'react';
import { useAccessControlEnabled } from './AccessControlPanel';
import { n9Api } from './api';

export function UserModePanel({ user }: { user: { id: string; role: string; is_active: boolean } }) {
  const { t } = useTranslation();
  const enabled = useAccessControlEnabled();
  const nativeAdmin = normalizeRole(user.role) === 'admin';
  const client = useQueryClient();
  const [confirm, setConfirm] = useState<'LEGACY' | 'MANAGED' | null>(null);
  const [project, setProject] = useState('');
  const projects = useQuery({
    queryKey: ['n9-access-control', 'projects'], queryFn: n9Api.projects,
    enabled: enabled && !nativeAdmin && user.is_active,
  });
  const preview = useQuery({
    queryKey: ['n9-access-control', 'preview', user.id, project],
    queryFn: () => n9Api.preview(user.id, project),
    enabled: enabled && !nativeAdmin && user.is_active && Boolean(project),
  });
  const mode = useQuery({
    queryKey: ['n9-access-control', 'mode', user.id],
    queryFn: () => n9Api.mode(user.id),
    enabled: enabled && !nativeAdmin,
  });
  const change = useMutation({
    mutationFn: () => {
      if (!mode.data || !confirm || mode.data.mode === confirm) throw new Error('No mode change selected');
      if (confirm === 'MANAGED' && !mode.data.pilot_scope) throw new Error('Managed pilot unavailable');
      return n9Api.setMode(mode.data, confirm);
    },
    onSuccess: async () => {
      setConfirm(null);
      await client.invalidateQueries({ queryKey: ['n9-access-control', 'mode', user.id] });
    },
  });
  if (!enabled || nativeAdmin) return null;
  return <Card padding="sm" className="space-y-2">
    <h3 className="oe-card-title">{t('n9_access.mode', { defaultValue: 'Authorization mode' })}</h3>
    <Badge size="sm">{mode.data?.mode ?? t('common.loading', { defaultValue: 'Loading...' })}</Badge>
    {mode.error && <p role="alert">{mode.error.message}</p>}
    {change.error && <p role="alert">{change.error.message}</p>}
    {projects.data && <label className="oe-label">
      {t('n9_access.project_preview', { defaultValue: 'Preview Managed project access' })}
      <select className="oe-select w-full" value={project}
        onChange={(event) => setProject(event.target.value)}>
        <option value="">{t('n9_access.select_project', { defaultValue: 'Select a project' })}</option>
        {projects.data.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>
    </label>}
    {(projects.error || preview.error) && <p role="alert">{(projects.error ?? preview.error)?.message}</p>}
    {preview.data && <div className="overflow-x-auto">
      <table className="oe-table oe-table-compact">
        <thead><tr><th>{t('n9_access.permission', { defaultValue: 'Permission' })}</th><th>{t('common.status', { defaultValue: 'Status' })}</th></tr></thead>
        <tbody>{preview.data.decisions.map(entry => <tr key={entry.permission}>
          <td>{entry.permission}{entry.group_id && <div className="text-xs text-content-tertiary break-all">Group {entry.group_id} / Profile {entry.profile_id}</div>}</td>
          <td><Badge size="sm" variant={entry.code === 'ALLOW' ? 'success' : 'neutral'}>{entry.code}</Badge></td>
        </tr>)}</tbody>
      </table>
    </div>}
    {mode.data?.mode === 'LEGACY' && (mode.data.pilot_scope
      ? <Button size="sm" disabled={!user.is_active || change.isPending} onClick={() => setConfirm('MANAGED')}>
        {t('n9_access.enable_pilot', { defaultValue: 'Enable Managed pilot' })}
      </Button>
      : <p className="text-sm text-content-secondary">
        {t('n9_access.enrollment_pending', { defaultValue: 'Managed enrollment is pending authorization acceptance.' })}
      </p>)}
    {mode.data?.mode === 'MANAGED' && <Button size="sm" disabled={!user.is_active || change.isPending} onClick={() => setConfirm('LEGACY')}>
      {t('n9_access.restore_legacy', { defaultValue: 'Restore Legacy mode' })}
    </Button>}
    <ConfirmDialog open={confirm !== null} title={confirm === 'MANAGED'
      ? t('n9_access.enable_pilot', { defaultValue: 'Enable Managed pilot' })
      : t('n9_access.restore_legacy', { defaultValue: 'Restore Legacy mode' })}
      message={confirm === 'MANAGED'
        ? t('n9_access.enable_pilot_hint', { defaultValue: 'This account will use assigned profiles and groups within the configured pilot ({{scope}}). Other operations are denied.', scope: mode.data?.pilot_scope })
        : t('n9_access.restore_legacy_hint', { defaultValue: 'This restores the native role authorization for this user.' })}
      onConfirm={() => change.mutate()} onCancel={() => setConfirm(null)} loading={change.isPending}
      confirmLabel={t('common.confirm', { defaultValue: 'Confirm' })} variant="warning" />
  </Card>;
}
