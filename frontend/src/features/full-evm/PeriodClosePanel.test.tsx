import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { beforeEach, expect, it, vi } from 'vitest';
import { useAuthStore } from '@/stores/useAuthStore';
import {
  approvePeriodClose, listMeasures, listPeriodCloses, rejectPeriodClose, submitPeriodClose,
  type Measure, type PeriodClose,
} from './api';
import { PeriodClosePanel } from './PeriodClosePanel';

vi.mock('./api', async (original) => ({
  ...(await original<typeof import('./api')>()),
  listMeasures: vi.fn(), listPeriodCloses: vi.fn(), submitPeriodClose: vi.fn(), approvePeriodClose: vi.fn(), rejectPeriodClose: vi.fn(),
}));

const fixture = {
  id: 'period-close', measure_id: 'measure', baseline_id: 'baseline', baseline_name: 'Delivery baseline',
  project_id: 'project', data_date: '2026-11-30', currency: 'USD', source: 'manual',
  ac_reference: 'Monthly reconciliation ledger', requested_by: 'submitter', requested_at: '2026-12-01T00:00:00Z',
  approved_by: null, approved_at: null, rejected_by: null, rejected_at: null, rejection_reason: null, status: 'submitted',
  pv: '100', ev: '80', ac: '90', bac: '1000', spi: '0.8', cpi: '0.88888889',
} satisfies PeriodClose;

const measure: Measure = {
  ...fixture, id: fixture.measure_id, planned_quantity: null, actual_quantity: null, sv: '-20', cv: '-10',
  percent_complete: '0.08', percent_spent: '0.09', eac_method: 'auto', eac_method_effective: 'cpi',
  eac: '1125', etc: '1035', vac: '-125', tcpi_bac: null, tcpi_eac: null, eac_variants: {}, notes: null,
  validation_status: 'passed', validation_findings: [], validation_score: null, metadata: {},
  created_at: fixture.requested_at, updated_at: fixture.requested_at,
};

function renderPanel(status: 'approved' | 'draft' = 'approved') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>
    <PeriodClosePanel baseline={{ id: fixture.baseline_id, status }} />
  </QueryClientProvider>);
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(listPeriodCloses).mockResolvedValue({ items: [], total: 0 });
  vi.mocked(listMeasures).mockResolvedValue({ items: [measure], total: 1 });
  useAuthStore.setState({ userRole: 'editor', userId: fixture.requested_by });
});

it('requires an approved measurement and an AC document reference before submitting', async () => {
  vi.mocked(submitPeriodClose).mockResolvedValue(fixture);
  renderPanel();
  const date = await screen.findByLabelText('Measurement date');
  await waitFor(() => expect(date).toBeEnabled());
  const submit = screen.getByRole('button', { name: 'Submit for approval' });
  expect(submit).toBeDisabled();
  fireEvent.change(date, { target: { value: measure.id } });
  expect(submit).toBeDisabled();
  expect(screen.getByText('CPI')).toBeVisible();
  fireEvent.change(screen.getByLabelText('Actual cost reference'), { target: { value: `  ${fixture.ac_reference}  ` } });
  expect(submit).toBeEnabled();
  fireEvent.click(submit);
  await waitFor(() => expect(submitPeriodClose).toHaveBeenCalledWith(fixture.baseline_id, {
    measure_id: measure.id, ac_reference: fixture.ac_reference,
  }));
});

it('shows existing requests without offering self-approval or duplicate submissions', async () => {
  useAuthStore.setState({ userRole: 'manager' });
  vi.mocked(listPeriodCloses).mockResolvedValue({ items: [fixture], total: 1 });
  renderPanel();
  expect(await screen.findByText('Awaiting approval')).toBeVisible();
  expect(screen.getByText('Another authorized user must review your request.')).toBeVisible();
  expect(screen.getByLabelText('Measurement date')).toBeDisabled();
  expect(screen.queryByRole('button', { name: 'Approve period close' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Reject period close' })).not.toBeInTheDocument();
});

it('lets a different authorized user approve the recorded figures explicitly', async () => {
  useAuthStore.setState({ userRole: 'manager', userId: 'reviewer' });
  const closed: PeriodClose = { ...fixture, status: 'closed', approved_by: 'reviewer', approved_at: fixture.requested_at };
  vi.mocked(listPeriodCloses).mockResolvedValueOnce({ items: [fixture], total: 1 }).mockResolvedValue({ items: [closed], total: 1 });
  vi.mocked(approvePeriodClose).mockResolvedValue(closed);
  renderPanel();
  fireEvent.click(await screen.findByRole('button', { name: 'Approve period close' }));
  expect(approvePeriodClose).not.toHaveBeenCalled();
  const dialog = screen.getByRole('dialog', { name: 'Approve period close' });
  expect(within(dialog).getByText('BAC')).toBeVisible();
  fireEvent.click(within(dialog).getByRole('button', { name: 'Confirm' }));
  expect(await screen.findByText('Closed')).toBeVisible();
  expect(screen.getByText('reviewer')).toBeVisible();
  expect(approvePeriodClose).toHaveBeenCalledWith(fixture.id);
});

it('requires a rejection reason and shows the rejected outcome', async () => {
  useAuthStore.setState({ userRole: 'manager', userId: 'reviewer' });
  const rejectionReason = 'AC reconciliation missing an invoice';
  const rejected: PeriodClose = {
    ...fixture, status: 'rejected', rejected_by: 'reviewer', rejected_at: fixture.requested_at, rejection_reason: rejectionReason,
  };
  vi.mocked(listPeriodCloses).mockResolvedValueOnce({ items: [fixture], total: 1 }).mockResolvedValue({ items: [rejected], total: 1 });
  vi.mocked(rejectPeriodClose).mockResolvedValue(rejected);
  renderPanel();
  fireEvent.click(await screen.findByRole('button', { name: 'Reject period close' }));
  const dialog = screen.getByRole('dialog', { name: 'Reject period close' });
  const confirm = within(dialog).getByRole('button', { name: 'Confirm' });
  expect(confirm).toBeDisabled();
  fireEvent.change(within(dialog).getByLabelText('Rejection reason'), { target: { value: ` ${rejectionReason} ` } });
  fireEvent.click(confirm);
  expect(await screen.findByText('Rejected')).toBeVisible();
  expect(screen.getByText(rejectionReason)).toBeVisible();
  expect(rejectPeriodClose).toHaveBeenCalledWith(fixture.id, rejectionReason);
});

it('does not offer submission against a draft baseline', async () => {
  renderPanel('draft');
  expect(await screen.findByText('Approve this baseline before submitting a period close.')).toBeVisible();
  expect(screen.queryByRole('button', { name: 'Submit for approval' })).not.toBeInTheDocument();
});

it('reaches measurements beyond the first page and excludes future or invalid entries', async () => {
  vi.mocked(listMeasures)
    .mockResolvedValueOnce({ items: [{ ...measure, id: 'invalid', validation_status: 'errors' }], total: 51 })
    .mockResolvedValueOnce({ items: [measure, { ...measure, id: 'future', data_date: '2099-01-01' }], total: 51 });
  renderPanel();
  const page = await screen.findByRole('button', { name: 'Next measurements' });
  expect(screen.getByLabelText('Measurement date')).toBeDisabled();
  fireEvent.click(page);
  expect(await screen.findByRole('option', { name: measure.data_date })).toBeVisible();
  expect(screen.queryByRole('option', { name: '2099-01-01' })).not.toBeInTheDocument();
  expect(listMeasures).toHaveBeenLastCalledWith({ baselineId: fixture.baseline_id, limit: 50, offset: 50 });
});

it('loads an older close record after the first 100', async () => {
  const older = { ...fixture, id: 'older-request', data_date: '2026-10-31' };
  const firstPage = Array.from({ length: 100 }, (_, index) => ({ ...fixture, id: `request-${index}` }));
  vi.mocked(listPeriodCloses)
    .mockResolvedValueOnce({ items: firstPage, total: 101 })
    .mockResolvedValueOnce({ items: [older], total: 101 });
  useAuthStore.setState({ userRole: 'viewer' });
  renderPanel();
  fireEvent.click(await screen.findByRole('button', { name: 'Load earlier period closes' }));
  expect(await screen.findByRole('heading', { name: older.data_date })).toBeVisible();
  expect(listPeriodCloses).toHaveBeenLastCalledWith(fixture.baseline_id, { limit: 100, offset: 100 });
});
