import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { ProfilesPanel } from './ProfilesPanel';
import { n9Api } from './api';

vi.mock('./api', async (load) => {
  const actual = await load<typeof import('./api')>();
  return { ...actual, n9Api: {
    ...actual.n9Api, catalog: vi.fn(), profiles: vi.fn(), createProfile: vi.fn(),
  } };
});

it('keeps a failed save in its editor and discards the error and draft on cancel', async () => {
  vi.mocked(n9Api.catalog).mockResolvedValue({
    policy_revision: 1, base_roles: ['viewer'], role_permissions: { viewer: [] }, modules: {}, permissions: [],
  });
  vi.mocked(n9Api.profiles).mockResolvedValue({ items: [] });
  vi.mocked(n9Api.createProfile).mockRejectedValueOnce(new Error('Revision rejected'));
  render(<QueryClientProvider client={new QueryClient()}><ProfilesPanel /></QueryClientProvider>);
  const newProfile = await screen.findByRole('button', { name: 'New profile' });
  await waitFor(() => expect(newProfile).toBeEnabled());
  fireEvent.click(newProfile);
  const dialog = within(await screen.findByRole('dialog'));
  fireEvent.change(dialog.getByLabelText('Name'), { target: { value: 'Test profile' } });
  fireEvent.click(dialog.getByRole('button', { name: 'Save' }));
  expect(await dialog.findByRole('alert')).toHaveTextContent('Revision rejected');
  expect(screen.getAllByRole('alert')).toHaveLength(1);
  expect(dialog.getByLabelText('Name')).toHaveValue('Test profile');
  fireEvent.click(dialog.getByRole('button', { name: 'Cancel' }));
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'New profile' }));
  expect(within(await screen.findByRole('dialog')).getByLabelText('Name')).toHaveValue('');
});
