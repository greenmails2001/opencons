import { useId, useState } from 'react';
import { ChevronDown, ChevronRight, Search } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Button, Input } from '@/shared/ui';
import { MODULE_GROUPS, ModuleAccessRow } from '@/features/users/ModuleAccessRow';
import { moduleDisplayNameKey } from '@/features/modules/moduleDisplayName';
import type { Catalog, Cap, Profile, ProfileDraft } from './api';

export function ProfileEditor({ catalog, profile, busy, onSave, onCancel }: {
  catalog: Catalog;
  profile?: Profile;
  busy: boolean;
  onSave: (draft: ProfileDraft) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<ProfileDraft>(() => profile
    ? { name: profile.name, base_role: profile.base_role, permissions: profile.permissions, modules: profile.modules }
    : { name: '', base_role: catalog.base_roles[0] ?? '', permissions: [], modules: {} });
  const [search, setSearch] = useState('');
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const descriptionId = useId();
  const eligible = new Set(catalog.role_permissions[draft.base_role] ?? []);
  const invalid = draft.permissions.filter((key) => !eligible.has(key));
  const coreIds = new Set(MODULE_GROUPS.flatMap((group) => group.modules.map((mod) => mod.id)));
  const allGroups = [...MODULE_GROUPS.map(group => ({ key: group.key, ids: group.modules.map(mod => mod.id) })),
    { key: 'other', ids: Object.keys(catalog.modules).filter(id => !coreIds.has(id)) }];
  const moduleName = (id: string) => coreIds.has(id)
    ? t(`users.modules.${id}`)
    : t(moduleDisplayNameKey(id), { defaultValue: id.replace(/_/g, ' ') });
  const query = search.trim().toLowerCase();
  const match = (key: string) => key.toLowerCase().includes(query);
  const groups = allGroups.map(group => ({ ...group, ids: group.ids.filter(id => catalog.modules[id] &&
    (match(id) || match(moduleName(id)) || catalog.modules[id].some(match))) })).filter(group => group.ids.length);

  function setRole(role: string) {
    const allowed = new Set(catalog.role_permissions[role] ?? []);
    setDraft(old => ({ ...old, base_role: role, permissions: old.permissions.filter(key => allowed.has(key)) }));
  }

  function setModule(id: string, cap: Cap) {
    setDraft(old => ({ ...old, modules: { ...old.modules, [id]: cap } }));
    if (cap !== 'NONE') setExpanded(old => new Set(old).add(id));
  }

  function toggleKey(key: string) {
    setDraft(old => ({
      ...old,
      permissions: old.permissions.includes(key)
        ? old.permissions.filter(k => k !== key)
        : [...old.permissions, key],
    }));
  }

  return (
    <form className="space-y-3" onSubmit={event => {
      event.preventDefault();
      if (!busy && draft.name.trim() && !invalid.length) onSave(draft);
    }}>
      <div className="grid gap-3 sm:grid-cols-2">
        <label><span className="oe-label">{t('n9_access.name', { defaultValue: 'Name' })}</span>
          <input required disabled={busy} value={draft.name} maxLength={255} className="oe-input w-full"
            onChange={event => setDraft({ ...draft, name: event.target.value })} />
        </label>
        <label><span className="oe-label">{t('n9_access.base_role', { defaultValue: 'Base role' })}</span>
          <select disabled={busy} value={draft.base_role} className="oe-select w-full" onChange={event => setRole(event.target.value)}>
            {catalog.base_roles.map(role => <option key={role} value={role}>{t(`users.roles.${role}`, { defaultValue: role })}</option>)}
          </select>
        </label>
      </div>
      <Input disabled={busy} aria-label={t('n9_access.search_permissions', { defaultValue: 'Search permissions' })} value={search}
        icon={<Search size={14} />} onChange={event => setSearch(event.target.value)}
        placeholder={t('n9_access.search_permissions', { defaultValue: 'Search modules or permissions' })} />
      <p className="oe-subtitle">
        {t('n9_access.module_help', { defaultValue: 'Tick a module to open its permission checklist. Tick each permission you want to grant. View allows read, Edit allows read and write, Full includes reviewed restricted actions and export within the base role.' })}
      </p>
      {invalid.length > 0 && <div role="alert" className="text-sm text-semantic-error">
        {t('n9_access.ceiling_changed', { defaultValue: 'Some selected permissions exceed the current ceiling.' })}
        <Button size="sm" type="button" variant="secondary" disabled={busy} onClick={() => setRole(draft.base_role)}>
          {t('n9_access.remove_ineligible', { defaultValue: 'Remove ineligible selections' })}
        </Button>
      </div>}
      <div className="max-h-[55vh] overflow-y-auto">
        {!groups.length && <p className="oe-subtitle">{t('n9_access.no_match', { defaultValue: 'No matching modules or permissions.' })}</p>}
        {groups.map(group => <div key={group.key} className="mb-4">
            <h4 className="oe-overline mb-2">{group.key === 'other'
              ? t('n9_access.other_modules', { defaultValue: 'Other registered modules' })
              : t(`users.module_group.${group.key}`)}</h4>
            <div className="space-y-1">
              {group.ids.map(id => {
                const keys = catalog.modules[id] ?? [];
                const cap = draft.modules[id] ?? 'NONE';
                const open = expanded.has(id) || Boolean(query);
                const name = moduleName(id);
                const hasInactiveSelection = cap === 'NONE' && keys.some(key => draft.permissions.includes(key));
                const inactiveId = `${descriptionId}-${id}`;
                return <div key={id}>
                  <ModuleAccessRow name={name} access={{ visible: cap !== 'NONE', access: cap.toLowerCase() as 'none' | 'view' | 'edit' | 'full' }}
                    disabled={busy || !keys.some(key => eligible.has(key))}
                    onToggle={() => setModule(id, cap === 'NONE' ? 'VIEW' : 'NONE')}
                    onLevel={level => setModule(id, level.toUpperCase() as Cap)} />
                  <Button type="button" variant="ghost" size="sm" disabled={busy || Boolean(query)} aria-expanded={open} aria-label={`${name} permissions`}
                    onClick={() => setExpanded(previous => {
                      const next = new Set(previous);
                      if (next.has(id)) next.delete(id); else next.add(id);
                      return next;
                    })} icon={open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}>
                    {keys.filter(key => draft.permissions.includes(key)).length} / {keys.filter(key => eligible.has(key)).length}
                    {' '}{t('n9_access.keys', { defaultValue: 'permissions' })}
                  </Button>
                  {hasInactiveSelection && <p id={inactiveId} className="oe-subtitle ps-6">
                    {t('n9_access.inactive_selection', { defaultValue: 'Selected permissions are inactive while this module is set to None.' })}
                  </p>}
                  {open && <div className="grid gap-1 ps-6 sm:grid-cols-2">
                    {keys.filter(key => match(id) || match(name) || match(key)).map(key => (
                      <label key={key} className="flex items-center gap-2 text-xs break-all">
                        <input type="checkbox" className="accent-oe-blue" checked={draft.permissions.includes(key)}
                          aria-describedby={hasInactiveSelection && draft.permissions.includes(key) ? inactiveId : undefined}
                          disabled={busy || !eligible.has(key)} onChange={() => toggleKey(key)} />
                        <span className={eligible.has(key) ? 'text-content-primary' : 'text-content-tertiary'}>{key}</span>
                      </label>
                    ))}
                  </div>}
                </div>;
              })}
            </div>
          </div>)}
      </div>
      <div className="flex justify-end gap-2 border-t border-border pt-3">
        <Button size="sm" type="button" variant="ghost" disabled={busy} onClick={onCancel}>{t('common.cancel', { defaultValue: 'Cancel' })}</Button>
        <Button size="sm" type="submit" disabled={busy || !draft.name.trim() || invalid.length > 0}>
          {t('common.save', { defaultValue: 'Save' })}
        </Button>
      </div>
    </form>
  );
}
