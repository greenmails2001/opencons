import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Card } from '@/shared/ui';
import { moduleDisplayNameKey } from '@/features/modules/moduleDisplayName';
import { useTranslation } from 'react-i18next';
import { normalizeRole } from '@/shared/lib/roles';
import { CAPS, n9Api, type Cap, type GroupPolicy, type ScopeMode } from './api';
import { profilesKey } from './ProfilesPanel';

const groupsKey = ['n9-access-control', 'groups'];
const input = 'oe-input w-full';
const select = 'oe-select w-full';

export function GroupsPanel() {
  const groups = useQuery({ queryKey: groupsKey, queryFn: n9Api.groups });
  const client = useQueryClient();
  const [id, setId] = useState('');
  const [name, setName] = useState('');
  const policy = useQuery({
    queryKey: [...groupsKey, id], queryFn: () => n9Api.group(id), enabled: Boolean(id),
  });
  const create = useMutation({
    mutationFn: () => n9Api.createGroup(name.trim(), 'PROJECT_SET'),
    onSuccess: async (group) => {
      setId(group.id);
      setName('');
      await client.invalidateQueries({ queryKey: groupsKey });
    },
  });
  const error = create.error ?? groups.error ?? policy.error;
  return (
    <Card padding="sm" className="space-y-3">
      <h2 className="oe-section-title">User Groups</h2>
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
        <label className="oe-label">New group name
          <input className={input} required maxLength={255} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <Button size="sm" type="submit" disabled={!name.trim() || create.isPending}>Create group</Button>
      </form>
      {error && <p role="alert">{error.message}</p>}
      <label className="oe-label">Group
        <select className={select} value={id} onChange={(e) => setId(e.target.value)}>
          <option value="">Select a group</option>
          {groups.data?.items.map((g) => <option key={g.id} value={g.id}>{g.name}{g.active ? '' : ' (Inactive)'}</option>)}
        </select>
      </label>
      {policy.data && <GroupEditor key={policy.data.group.id} policy={policy.data} />}
    </Card>
  );
}

function GroupEditor({ policy }: { policy: GroupPolicy }) {
  const { t } = useTranslation();
  const { group } = policy;
  const client = useQueryClient();
  const profiles = useQuery({ queryKey: profilesKey, queryFn: n9Api.profiles });
  const directory = useQuery({ queryKey: ['n9-access-control', 'directory'], queryFn: n9Api.users });
  const projects = useQuery({ queryKey: ['n9-access-control', 'projects'], queryFn: n9Api.projects });
  const catalog = useQuery({ queryKey: ['n9-access-control', 'catalog'], queryFn: n9Api.catalog });
  const [selectedAssignment, setAssignment] = useState('');
  const assignment = group.profile_ids.includes(selectedAssignment) ? selectedAssignment : '';
  const scope = policy.scopes.find((s) => (s.assignment_profile_id ?? '') === assignment);
  const change = useMutation({
    mutationFn: (operation: () => Promise<unknown>) => operation(),
    onSuccess: async () => { await client.invalidateQueries({ queryKey: groupsKey }); },
  });
  const error = change.error ?? profiles.error ?? directory.error ?? projects.error ?? catalog.error;
  const locked = !group.active || change.isPending;
  const replace = (kind: 'profiles' | 'members' | 'scope' | 'caps', data: object) =>
    change.mutate(() => n9Api.replaceGroup(group, kind, data));
  return (
    <div className="space-y-3" key={group.revision}>
      {error && <p role="alert">{error.message}</p>}
      <form className="flex flex-wrap gap-2" onSubmit={(e) => {
        e.preventDefault();
        const name = String(new FormData(e.currentTarget).get('group_name')).trim();
        if (name) change.mutate(() => n9Api.updateGroup(group, name));
      }}>
        <input className={input} aria-label="Group name" name="group_name" defaultValue={group.name} disabled={locked} required maxLength={255} />
        <Button size="sm" type="submit" disabled={locked}>Rename group</Button>
      </form>
      {profiles.data && <ListEditor label="Assigned profiles" initial={group.profile_ids} disabled={locked}
        onSave={profile_ids => replace('profiles', { profile_ids })}
        items={[
          ...profiles.data.items.filter(p => p.active || group.profile_ids.includes(p.id))
            .map(p => ({ id: p.id, label: `${p.name} (${p.base_role})${p.active ? '' : ' (Inactive)'}` })),
          ...group.profile_ids.filter(id => !profiles.data.items.some(p => p.id === id))
            .map(id => ({ id, label: `${id} (Unavailable)` })),
        ]} />}
      {directory.data && <ListEditor label="Group members" initial={policy.members.filter(m => m.active).map(m => m.user_id)}
        disabled={locked} onSave={user_ids => replace('members', { user_ids })}
        items={[
          ...directory.data.filter(u => normalizeRole(u.role) !== 'admin')
            .map(u => ({ id: u.id, label: `${u.full_name || u.email} (${u.role})` })),
          ...policy.members.filter(m => m.active && !directory.data.some(u => u.id === m.user_id && normalizeRole(u.role) !== 'admin'))
            .map(m => ({ id: m.user_id, label: `${m.user_id} (Unavailable)` })),
        ]} />}
      <label className="oe-label">Scope applies to
        <select className={select} disabled={locked} value={assignment} onChange={(e) => setAssignment(e.target.value)}>
          <option value="">Whole group</option>
          {group.profile_ids.map((pid) =>
            <option key={pid} value={pid}>{profiles.data?.items.find((p) => p.id === pid)?.name ?? pid}</option>)}
        </select>
      </label>
      {projects.data && <ScopeEditor key={assignment} initial={scope?.scope_mode ?? 'NATIVE_ACCESSIBLE'}
        projectIds={scope?.project_ids ?? []} disabled={locked}
        items={[
          ...projects.data.map(p => ({ id: p.id, label: p.name })),
          ...(scope?.project_ids ?? []).filter(id => !projects.data.some(p => p.id === id))
            .map(id => ({ id, label: `${id} (Unavailable)` })),
        ]}
        onSave={(scope_mode, project_ids) => replace('scope', { scope_mode, project_ids, assignment_profile_id: assignment || null })} />}
      {catalog.data && <form className="space-y-2" onSubmit={(e) => {
        e.preventDefault();
        const values = new FormData(e.currentTarget);
        const modules: Record<string, Cap> = {};
        for (const module of Object.keys(catalog.data.modules)) {
          const cap = values.get('cap:' + module);
          if (cap) modules[module] = cap as Cap;
        }
        replace('caps', { modules, denied_keys: values.getAll('deniedKeys') });
      }}>
        <details className="space-y-2"><summary className="oe-card-title cursor-pointer">Module restrictions</summary>
        <fieldset disabled={locked} className="max-h-48 space-y-1 overflow-y-auto">
          <legend className="oe-label">Module access limits</legend>
          {Object.keys(catalog.data.modules).map((module) => <label key={module} className="flex items-center justify-between gap-2 text-sm">
            {t(moduleDisplayNameKey(module), { defaultValue: module.replace(/_/g, ' ') })}
            <select className="oe-select-sm" name={'cap:' + module} defaultValue={policy.caps.modules[module] ?? ''}>
              <option value="">Inherit</option>
              {CAPS.map((cap) => <option key={cap}>{cap}</option>)}
            </select>
          </label>)}
        </fieldset>
        <label className="oe-label">Denied permissions
          <select multiple disabled={locked} className="oe-input w-full min-h-20" name="deniedKeys" defaultValue={policy.caps.denied_keys}>
            {catalog.data.permissions.filter((p) => !p.protected).map((p) => <option key={p.key}>{p.key}</option>)}
          </select>
        </label>
        <Button size="sm" type="submit" disabled={locked}>Save module restrictions</Button>
        </details>
      </form>}
    </div>
  );
}

function ListEditor({ label, initial, disabled, onSave, items }: {
  label: string; initial: string[]; disabled: boolean; onSave: (ids: string[]) => void;
  items: { id: string; label: string }[];
}) {
  return <form className="space-y-2" onSubmit={event => {
    event.preventDefault();
    onSave(new FormData(event.currentTarget).getAll('selection').map(String));
  }}>
    <fieldset disabled={disabled}>
      <legend className="oe-label">{label}</legend>
      <div className="max-h-48 overflow-y-auto">
        <table className="oe-table oe-table-compact">
          <tbody>{items.map(item => <tr key={item.id}><td>
            <label className="flex items-center gap-2">
              <input type="checkbox" className="accent-oe-blue" name="selection" value={item.id}
                defaultChecked={initial.includes(item.id)} />
              {item.label}
            </label>
          </td></tr>)}</tbody>
        </table>
      </div>
    </fieldset>
    <Button size="sm" type="submit" disabled={disabled}>Save {label.toLowerCase()}</Button>
  </form>;
}

function ScopeEditor({ initial, projectIds, disabled, onSave, items }: {
  initial: ScopeMode; projectIds: string[]; disabled: boolean;
  onSave: (mode: ScopeMode, projects: string[]) => void;
  items: { id: string; label: string }[];
}) {
  const [mode, setMode] = useState(initial);
  const [projects, setProjects] = useState(projectIds);
  return <form className="space-y-2" onSubmit={(e) => {
        e.preventDefault(); if (!disabled) onSave(mode, mode === 'PROJECT_SET' ? projects : []);
  }}>
    <label className="oe-label">Project scope
      <select className={select} disabled={disabled} value={mode} onChange={(e) => setMode(e.target.value as ScopeMode)}>
        <option value="PROJECT_SET">Selected projects</option>
        <option value="NATIVE_ACCESSIBLE">All natively accessible projects</option>
      </select>
    </label>
    {mode === 'PROJECT_SET' && <fieldset disabled={disabled}>
      <legend className="oe-label">Projects</legend>
      <div className="max-h-48 overflow-y-auto">
        <table className="oe-table oe-table-compact"><tbody>
          {items.map(item => <tr key={item.id}><td>
            <label className="flex items-center gap-2">
              <input type="checkbox" className="accent-oe-blue" checked={projects.includes(item.id)}
                onChange={() => setProjects(old => old.includes(item.id)
                  ? old.filter(id => id !== item.id) : [...old, item.id])} />
              {item.label}
            </label>
          </td></tr>)}
        </tbody></table>
      </div>
    </fieldset>}
    <Button size="sm" type="submit" disabled={disabled}>Save project scope</Button>
  </form>;
}
