import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Badge, Button, Card, WideModal } from '@/shared/ui';
import { ConfirmDialog } from '@/shared/ui/ConfirmDialog';
import { n9Api, type Profile, type ProfileDraft } from './api';
import { ProfileEditor } from './ProfileEditor';

export const profilesKey = ['n9-access-control', 'profiles'];

export function ProfilesPanel() {
  const { t } = useTranslation();
  const queries = useQueryClient();
  const catalog = useQuery({ queryKey: ['n9-access-control', 'catalog'], queryFn: n9Api.catalog });
  const profiles = useQuery({ queryKey: profilesKey, queryFn: n9Api.profiles });
  const [editor, setEditor] = useState<Profile | 'new' | null>(null);
  const [clone, setClone] = useState<Profile | null>(null);
  const [name, setName] = useState('');
  const [deactivate, setDeactivate] = useState<Profile | null>(null);
  const change = useMutation({
    mutationFn: (operation: () => Promise<Profile>) => operation(),
    onSuccess: async () => {
      setEditor(null);
      setClone(null);
      setDeactivate(null);
      await queries.invalidateQueries({ queryKey: ['n9-access-control'] });
    },
  });
  const error = (editor ? null : change.error) ?? catalog.error ?? profiles.error;
  const closeEditor = () => { change.reset(); setEditor(null); };
  const save = (draft: ProfileDraft) => change.mutate(() =>
    editor && editor !== 'new' ? n9Api.updateProfile(editor, draft) : n9Api.createProfile(draft),
  );

  return (
    <Card padding="sm" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="oe-section-title">{t('n9_access.profiles', { defaultValue: 'Permission Profiles' })}</h2>
        <Button size="sm" disabled={!catalog.data || change.isPending} onClick={() => { change.reset(); setEditor('new'); }}>
          {t('n9_access.new_profile', { defaultValue: 'New profile' })}
        </Button>
      </div>
      {(profiles.isPending || catalog.isPending) && <p role="status">{t('common.loading', { defaultValue: 'Loading...' })}</p>}
      {error && <p role="alert" className="text-sm text-danger-600">{error.message}</p>}
      {editor && catalog.data && <WideModal open size="lg" title={editor === 'new' ? t('n9_access.new_profile', { defaultValue: 'New profile' }) : editor.name}
        busy={change.isPending} onClose={closeEditor}>
        {change.error && <p role="alert" className="text-sm text-semantic-error">{change.error.message}</p>}
        <ProfileEditor key={editor === 'new' ? 'new' : editor.id}
        catalog={catalog.data} profile={editor === 'new' ? undefined : editor} busy={change.isPending}
        onSave={save} onCancel={closeEditor} /></WideModal>}
      {profiles.data && <div className="overflow-x-auto">
        <table className="oe-table oe-table-compact">
          <thead><tr><th>{t('n9_access.name', { defaultValue: 'Name' })}</th>
            <th>{t('n9_access.base_role', { defaultValue: 'Base role' })}</th>
            <th>{t('n9_access.keys', { defaultValue: 'Permissions' })}</th>
            <th>{t('common.status', { defaultValue: 'Status' })}</th>
            <th>{t('common.actions', { defaultValue: 'Actions' })}</th></tr></thead>
          <tbody>
            {profiles.data.items.map(profile => <tr key={profile.id}>
              <td className="font-medium">{profile.name}</td>
              <td>{t(`users.roles.${profile.base_role}`, { defaultValue: profile.base_role })}</td>
              <td>{profile.permissions.length}</td>
              <td><Badge size="sm" variant={profile.active ? 'success' : 'neutral'}>{profile.active
                ? t('common.active', { defaultValue: 'Active' }) : t('n9_access.inactive', { defaultValue: 'Inactive' })}</Badge></td>
              <td><div className="flex flex-wrap gap-1">
                <Button size="sm" variant="ghost" disabled={change.isPending} onClick={() => { change.reset(); setEditor(profile); }}>
                  {t('common.edit', { defaultValue: 'Edit' })}</Button>
                <Button size="sm" variant="ghost" disabled={!profile.active || change.isPending} onClick={() => {
                  change.reset(); setName(profile.name + ' ' + t('n9_access.copy', { defaultValue: 'copy' })); setClone(profile);
                }}>{t('n9_access.clone', { defaultValue: 'Clone' })}</Button>
                <Button size="sm" variant="ghost" disabled={!profile.active || change.isPending} onClick={() => {
                  change.reset(); setDeactivate(profile);
                }}>{t('n9_access.deactivate', { defaultValue: 'Deactivate' })}</Button>
              </div></td>
            </tr>)}
            {profiles.data.items.length === 0 && <tr><td colSpan={5} className="text-content-secondary">
              {t('n9_access.empty_profiles', { defaultValue: 'No permission profiles yet.' })}</td></tr>}
          </tbody>
        </table>
      </div>}
      {clone && <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => {
        event.preventDefault(); change.mutate(() => n9Api.cloneProfile(clone, name.trim()));
      }}>
        <label className="oe-label">{t('n9_access.clone_name', { defaultValue: 'Name of cloned profile' })}
          <input required maxLength={255} value={name} onChange={(event) => setName(event.target.value)}
            className="oe-input w-full" />
        </label>
        <Button size="sm" type="submit" disabled={!name.trim() || change.isPending}>{t('n9_access.clone', { defaultValue: 'Clone' })}</Button>
        <Button size="sm" type="button" variant="secondary" onClick={() => setClone(null)}>{t('common.cancel', { defaultValue: 'Cancel' })}</Button>
      </form>}
      <ConfirmDialog
        open={Boolean(deactivate)}
        title={t('n9_access.deactivate_profile', { defaultValue: 'Deactivate profile?' })}
        message={deactivate?.name ?? ''}
        loading={change.isPending}
        confirmLabel={t('n9_access.deactivate', { defaultValue: 'Deactivate' })}
        onCancel={() => setDeactivate(null)}
        onConfirm={() => { if (deactivate) change.mutate(() => n9Api.deactivateProfile(deactivate)); }}
      />
    </Card>
  );
}
