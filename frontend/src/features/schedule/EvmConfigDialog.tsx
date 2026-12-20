import { cloneElement, useId, useState, type ReactElement } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Plus, Trash2 } from 'lucide-react';
import { Badge, Button, RecoveryCard } from '@/shared/ui';
import { WideModal } from '@/shared/ui/WideModal';
import { getErrorMessage } from '@/shared/lib/api';
import { formatCurrency } from '@/shared/lib/money';
import { useToastStore } from '@/stores/useToastStore';
import { formatIndex } from './evm';
import type { EvmMethod } from './api';
import {
  EVM_METHODS, evmConfigApi, evmConfigKey, type EvmActionKind, type EvmConfigAction,
  type EvmConfigPreview, type EvmConfiguration, type EvmPreviewMetrics, type EvmTemplateStep,
} from './evmConfigApi';

export function useEvmMethodLabel() {
  const { t } = useTranslation();
  const labels: Record<EvmMethod, string> = {
    linear: t('schedule.evm_linear', { defaultValue: 'Linear' }),
    milestone: t('schedule.evm_config.weighted_milestone', { defaultValue: 'Weighted milestone' }),
    zero_hundred: '0-100',
  };
  return (method: EvmMethod) => labels[method];
}

interface Props {
  scheduleId: string;
  onClose: () => void;
  initialAction?: EvmConfigAction;
  selectedIds?: string[];
  asOfDate?: string;
  currency?: string;
}

function localDate() {
  const now = new Date();
  const day = now.getDate().toString().padStart(2, '0');
  const month = (now.getMonth() + 1).toString().padStart(2, '0');
  return `${now.getFullYear()}-${month}-${day}`;
}

function Field({ label, children }: { label: string; children: ReactElement<{ id?: string }> }) {
  const id = useId();
  return (
    <div className="grid content-start gap-1 text-sm font-medium text-content-secondary">
      <label htmlFor={id}>{label}</label>
      {cloneElement(children, { id })}
    </div>
  );
}

export function EvmConfigDialog({ scheduleId, onClose, initialAction, selectedIds = [], asOfDate, currency }: Props) {
  const { t, i18n } = useTranslation();
  const methodLabel = useEvmMethodLabel();
  const cache = useQueryClient();
  const addToast = useToastStore((s) => s.addToast);
  const config = useQuery({ queryKey: evmConfigKey(scheduleId), queryFn: () => evmConfigApi.get(scheduleId) });
  const [view, setView] = useState<'configure' | 'history'>(initialAction?.kind === 'undo' ? 'history' : 'configure');
  const [action, setAction] = useState<EvmConfigAction>(initialAction ?? { kind: 'project' });
  const [dataDate, setDataDate] = useState(asOfDate || localDate);
  const [preview, setPreview] = useState<EvmConfigPreview | null>(null);
  const labels: Record<EvmActionKind | 'outline', string> = {
    project: t('schedule.evm_config.project_default', { defaultValue: 'Project default' }),
    wbs: t('schedule.evm_config.wbs_default', { defaultValue: 'WBS default' }),
    bulk: t('schedule.evm_config.bulk', { defaultValue: 'Bulk update EVM method' }),
    rule: t('schedule.evm_config.global_change', { defaultValue: 'Global change' }),
    template_save: t('schedule.evm_config.save_template', { defaultValue: 'Save milestone template' }),
    template_apply: t('schedule.evm_config.apply_template', { defaultValue: 'Apply milestone template' }),
    undo: t('schedule.evm_config.undo', { defaultValue: 'Undo' }),
    outline: t('schedule.evm_config.outline_move', { defaultValue: 'WBS move' }),
  };

  const change = useMutation({
    mutationFn: (token: string | undefined) => evmConfigApi.change(scheduleId, {
      action: request,
      as_of_date: dataDate,
      ...(token === undefined ? {} : { preview_token: token }),
    }),
    onSuccess: async (result) => {
      if (!result.applied) {
        setPreview(result);
        return;
      }
      await Promise.all([
        cache.invalidateQueries({ queryKey: ['schedule', scheduleId] }),
        cache.invalidateQueries({ queryKey: ['gantt', scheduleId] }),
        ...(request.kind === 'template_apply' || request.kind === 'undo'
          ? [cache.invalidateQueries({ queryKey: ['schedule', 'steps'], refetchType: 'none' })]
          : []),
      ]);
      addToast({ type: 'success', title: t('schedule.evm_config.applied', { defaultValue: 'EVM configuration applied' }) });
      onClose();
    },
    onError: () => setPreview(null),
  });

  function edit(next: EvmConfigAction) {
    change.reset();
    setPreview(null);
    setAction(next);
  }

  function selectKind(kind: EvmActionKind) {
    edit({
      kind,
      ...((kind === 'bulk' || kind === 'template_apply') ? { activity_ids: selectedIds } : {}),
      ...(kind === 'template_save' ? { steps: [{ name: '', weight: '', offset_days: 0 }] } : {}),
    });
  }

  const wbs = config.data?.activities.find((item) => item.id === action.wbs_id);
  const defaultMethod = action.kind === 'project' ? config.data?.project_method ?? 'linear' : action.kind === 'wbs' ? wbs?.wbs_method ?? null : 'linear';
  const method = action.method === undefined ? defaultMethod : action.method;
  const methodAction = action.kind === 'project' || action.kind === 'wbs' || action.kind === 'bulk' || action.kind === 'rule';
  const request = methodAction ? { ...action, method } : action;
  const valid = !!config.data && !!dataDate && canPreview(request);
  const history = config.data?.history ?? [];

  return (
    <WideModal
      open
      title={t('schedule.evm_config.title', { defaultValue: 'EVM configuration' })}
      size="xl"
      busy={change.isPending}
      onClose={onClose}
      footer={(
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={change.isPending}>{t('common.close', { defaultValue: 'Close' })}</Button>
          {(view === 'configure' || action.kind === 'undo') && (
            <Button loading={change.isPending} disabled={!valid} onClick={() => change.mutate(preview?.preview_token)}>
              {preview ? t('common.apply', { defaultValue: 'Apply' }) : t('schedule.evm_config.preview', { defaultValue: 'Preview impact' })}
            </Button>
          )}
        </div>
      )}
    >
      {config.isError && <RecoveryCard error={config.error} onRetry={() => config.refetch()} />}
      {config.isPending && <p role="status">{t('common.loading', { defaultValue: 'Loading...' })}</p>}
      {config.data && (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2 border-b border-border-light pb-3">
            <Button size="sm" variant={view === 'configure' ? 'primary' : 'secondary'} disabled={change.isPending} aria-pressed={view === 'configure'} onClick={() => {
              if (view === 'configure') return;
              setView('configure');
              selectKind('project');
            }}>{t('schedule.evm_config.configure', { defaultValue: 'Configure' })}</Button>
            <Button size="sm" variant={view === 'history' ? 'primary' : 'secondary'} disabled={change.isPending} aria-pressed={view === 'history'} onClick={() => {
              if (view === 'history') return;
              setView('history');
              selectKind('project');
            }}>{t('schedule.evm_config.history', { defaultValue: 'Change history' })}</Button>
          </div>
          <fieldset disabled={change.isPending} className="space-y-4">
            {view === 'configure' ? (
              <>
                <div className="grid items-start gap-3 sm:grid-cols-2">
                  <Field label={t('schedule.evm_config.action', { defaultValue: 'Change type' })}>
                    <select className="oe-input" value={action.kind} onChange={(event) => selectKind(event.target.value as EvmActionKind)}>
                      {(['project', 'wbs', 'bulk', 'template_save', 'template_apply', 'rule'] satisfies EvmActionKind[]).map((kind) => (
                        <option key={kind} value={kind}>{labels[kind]}</option>
                      ))}
                    </select>
                  </Field>
                  <Field label={t('schedule.data_date', { defaultValue: 'Data date' })}>
                    <input className="oe-input" type="date" value={dataDate} onChange={(event) => {
                      setDataDate(event.target.value);
                      edit(action);
                    }} />
                  </Field>
                </div>
                <div className="grid gap-3 sm:grid-cols-2">
                  {(action.kind === 'wbs' || action.kind === 'rule') && (
                    <WbsField config={config.data} value={action.wbs_id} onChange={(wbs_id) => edit({ ...action, wbs_id, method: action.kind === 'wbs' ? undefined : action.method })} />
                  )}
                  {methodAction && (
                    <Field label={t('schedule.evm_measurement_method', { defaultValue: 'EVM method' })}>
                      <select className="oe-input" value={method ?? ''} onChange={(event) => edit({ ...action, method: (event.target.value || null) as EvmMethod | null })}>
                        {(action.kind === 'wbs' || action.kind === 'bulk' || action.kind === 'rule') && (
                          <option value="">{t('schedule.evm_config.reset_inherited', { defaultValue: 'Reset to inherited' })}</option>
                        )}
                        {EVM_METHODS.map((item) => <option key={item} value={item}>{methodLabel(item)}</option>)}
                      </select>
                    </Field>
                  )}
                  {action.kind === 'rule' && <RuleFields action={action} config={config.data} edit={edit} />}
                  {action.kind === 'template_save' && (
                    <Field label={t('schedule.evm_config.template_name', { defaultValue: 'Template name' })}>
                      <input className="oe-input" maxLength={255} value={action.template_name ?? ''} onChange={(event) => edit({ ...action, template_name: event.target.value })} />
                    </Field>
                  )}
                  {action.kind === 'template_apply' && (
                    <Field label={t('schedule.evm_config.template', { defaultValue: 'Milestone template' })}>
                      <select className="oe-input" value={action.template_id ?? ''} onChange={(event) => edit({ ...action, template_id: event.target.value || undefined })}>
                        <option value="">{t('schedule.evm_config.choose_template', { defaultValue: 'Choose a template' })}</option>
                        {config.data.templates.map((template) => <option key={template.id} value={template.id}>{template.name}</option>)}
                      </select>
                    </Field>
                  )}
                </div>
                {action.kind === 'template_save' && <TemplateSteps steps={action.steps ?? []} onChange={(steps) => edit({ ...action, steps })} />}
                {(action.kind === 'bulk' || action.kind === 'template_apply') && (
                  <p className="text-sm text-content-secondary">
                    {action.activity_ids?.length ? t('schedule.evm_config.selected', { defaultValue: '{{count}} selected', count: action.activity_ids.length })
                      : t('schedule.evm_config.select_in_table', { defaultValue: 'Select activities in Schedule Table to use this change.' })}
                  </p>
                )}
              </>
            ) : (
              <div className="space-y-3">
                {!history.length && <p className="text-sm text-content-secondary">{t('schedule.evm_config.no_history', { defaultValue: 'No EVM changes recorded.' })}</p>}
                {history.map((item) => {
                  const reusable = item.action?.kind === 'rule' ? item.action : undefined;
                  return <div key={item.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border-light px-3 py-2">
                    <div>
                      <div className="text-sm font-medium">{labels[item.kind]}</div>
                      <div className="text-xs text-content-secondary">
                        {new Date(item.created_at).toLocaleString(i18n.language)} {'·'} {t('schedule.evm_config.changed', { defaultValue: '{{count}} activities changed', count: item.changed_count })}
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {reusable && (
                        <Button size="sm" variant="secondary" onClick={() => {
                          setView('configure');
                          edit(reusable);
                        }}>{t('schedule.evm_config.reuse_rule', { defaultValue: 'Reuse rule' })}</Button>
                      )}
                      {item.kind === 'outline' ? <Badge variant="neutral">{t('schedule.evm_config.reverse_outline', { defaultValue: 'Reverse in WBS outline' })}</Badge>
                        : item.kind !== 'undo' && item.undone ? <Badge variant="neutral">{t('schedule.evm_config.undone', { defaultValue: 'Undone' })}</Badge>
                          : (item.can_undo ?? item.kind !== 'undo') && (
                        <Button size="sm" variant="secondary" aria-pressed={action.change_id === item.id} onClick={() => edit({ kind: 'undo', change_id: item.id })}>{labels.undo}</Button>
                      )}
                    </div>
                  </div>;
                })}
                {action.kind === 'undo' && (
                  <Field label={t('schedule.data_date', { defaultValue: 'Data date' })}>
                    <input className="oe-input max-w-xs" type="date" value={dataDate} onChange={(event) => {
                      setDataDate(event.target.value);
                      edit(action);
                    }} />
                  </Field>
                )}
              </div>
            )}
          </fieldset>
          {change.isError && <p role="alert" className="text-sm text-semantic-error">{getErrorMessage(change.error)}</p>}
          {preview && <PreviewImpact preview={preview} currency={currency} />}
        </div>
      )}
    </WideModal>
  );
}

function canPreview(action: EvmConfigAction): boolean {
  switch (action.kind) {
    case 'bulk': return Boolean(action.activity_ids?.length);
    case 'project': return true;
    case 'wbs': return Boolean(action.wbs_id);
    case 'rule': return Boolean(action.wbs_id || action.activity_code?.trim() || action.activity_type || action.code_value_id || action.work_package_value_id);
    case 'template_save': return Boolean(action.template_name?.trim() && action.steps?.length && action.steps.every((step) => step.name.trim() && Number(step.weight) > 0 && Number.isInteger(step.offset_days) && step.offset_days >= 0));
    case 'template_apply': return Boolean(action.template_id && action.activity_ids?.length);
    case 'undo': return Boolean(action.change_id);
  }
}

function WbsField({ config, value, onChange }: { config: EvmConfiguration; value?: string; onChange: (id?: string) => void }) {
  const { t } = useTranslation();
  return (
    <Field label={t('schedule.wbs_code', { defaultValue: 'WBS' })}>
      <select className="oe-input" value={value ?? ''} onChange={(event) => onChange(event.target.value || undefined)}>
        <option value="">{t('schedule.evm_config.choose_wbs', { defaultValue: 'Choose a WBS section' })}</option>
        {config.activities.filter((activity) => activity.activity_type === 'summary').map((activity) => (
          <option key={activity.id} value={activity.id}>{activity.wbs_code} {activity.name}</option>
        ))}
      </select>
    </Field>
  );
}

function RuleFields({ action, config, edit }: { action: EvmConfigAction; config: EvmConfiguration; edit: (value: EvmConfigAction) => void }) {
  const { t } = useTranslation();
  const all = t('common.all', { defaultValue: 'All' });
  const labels = {
    task: t('schedule.task', { defaultValue: 'Task' }),
    milestone: t('schedule.milestone', { defaultValue: 'Milestone' }),
  };
  return (
    <>
      <Field label={t('schedule.evm_config.activity_code', { defaultValue: 'Activity ID code' })}>
        <input className="oe-input" maxLength={50} value={action.activity_code ?? ''} onChange={(event) => edit({ ...action, activity_code: event.target.value || undefined })} />
      </Field>
      <Field label={t('schedule.activity_type', { defaultValue: 'Activity type' })}>
        <select className="oe-input" value={action.activity_type ?? ''} onChange={(event) => edit({ ...action, activity_type: event.target.value || undefined })}>
          <option value="">{all}</option>
          {Object.entries(labels).map(([type, label]) => <option key={type} value={type}>{label}</option>)}
        </select>
      </Field>
      {(['code_value_id', 'work_package_value_id'] as const).map((field) => (
        <Field key={field} label={field === 'work_package_value_id'
          ? t('schedule.evm_config.work_package', { defaultValue: 'Work package code' })
          : t('schedule.evm_config.assigned_code', { defaultValue: 'Assigned activity code' })}>
          <select className="oe-input" value={action[field] ?? ''} onChange={(event) => edit({ ...action, [field]: event.target.value || undefined })}>
            <option value="">{all}</option>
            {config.code_values.map((value) => <option key={value.id} value={value.id}>{value.dictionary_name} / {value.label}</option>)}
          </select>
        </Field>
      ))}
      <p className="text-sm text-content-secondary sm:col-span-2">
        {t('schedule.evm_config.rule_help', { defaultValue: 'Activities must match every condition. Select a Schedule Codes value used to group work packages.' })}
      </p>
    </>
  );
}

function TemplateSteps({ steps, onChange }: { steps: EvmTemplateStep[]; onChange: (steps: EvmTemplateStep[]) => void }) {
  const { t } = useTranslation();
  function edit(index: number, update: Partial<EvmTemplateStep>) {
    onChange(steps.map((step, i) => i === index ? { ...step, ...update } : step));
  }
  return (
    <section className="space-y-3">
      <p className="text-sm text-content-secondary">{t('schedule.evm_config.step_help', { defaultValue: 'Offsets are calendar days after the planned activity start. Enter a positive relative weight for each milestone.' })}</p>
      {steps.map((step, index) => (
        <div key={index} className="grid grid-cols-[minmax(7rem,2fr)_1fr_1fr_auto] items-end gap-2">
          <Field label={t('schedule.evm_config.step_name', { defaultValue: 'Milestone name' })}>
            <input className="oe-input min-w-0" maxLength={255} value={step.name} onChange={(event) => edit(index, { name: event.target.value })} />
          </Field>
          <Field label={t('schedule.evm_config.step_weight', { defaultValue: 'Weight' })}>
            <input className="oe-input min-w-0" type="number" min="0.0001" step="0.0001" value={step.weight} onChange={(event) => edit(index, { weight: event.target.value })} />
          </Field>
          <Field label={t('schedule.evm_config.step_offset', { defaultValue: 'Offset days' })}>
            <input className="oe-input min-w-0" type="number" min="0" step="1" value={step.offset_days} onChange={(event) => edit(index, { offset_days: event.target.valueAsNumber })} />
          </Field>
          <Button variant="ghost" size="sm" icon={<Trash2 size={14} />} aria-label={t('schedule.evm_config.remove_step', { defaultValue: 'Remove milestone' })} onClick={() => onChange(steps.filter((_item, i) => i !== index))} />
        </div>
      ))}
      <Button size="sm" variant="secondary" icon={<Plus size={14} />} disabled={steps.length >= 50} onClick={() => onChange([...steps, { name: '', weight: '', offset_days: 0 }])}>
        {t('schedule.evm_config.add_step', { defaultValue: 'Add milestone' })}
      </Button>
    </section>
  );
}

function PreviewImpact({ preview, currency }: { preview: EvmConfigPreview; currency?: string }) {
  const { t } = useTranslation();
  const methodLabel = useEvmMethodLabel();
  const metrics: { key: keyof EvmPreviewMetrics; label: string }[] = [
    { key: 'planned_value', label: 'PV' }, { key: 'earned_value', label: 'EV' }, { key: 'actual_cost', label: 'AC' },
    { key: 'spi', label: 'SPI' }, { key: 'cpi', label: 'CPI' },
  ];
  const value = (key: keyof EvmPreviewMetrics, metrics: EvmPreviewMetrics) => {
    const amount = metrics[key];
    if (amount == null) return '—';
    return key === 'spi' || key === 'cpi' ? formatIndex(Number(amount)) : formatCurrency(amount, currency);
  };
  return (
    <section className="space-y-3 rounded-xl border border-border-light bg-surface-secondary/40 p-3" aria-live="polite">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold">{t('schedule.evm_config.impact', { defaultValue: 'EVM impact at the selected data date' })}</h3>
        <Badge variant="neutral">{t('schedule.evm_config.matched', { defaultValue: '{{count}} matched', count: preview.matched_count })}</Badge>
        <Badge variant="neutral">{t('schedule.evm_config.changed', { defaultValue: '{{count}} activities changed', count: preview.changed_count })}</Badge>
      </div>
      <div className="overflow-x-auto">
        <table className="oe-table-compact tabular-nums">
          <thead><tr>
            <th scope="col">{t('schedule.evm_config.indicator', { defaultValue: 'Indicator' })}</th>
            <th scope="col">{t('schedule.evm_config.before', { defaultValue: 'Before' })}</th>
            <th scope="col">{t('schedule.evm_config.after', { defaultValue: 'After' })}</th>
          </tr></thead>
          <tbody>{metrics.map(({ key, label }) => <tr key={key}>
            <th scope="row">{label}</th><td>{value(key, preview.before)}</td><td>{value(key, preview.after)}</td>
          </tr>)}</tbody>
        </table>
      </div>
      {preview.warnings.length > 0 && <ul className="list-disc space-y-1 pl-5 text-sm text-content-secondary">{preview.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
      {preview.rows.length > 0 && (
        <div className="max-h-52 overflow-auto">
          <table className="oe-table-compact">
            <thead><tr>
              <th scope="col">{t('schedule.activity_name', { defaultValue: 'Activity' })}</th>
              <th scope="col">{t('schedule.evm_config.before', { defaultValue: 'Before' })}</th>
              <th scope="col">{t('schedule.evm_config.after', { defaultValue: 'After' })}</th>
            </tr></thead>
            <tbody>{preview.rows.map((row) => <tr key={row.id}>
              <th scope="row">{row.name}</th><td>{methodLabel(row.before)}</td><td>{methodLabel(row.after)}</td>
            </tr>)}</tbody>
          </table>
        </div>
      )}
    </section>
  );
}
