import { useId, useState, type FormEvent } from 'react';
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Badge } from '@/shared/ui/Badge';
import { Button } from '@/shared/ui/Button';
import { WideModal } from '@/shared/ui/WideModal';
import { getErrorMessage } from '@/shared/lib/api';
import { fmtFixed } from '@/shared/lib/formatters';
import { formatCurrency } from '@/shared/lib/money';
import { useHasPermission } from '@/shared/lib/permissionGates';
import { useAuthStore } from '@/stores/useAuthStore';
import {
  approvePeriodClose, listMeasures, listPeriodCloses, rejectPeriodClose, submitPeriodClose,
  type Baseline, type PeriodClose,
} from './api';

const STATUS_TONE = { submitted: 'warning', closed: 'success', rejected: 'error' } as const;
const ELIGIBLE_VALIDATION = new Set(['passed', 'warnings', 'info']);
const MAX_AC_REFERENCE_LENGTH = 500;
const MAX_REJECTION_REASON_LENGTH = 1000;
const MEASURE_PAGE_SIZE = 50;
const CLOSE_PAGE_SIZE = 100;
type Decision = { record: PeriodClose; action: 'approve' | 'reject' };

export function PeriodClosePanel({ baseline }: { baseline: Pick<Baseline, 'id' | 'status'> }) {
  const { t } = useTranslation();
  const cache = useQueryClient();
  const userId = useAuthStore((state) => state.userId);
  const canSubmit = useHasPermission('full_evm.create');
  const canReview = useHasPermission('full_evm.approve');
  const formId = useId();
  const [measureOffset, setMeasureOffset] = useState(0);
  const [measureId, setMeasureId] = useState('');
  const [reference, setReference] = useState('');
  const [decision, setDecision] = useState<Decision | null>(null);
  const [reason, setReason] = useState('');
  const queryKey = ['full-evm', 'period-closes', baseline.id];
  const query = useInfiniteQuery({
    queryKey,
    initialPageParam: 0,
    queryFn: ({ pageParam }) => listPeriodCloses(baseline.id, { limit: CLOSE_PAGE_SIZE, offset: pageParam }),
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((total, page) => total + page.items.length, 0);
      return last.items.length && loaded < last.total ? loaded : undefined;
    },
  });
  const measures = useQuery({
    queryKey: ['full-evm', 'measures', baseline.id, 'period-close', measureOffset],
    queryFn: () => listMeasures({ baselineId: baseline.id, limit: MEASURE_PAGE_SIZE, offset: measureOffset }),
    enabled: baseline.status === 'approved' && canSubmit,
  });

  const submit = useMutation({
    mutationFn: (body: { measure_id: string; ac_reference: string }) => submitPeriodClose(baseline.id, body),
    onSuccess: async () => {
      setMeasureId('');
      setReference('');
      await cache.invalidateQueries({ queryKey });
    },
  });
  const review = useMutation({
    mutationFn: ({ record, action }: Decision) => action === 'approve'
      ? approvePeriodClose(record.id)
      : rejectPeriodClose(record.id, reason.trim()),
    onSuccess: async () => {
      setDecision(null);
      await cache.invalidateQueries({ queryKey });
    },
  });

  const records = query.data?.pages.flatMap((page) => page.items) ?? [];
  const reservedDates = new Set(records.filter((record) => record.status !== 'rejected').map((record) => record.data_date));
  const today = new Date().toISOString().slice(0, 10);
  const eligible = (measures.data?.items ?? []).filter((measure) => !reservedDates.has(measure.data_date)
    && measure.data_date <= today && ELIGIBLE_VALIDATION.has(measure.validation_status));
  const chosen = eligible.find((measure) => measure.id === measureId);
  const formReady = !!chosen && !!reference.trim() && query.isSuccess && measures.isSuccess;
  const reviewRecord = records.find((record) => record.id === decision?.record.id);
  const allowReview = canReview && !!userId && !!reviewRecord && reviewRecord.status === 'submitted'
    && reviewRecord.requested_by !== userId && (decision?.action === 'reject' || baseline.status === 'approved');
  const statusLabels: Record<PeriodClose['status'], string> = {
    submitted: t('full_evm.period_close.submitted', { defaultValue: 'Awaiting approval' }),
    closed: t('full_evm.period_close.closed', { defaultValue: 'Closed' }),
    rejected: t('full_evm.period_close.rejected', { defaultValue: 'Rejected' }),
  };

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!canSubmit || baseline.status !== 'approved' || !formReady || submit.isPending || !chosen) return;
    submit.mutate({ measure_id: chosen.id, ac_reference: reference.trim() });
  }

  function startReview(record: PeriodClose, action: Decision['action']) {
    review.reset();
    setReason('');
    setDecision({ record, action });
  }

  function changeMeasurePage(offset: number) {
    setMeasureId('');
    setMeasureOffset(offset);
  }

  return (
    <section aria-labelledby={`${formId}-heading`} className="space-y-4">
      <div>
        <h4 id={`${formId}-heading`} className="text-sm font-semibold text-content-primary">
          {t('full_evm.period_close.title', { defaultValue: 'EVM period close' })}
        </h4>
        <p className="mt-1 text-xs text-content-secondary">
          {t('full_evm.period_close.help', { defaultValue: 'Select a measurement from an approved baseline and record the finance evidence for actual cost. A second person approves the frozen period figures.' })}
        </p>
      </div>
      {query.isError && <LoadError error={query.error} onRetry={() => void query.refetch()} />}
      {query.isPending && <p role="status" className="text-sm text-content-tertiary">{t('common.loading', { defaultValue: 'Loading...' })}</p>}
      {baseline.status !== 'approved' && <p className="rounded-md bg-surface-secondary p-3 text-sm text-content-secondary">
        {t('full_evm.period_close.approved_required', { defaultValue: 'Approve this baseline before submitting a period close.' })}
      </p>}
      {baseline.status === 'approved' && canSubmit && query.isSuccess && (
        <form className="grid items-start gap-3 rounded-lg border border-border bg-surface-secondary/40 p-3 sm:grid-cols-2" onSubmit={handleSubmit}>
          <div>
            <label htmlFor={`${formId}-measure`} className="text-xs text-content-secondary">
              {t('full_evm.period_close.measurement', { defaultValue: 'Measurement date' })}
            </label>
            <select
              id={`${formId}-measure`}
              className="mt-1 w-full oe-input"
              value={chosen?.id ?? ''}
              required
              disabled={submit.isPending || !eligible.length || !measures.isSuccess}
              onChange={(event) => setMeasureId(event.target.value)}
            >
              <option value="">{t('full_evm.period_close.choose', { defaultValue: 'Choose a measurement' })}</option>
              {eligible.map((measure) => <option key={measure.id} value={measure.id}>{measure.data_date}</option>)}
            </select>
            {(measureOffset > 0 || (measures.data?.total ?? 0) > MEASURE_PAGE_SIZE) && (
              <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-content-secondary">
                <Button size="sm" variant="ghost" disabled={measureOffset === 0 || submit.isPending} onClick={() => changeMeasurePage(measureOffset - MEASURE_PAGE_SIZE)}>
                  {t('full_evm.period_close.previous_measurements', { defaultValue: 'Previous measurements' })}
                </Button>
                <Button size="sm" variant="ghost" disabled={submit.isPending || !measures.data || measureOffset + MEASURE_PAGE_SIZE >= measures.data.total} onClick={() => changeMeasurePage(measureOffset + MEASURE_PAGE_SIZE)}>
                  {t('full_evm.period_close.next_measurements', { defaultValue: 'Next measurements' })}
                </Button>
              </div>
            )}
          </div>
          <div>
            <label htmlFor={`${formId}-reference`} className="text-xs text-content-secondary">
              {t('full_evm.period_close.ac_reference', { defaultValue: 'Actual cost reference' })}
            </label>
            <input
              id={`${formId}-reference`}
              className="mt-1 w-full oe-input"
              aria-describedby={`${formId}-reference-help`}
              required
              maxLength={MAX_AC_REFERENCE_LENGTH}
              disabled={submit.isPending}
              value={reference}
              onChange={(event) => setReference(event.target.value)}
            />
            <p id={`${formId}-reference-help`} className="mt-1 text-xs text-content-tertiary">
              {t('full_evm.period_close.reference_help', { defaultValue: 'Enter the ledger export, cost statement or reconciliation reference that supports AC at this date.' })}
            </p>
          </div>
          {measures.isError && <div className="sm:col-span-2"><LoadError error={measures.error} onRetry={() => void measures.refetch()} /></div>}
          {measures.isPending && <p role="status" className="text-xs text-content-tertiary sm:col-span-2">{t('common.loading', { defaultValue: 'Loading...' })}</p>}
          {measures.isSuccess && !eligible.length && <p className="text-xs text-content-secondary sm:col-span-2">
            {t('full_evm.period_close.no_eligible', { defaultValue: 'No measurement on this page is ready to submit. Check the validation and reporting date in Progress.' })}
          </p>}
          {chosen && <div className="sm:col-span-2"><PeriodMetrics values={chosen} /></div>}
          {submit.isError && <p role="alert" className="text-xs text-semantic-error sm:col-span-2">{getErrorMessage(submit.error)}</p>}
          <div className="flex justify-end sm:col-span-2">
            <Button type="submit" size="sm" disabled={!formReady} loading={submit.isPending}>
              {t('full_evm.period_close.submit', { defaultValue: 'Submit for approval' })}
            </Button>
          </div>
        </form>
      )}
      {query.isSuccess && !records.length && <p className="text-sm text-content-secondary">
        {t('full_evm.period_close.empty', { defaultValue: 'No period closes recorded for this baseline.' })}
      </p>}
      {records.length > 0 && <ul className="space-y-3">
        {records.map((record) => <li key={record.id} className="space-y-3 rounded-lg border border-border bg-surface-primary p-3">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h5 className="font-medium text-content-primary"><time dateTime={record.data_date}>{record.data_date}</time></h5>
              <p className="mt-1 text-xs text-content-secondary">{record.baseline_name}</p>
            </div>
            <Badge variant={STATUS_TONE[record.status]} size="sm">{statusLabels[record.status]}</Badge>
          </div>
          <PeriodMetrics values={record} />
          <dl className="grid gap-2 sm:grid-cols-2">
            <Detail label={t('full_evm.period_close.source', { defaultValue: 'Measurement source' })} value={record.source} />
            <Detail label={t('full_evm.period_close.ac_reference', { defaultValue: 'Actual cost reference' })} value={record.ac_reference} />
            <AuditDetail label={t('full_evm.period_close.requested_by', { defaultValue: 'Submitted by' })} actor={record.requested_by} at={record.requested_at} />
            {record.approved_by && <AuditDetail label={t('full_evm.period_close.approved_by', { defaultValue: 'Approved by' })} actor={record.approved_by} at={record.approved_at} />}
            {record.rejected_by && <AuditDetail label={t('full_evm.period_close.rejected_by', { defaultValue: 'Rejected by' })} actor={record.rejected_by} at={record.rejected_at} />}
            {record.rejection_reason && <Detail label={t('full_evm.period_close.reason', { defaultValue: 'Rejection reason' })} value={record.rejection_reason} />}
          </dl>
          {record.status === 'submitted' && record.requested_by === userId && <p className="text-xs text-content-secondary">
            {t('full_evm.period_close.second_reviewer', { defaultValue: 'Another authorized user must review your request.' })}
          </p>}
          {record.status === 'submitted' && canReview && userId && record.requested_by !== userId && (
            <div className="flex flex-wrap justify-end gap-2">
              {baseline.status !== 'approved' && <p className="me-auto self-center text-xs text-content-secondary">
                {t('full_evm.period_close.superseded_review', { defaultValue: 'Reject this request and submit it under the current approved baseline.' })}
              </p>}
              <Button variant="secondary" size="sm" onClick={() => startReview(record, 'reject')}>
                {t('full_evm.period_close.reject', { defaultValue: 'Reject period close' })}
              </Button>
              {baseline.status === 'approved' && <Button size="sm" onClick={() => startReview(record, 'approve')}>
                {t('full_evm.period_close.approve', { defaultValue: 'Approve period close' })}
              </Button>}
            </div>
          )}
        </li>)}
      </ul>}
      {query.hasNextPage && <Button variant="secondary" size="sm" loading={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
        {t('full_evm.period_close.more_history', { defaultValue: 'Load earlier period closes' })}
      </Button>}
      {decision && (
        <WideModal
          open
          size="sm"
          busy={review.isPending}
          onClose={() => setDecision(null)}
          title={decision.action === 'approve'
            ? t('full_evm.period_close.approve', { defaultValue: 'Approve period close' })
            : t('full_evm.period_close.reject', { defaultValue: 'Reject period close' })}
          footer={<div className="flex justify-end gap-2">
            <Button variant="secondary" disabled={review.isPending} onClick={() => setDecision(null)}>{t('common.cancel', { defaultValue: 'Cancel' })}</Button>
            <Button
              variant={decision.action === 'reject' ? 'danger' : 'primary'}
              loading={review.isPending}
              disabled={!allowReview || (decision.action === 'reject' && !reason.trim())}
              onClick={() => review.mutate(decision)}
            >{t('common.confirm', { defaultValue: 'Confirm' })}</Button>
          </div>}
        >
          <div className="space-y-3">
            <p className="text-sm text-content-secondary">{decision.record.baseline_name} / {decision.record.data_date}</p>
            <PeriodMetrics values={decision.record} />
            {decision.action === 'approve' ? <p className="text-sm text-content-secondary">
              {t('full_evm.period_close.final_note', { defaultValue: 'Approval closes the period with these figures and locks the measurement.' })}
            </p> : <div>
              <label htmlFor={`${formId}-reason`} className="text-sm text-content-secondary">{t('full_evm.period_close.reason', { defaultValue: 'Rejection reason' })}</label>
              <textarea id={`${formId}-reason`} className="mt-1 w-full oe-input" rows={3} maxLength={MAX_REJECTION_REASON_LENGTH} required disabled={review.isPending} value={reason} onChange={(event) => setReason(event.target.value)} />
            </div>}
            {review.isError && <p role="alert" className="text-sm text-semantic-error">{getErrorMessage(review.error)}</p>}
          </div>
        </WideModal>
      )}
    </section>
  );
}

function PeriodMetrics({ values }: { values: Pick<PeriodClose, 'pv' | 'ev' | 'ac' | 'bac' | 'spi' | 'cpi' | 'currency'> }) {
  const { t } = useTranslation();
  return <dl className="grid grid-cols-2 gap-2 rounded-md bg-surface-secondary p-2 text-xs tabular-nums sm:grid-cols-3 lg:grid-cols-6">
    {(['pv', 'ev', 'ac', 'bac'] as const).map((metric) => <Detail key={metric} label={metric.toUpperCase()} value={formatCurrency(values[metric], values.currency)} />)}
    {(['spi', 'cpi'] as const).map((metric) => <Detail key={metric} label={metric.toUpperCase()} value={values[metric] === null
      ? t('full_evm.not_computable', { defaultValue: 'not computable' })
      : fmtFixed(Number(values[metric]), 2)} />)}
  </dl>;
}

function Detail({ label, value }: { label: string; value: string }) {
  return <div className="min-w-0 text-xs"><dt className="text-content-secondary">{label}</dt><dd className="break-words text-content-primary">{value}</dd></div>;
}

function AuditDetail({ label, actor, at }: { label: string; actor: string; at: string | null }) {
  const { i18n } = useTranslation();
  return <div className="min-w-0 text-xs">
    <dt className="text-content-secondary">{label}</dt>
    <dd className="break-words text-content-primary">
      <span>{actor}</span>{at && <time className="ms-2 text-content-secondary" dateTime={at}>{new Date(at).toLocaleString(i18n.language)}</time>}
    </dd>
  </div>;
}

function LoadError({ error, onRetry }: { error: Error; onRetry: () => void }) {
  const { t } = useTranslation();
  return <p role="alert" className="flex flex-wrap items-center gap-2 text-sm text-semantic-error">
    <span>{getErrorMessage(error)}</span>
    <Button size="sm" variant="ghost" onClick={onRetry}>{t('common.retry', { defaultValue: 'Retry' })}</Button>
  </p>;
}
