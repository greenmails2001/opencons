import { apiGet, apiPatch, apiPost, apiPut } from '@/shared/lib/api';

export const ROOT = '/v1/n9-access-control';
export const CAPS = ['NONE', 'VIEW', 'EDIT', 'FULL'] as const;
export type Cap = typeof CAPS[number];
export type ScopeMode = 'PROJECT_SET' | 'NATIVE_ACCESSIBLE';
export type Catalog = {
  policy_revision: number;
  base_roles: string[];
  role_permissions: Record<string, string[]>;
  permissions: { key: string; minimum_role: string; protected: boolean }[];
  modules: Record<string, string[]>;
};
export type ProfileDraft = { name: string; base_role: string; permissions: string[]; modules: Record<string, Cap> };
export type Profile = ProfileDraft & { id: string; revision: number; active: boolean };
export type Group = { id: string; name: string; revision: number; active: boolean; scope_mode: ScopeMode; profile_ids: string[] };
export type Scope = { scope_mode: ScopeMode; project_ids: string[]; assignment_profile_id: string | null };
export type GroupPolicy = {
  group: Group;
  members: { user_id: string; active: boolean }[];
  scopes: Scope[];
  caps: { modules: Record<string, Cap>; denied_keys: string[] };
};
export type PilotScope = 'project-read' | 'projects-boq';
export type Mode = { pilot_scope?: PilotScope | null; user_id: string; mode: 'LEGACY' | 'MANAGED' | 'NATIVE_ADMIN'; revision: number };
export type User = { id: string; email: string; full_name: string; role: string; is_active: boolean };

export const n9Api = {
  catalog: () => apiGet<Catalog>(ROOT + '/catalog/'),
  profiles: () => apiGet<{ items: Profile[] }>(ROOT + '/profiles/'),
  createProfile: (data: ProfileDraft) => apiPost<Profile>(ROOT + '/profiles/', data),
  updateProfile: (p: Profile, data: ProfileDraft) =>
    apiPatch<Profile>(ROOT + '/profiles/' + p.id + '/', { ...data, expected_revision: p.revision }),
  cloneProfile: (p: Profile, name: string) =>
    apiPost<Profile>(ROOT + '/profiles/' + p.id + '/clone/', { name, expected_revision: p.revision }),
  deactivateProfile: (p: Profile) =>
    apiPost<Profile>(ROOT + '/profiles/' + p.id + '/deactivate/', { expected_revision: p.revision }),
  groups: () => apiGet<{ items: Group[] }>(ROOT + '/groups/'),
  group: (id: string) => apiGet<GroupPolicy>(ROOT + '/groups/' + id + '/policy/'),
  createGroup: (name: string, scope_mode: ScopeMode) => apiPost<Group>(ROOT + '/groups/', { name, scope_mode }),
  updateGroup: (g: Group, name: string) =>
    apiPatch<Group>(ROOT + '/groups/' + g.id + '/', { name, expected_revision: g.revision }),
  deactivateGroup: (g: Group) =>
    apiPost<Group>(ROOT + '/groups/' + g.id + '/deactivate/', { expected_revision: g.revision }),
  replaceGroup: (g: Group, kind: 'profiles' | 'members' | 'scope' | 'caps', data: object) =>
    apiPut(ROOT + '/groups/' + g.id + '/' + kind + '/', { ...data, expected_revision: g.revision }),
  users: async () => {
    const users: User[] = [];
    for (let offset = 0; ; offset += 500) {
      const page = await apiGet<User[]>(`/v1/users/?offset=${offset}&limit=500&is_active=true`);
      users.push(...page);
      if (page.length < 500) return users;
    }
  },
  projects: async () => {
    const projects: { id: string; name: string }[] = [];
    for (let offset = 0; ; offset += 500) {
      const page = await apiGet<{ id: string; name: string }[]>(`/v1/projects/?offset=${offset}&limit=500&status=all`);
      projects.push(...page);
      if (page.length < 500) return projects;
    }
  },
  mode: (id: string) => apiGet<Mode>(ROOT + '/users/' + id + '/mode/'),
  preview: (id: string, project: string) => apiGet<{
    decisions: { permission: string; code: string; group_id: string | null; profile_id: string | null }[];
  }>(`${ROOT}/users/${id}/projects/${project}/access-preview/`),
  setMode: (m: Mode, mode: 'LEGACY' | 'MANAGED') =>
    apiPut<Mode>(ROOT + '/users/' + m.user_id + '/mode/', { mode, expected_revision: m.revision }),
};
