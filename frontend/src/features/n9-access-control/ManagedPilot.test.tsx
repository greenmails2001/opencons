import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { ManagedPilot } from './ManagedPilot';
import { projectsApi } from '@/features/projects/api';
import { boqApi } from '@/features/boq/api';

vi.mock('@/features/projects/api', () => ({ projectsApi: { list: vi.fn(), get: vi.fn() } }));
vi.mock('@/features/boq/api', () => ({ boqApi: { list: vi.fn() } }));

it('shows only server-visible projects and never loads BOQs in the read pilot', async () => {
  vi.mocked(projectsApi.list).mockResolvedValue([{ id: 'allowed', name: 'Allowed' }] as never);
  vi.mocked(projectsApi.get).mockResolvedValue({ id: 'allowed', name: 'Allowed', status: 'active' } as never);
  const client = new QueryClient();
  render(<QueryClientProvider client={client}><ManagedPilot userId="fixture" scope="project-read" /></QueryClientProvider>);
  const select = await screen.findByRole('combobox');
  expect(screen.getAllByRole('option')).toHaveLength(2);
  fireEvent.change(select, { target: { value: 'allowed' } });
  await screen.findByRole('heading', { name: 'Allowed' });
  expect(projectsApi.get).toHaveBeenCalledWith('allowed');
  expect(boqApi.list).not.toHaveBeenCalled();
});

it('hides stale detail and BOQ data after a scoped read is denied', async () => {
  vi.mocked(projectsApi.list).mockResolvedValue([{ id: 'allowed', name: 'Allowed' }] as never);
  vi.mocked(projectsApi.get).mockResolvedValue({ id: 'allowed', name: 'Allowed', status: 'active' } as never);
  vi.mocked(boqApi.list).mockResolvedValue([{ id: 'bill', name: 'Fixture bill' }] as never);
  const client = new QueryClient();
  render(<QueryClientProvider client={client}><ManagedPilot userId="fixture" scope="projects-boq" /></QueryClientProvider>);
  fireEvent.change(await screen.findByRole('combobox'), { target: { value: 'allowed' } });
  await screen.findByText('Fixture bill');
  vi.mocked(projectsApi.get).mockRejectedValue(new Error('Access denied'));
  await client.refetchQueries({ queryKey: ['n9-managed-pilot', 'fixture', 'projects-boq', 'project'] });
  await waitFor(() => expect(screen.queryByText('Fixture bill')).toBeNull());
  expect(screen.getByRole('alert')).toHaveTextContent('Access denied');
});
