import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { GroupsPanel } from './GroupsPanel';
import { n9Api, type Group } from './api';

vi.mock('./api', async (load) => {
  const actual = await load<typeof import('./api')>();
  return { ...actual, n9Api: {
    ...actual.n9Api,
    groups: vi.fn(), group: vi.fn(), profiles: vi.fn(), users: vi.fn(),
    projects: vi.fn(), catalog: vi.fn(), replaceGroup: vi.fn(),
  } };
});

it('saves all selected profiles in one revision-bound request', async () => {
  const group: Group = {
    id: 'group', name: 'Field group', revision: 3, scope_mode: 'PROJECT_SET', active: true, profile_ids: ['read'],
  };
  const base = { active: true, revision: 1, base_role: 'viewer', permissions: [], modules: {} };
  vi.mocked(n9Api.groups).mockResolvedValue({ items: [group] });
  vi.mocked(n9Api.group).mockResolvedValue({ group, members: [], scopes: [], caps: { modules: {}, denied_keys: [] } });
  vi.mocked(n9Api.profiles).mockResolvedValue({ items: [
    { ...base, id: 'read', name: 'Read' }, { ...base, id: 'review', name: 'Review' },
  ] });
  vi.mocked(n9Api.users).mockResolvedValue([]);
  vi.mocked(n9Api.projects).mockResolvedValue([]);
  vi.mocked(n9Api.catalog).mockResolvedValue({ policy_revision: 3, base_roles: [], role_permissions: {}, modules: {}, permissions: [] });
  vi.mocked(n9Api.replaceGroup).mockResolvedValue(undefined);
  render(<QueryClientProvider client={new QueryClient()}><GroupsPanel /></QueryClientProvider>);
  await screen.findByRole('option', { name: 'Field group' });
  fireEvent.change(screen.getByLabelText('Group'), { target: { value: group.id } });
  fireEvent.click(await screen.findByRole('checkbox', { name: 'Review (viewer)' }));
  fireEvent.click(screen.getByRole('button', { name: 'Save assigned profiles' }));
  await waitFor(() => expect(n9Api.replaceGroup).toHaveBeenCalledWith(group, 'profiles', { profile_ids: ['read', 'review'] }));
});

it('returns to the whole group scope after removing the selected profile', async () => {
  const group: Group = {
    id: 'group', name: 'Field group', revision: 3, scope_mode: 'PROJECT_SET', active: true, profile_ids: ['read'],
  };
  const base = { active: true, revision: 1, base_role: 'viewer', permissions: [], modules: {} };
  const scope = { scope_mode: 'PROJECT_SET' as const, project_ids: ['north'], assignment_profile_id: null };
  vi.mocked(n9Api.groups).mockResolvedValue({ items: [group] });
  vi.mocked(n9Api.group).mockResolvedValue({
    group, members: [], scopes: [scope, { ...scope, assignment_profile_id: 'read', project_ids: [] }],
    caps: { modules: {}, denied_keys: [] },
  });
  vi.mocked(n9Api.profiles).mockResolvedValue({ items: [{ ...base, id: 'read', name: 'Read' }] });
  vi.mocked(n9Api.projects).mockResolvedValue([{ id: 'north', name: 'North project' }]);
  vi.mocked(n9Api.replaceGroup).mockImplementation(async (_, kind) => {
    if (kind === 'profiles') vi.mocked(n9Api.group).mockResolvedValue({
      group: { ...group, revision: 4, profile_ids: [] },
      members: [], scopes: [scope], caps: { modules: {}, denied_keys: [] },
    });
  });
  render(<QueryClientProvider client={new QueryClient()}><GroupsPanel /></QueryClientProvider>);
  await screen.findByRole('option', { name: 'Field group' });
  fireEvent.change(screen.getByLabelText('Group'), { target: { value: group.id } });
  const profile = await screen.findByRole('checkbox', { name: 'Read (viewer)' });
  fireEvent.change(screen.getByLabelText('Scope applies to'), { target: { value: 'read' } });
  fireEvent.click(profile);
  fireEvent.click(screen.getByRole('button', { name: 'Save assigned profiles' }));
  await waitFor(() => {
    expect(screen.getByLabelText('Scope applies to')).toHaveValue('');
    expect(screen.getByRole('checkbox', { name: 'North project' })).toBeChecked();
    expect(screen.getByRole('button', { name: 'Save project scope' })).toBeEnabled();
  });
  fireEvent.click(screen.getByRole('button', { name: 'Save project scope' }));
  await waitFor(() => expect(n9Api.replaceGroup).toHaveBeenCalledWith(
    { ...group, revision: 4, profile_ids: [] },
    'scope', { scope_mode: 'PROJECT_SET', project_ids: ['north'], assignment_profile_id: null },
  ));
});
