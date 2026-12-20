import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { EvmConfigDialog } from './EvmConfigDialog';
import { evmConfigApi, type EvmConfigPreview, type EvmConfiguration } from './evmConfigApi';

vi.mock('./evmConfigApi', async (importOriginal) => ({
  ...await importOriginal<typeof import('./evmConfigApi')>(),
  evmConfigApi: { get: vi.fn(), change: vi.fn() },
}));

const config: EvmConfiguration = {
  project_method: 'linear',
  activities: [],
  templates: [],
  history: [{ id: 'prior-change', created_at: '2026-07-01T00:00:00Z', kind: 'rule', changed_count: 1, undone: false,
    action: { kind: 'rule', activity_type: 'task', method: 'zero_hundred', work_package_value_id: 'equipment-package' } }],
  code_values: [{ id: 'equipment-package', dictionary_id: 'work-packages', dictionary_name: 'Work packages', label: 'Equipment' }],
};

const metrics = { planned_value: 100, earned_value: 60, actual_cost: 50, spi: 0.6, cpi: 1.2 };
const preview: EvmConfigPreview = {
  preview_token: 'test-preview-token',
  matched_count: 1,
  changed_count: 1,
  rows: [{ id: 'delivery', name: 'Equipment delivery', before: 'linear', after: 'zero_hundred' }],
  before: metrics,
  after: { ...metrics, planned_value: 0, earned_value: 0, spi: null, cpi: 0 },
  warnings: [],
  applied: false,
};

function renderDialog() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onClose = vi.fn();
  render(<QueryClientProvider client={client}>
    <EvmConfigDialog scheduleId="schedule" onClose={onClose} asOfDate="2026-07-01" />
  </QueryClientProvider>);
  return { onClose };
}

describe('EVM configuration dialog', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(evmConfigApi.get).mockResolvedValue(config);
  });

  it('proposes a Work Package rule, invalidates a stale preview on edits, and applies the latest token', async () => {
    vi.mocked(evmConfigApi.change)
      .mockResolvedValueOnce(preview)
      .mockResolvedValueOnce({ ...preview, preview_token: 'replacement-token' })
      .mockResolvedValueOnce({ ...preview, applied: true });
    const { onClose } = renderDialog();
    fireEvent.change(await screen.findByLabelText('Change type'), { target: { value: 'rule' } });
    const previewButton = () => screen.getByRole('button', { name: 'Preview impact' });
    expect(previewButton()).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Work package code'), { target: { value: 'equipment-package' } });
    fireEvent.change(screen.getByLabelText('EVM method'), { target: { value: 'zero_hundred' } });
    fireEvent.click(previewButton());
    expect(await screen.findByText('Equipment delivery')).toBeVisible();
    expect(within(screen.getByRole('row', { name: /SPI/ })).getByText('—')).toBeVisible();
    expect(vi.mocked(evmConfigApi.change).mock.calls[0]?.[1]).toEqual({
      action: { kind: 'rule', work_package_value_id: 'equipment-package', method: 'zero_hundred' },
      as_of_date: '2026-07-01',
    });

    fireEvent.change(screen.getByLabelText('Activity type'), { target: { value: 'task' } });
    expect(screen.queryByRole('button', { name: 'Apply' })).not.toBeInTheDocument();
    fireEvent.click(previewButton());
    fireEvent.click(await screen.findByRole('button', { name: 'Apply' }));
    await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
    expect(vi.mocked(evmConfigApi.change).mock.calls[2]?.[1]).toEqual({
      action: { kind: 'rule', work_package_value_id: 'equipment-package', activity_type: 'task', method: 'zero_hundred' },
      as_of_date: '2026-07-01', preview_token: 'replacement-token',
    });
  });

  it('opens an undo preview from history before sending an apply token', async () => {
    vi.mocked(evmConfigApi.change).mockResolvedValue(preview);
    renderDialog();
    fireEvent.click(await screen.findByRole('button', { name: 'Change history' }));
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    fireEvent.click(screen.getByRole('button', { name: 'Preview impact' }));
    expect(await screen.findByText('Equipment delivery')).toBeVisible();
    expect(evmConfigApi.change).toHaveBeenCalledWith('schedule', {
      action: { kind: 'undo', change_id: 'prior-change' }, as_of_date: '2026-07-01',
    });
  });

  it('opens a previous IF–THEN rule with its choices and waits for preview', async () => {
    renderDialog();
    fireEvent.click(await screen.findByRole('button', { name: 'Change history' }));
    fireEvent.click(screen.getByRole('button', { name: 'Reuse rule' }));
    expect(screen.getByLabelText('Change type')).toHaveValue('rule');
    expect(screen.getByLabelText('Activity type')).toHaveValue('task');
    expect(screen.getByLabelText('Work package code')).toHaveValue('equipment-package');
    expect(screen.getByLabelText('EVM method')).toHaveValue('zero_hundred');
    expect(evmConfigApi.change).not.toHaveBeenCalled();
  });
});
