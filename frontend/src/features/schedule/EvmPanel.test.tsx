import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import { EvmPanel } from './EvmPanel';
import { scheduleApi } from './api';

vi.mock('./api', () => ({
  scheduleApi: {
    getEvmSummary: vi.fn(),
    getEvmCurve: vi.fn(),
  },
}));

it('refreshes the summary and curve for the reporting date and restores the default on clear', async () => {
  const scheduleId = crypto.randomUUID();
  const defaultDate = '2026-02-21';
  const selectedDate = '2026-02-15';
  vi.mocked(scheduleApi.getEvmSummary).mockImplementation(async (_scheduleId, date) => ({
    as_of_date: date ?? defaultDate,
    has_cost_data: true,
    planned_value: '1000',
    earned_value: date === selectedDate ? '180' : '580',
    actual_cost: '180',
    budget_at_completion: '1000',
    schedule_variance: '0',
    cost_variance: '0',
    spi: 1,
    cpi: 1,
    estimate_at_completion: null,
    estimate_to_complete: null,
    variance_at_completion: null,
  } as Awaited<ReturnType<typeof scheduleApi.getEvmSummary>>));
  vi.mocked(scheduleApi.getEvmCurve).mockResolvedValue({ s_curve_data: [], currency: 'USD' });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={queryClient}>
      <EvmPanel scheduleId={scheduleId} />
    </QueryClientProvider>,
  );
  try {
    await waitFor(() => expect(scheduleApi.getEvmCurve).toHaveBeenCalledWith(scheduleId, defaultDate));
    const date = screen.getByLabelText(/data date|schedule\.data_date/i);
    fireEvent.change(date, { target: { value: selectedDate } });
    await waitFor(() => expect(scheduleApi.getEvmSummary).toHaveBeenLastCalledWith(scheduleId, selectedDate));
    await waitFor(() => expect(scheduleApi.getEvmCurve).toHaveBeenLastCalledWith(scheduleId, selectedDate));
    fireEvent.change(date, { target: { value: '' } });
    await waitFor(() => expect(scheduleApi.getEvmSummary).toHaveBeenLastCalledWith(scheduleId, undefined));
    await waitFor(() => expect(scheduleApi.getEvmCurve).toHaveBeenLastCalledWith(scheduleId, defaultDate));
  } finally {
    view.unmount();
    queryClient.clear();
  }
});
