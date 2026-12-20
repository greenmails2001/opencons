// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { Button } from '@/shared/ui/Button';
import { getErrorMessage } from '@/shared/lib/api';
import {
  actOnStageTestReport,
  getStageTestReports,
  qcKeys,
  saveStageTestReport,
  type StageTestAction,
  type StageTestReports,
} from './api';
import { Field, RefusalNote, inputCls } from './QualityBits';
import { useQcWrite } from './hooks';

const labels = {
  draft: 'qualityConcept.its.draft',
  submitted: 'qualityConcept.its.submitted',
  reviewed: 'qualityConcept.its.reviewed',
  approved: 'qualityConcept.its.approved',
  superseded: 'qualityConcept.its.superseded',
  passed: 'qualityConcept.its.passed',
  failed: 'qualityConcept.its.failed',
} as const;
const operators = { lt: '<', lte: '≤', gt: '>', gte: '≥', eq: '=' };
const severities = ['low', 'medium', 'high', 'critical'] as const;

export function StageTestReportsPanel({ projectId, progressId }: { projectId: string; progressId: string }) {
  const query = useQuery({
    queryKey: [...qcKeys.project(projectId), 'stage-test-reports', progressId],
    queryFn: () => getStageTestReports(projectId, progressId),
  });
  if (query.isError) return <RefusalNote refusal={getErrorMessage(query.error)} />;
  if (!query.data) return null;
  return (
    <TestReports
      key={query.data.items[0]?.id ?? progressId}
      projectId={projectId}
      progressId={progressId}
      data={query.data}
    />
  );
}

function TestReports({ projectId, progressId, data }: {
  projectId: string;
  progressId: string;
  data: StageTestReports;
}) {
  const { t } = useTranslation();
  const write = useQcWrite(projectId);
  const latest = data.items[0];
  const criteria = latest?.criteria ?? data.criteria;
  const [changes, setChanges] = useState<Record<string, string>>({});
  const [severity, setSeverity] = useState<string>('high');
  const dirty = Object.keys(changes).length > 0;
  const valueOf = (key: string) => changes[key] ?? latest?.measurements[key] ?? '';
  const run = (action: StageTestAction) => write.send(() => actOnStageTestReport(projectId, progressId, action, severity));
  const save = () => {
    const values = Object.fromEntries(
      criteria.map((field) => [field.key, valueOf(field.key)] as const).filter(([, value]) => value.trim()),
    );
    write.send(() => saveStageTestReport(projectId, progressId, values), () => setChanges({}));
  };

  if (!criteria.length && !latest) return null;
  return (
    <section className="mt-4 space-y-3 rounded-lg border border-border-light p-3" data-testid="stage-test-reports">
      <h3 className="font-semibold text-content-primary">{t('qualityConcept.its.test_report')}</h3>
      <RefusalNote refusal={write.refusal} violations={write.violations} />
      <div className="grid gap-3 sm:grid-cols-2">
        {criteria.map((field) => (
          <Field key={field.key} label={`${field.label} (${field.unit})`} hint={`${operators[field.operator]} ${field.limit}`}>
            <input className={inputCls} inputMode="decimal" value={valueOf(field.key)}
              onChange={(event) => setChanges({ ...changes, [field.key]: event.target.value })}
              readOnly={!data.can_draft} />
          </Field>
        ))}
      </div>
      {data.can_submit && (
        <Field label={t('qualityConcept.its.failure_severity')}>
          <select className={inputCls} value={severity} onChange={(event) => setSeverity(event.target.value)}>
            {severities.map((level) => <option key={level} value={level}>{t(`qualityConcept.its.severity_${level}`)}</option>)}
          </select>
        </Field>
      )}
      <div className="flex flex-wrap gap-2">
        {data.can_draft && <Button size="sm" loading={write.pending} onClick={save}>{t('qualityConcept.common.save')}</Button>}
        {data.can_submit && <Button size="sm" loading={write.pending} disabled={dirty} onClick={() => run('submit')}>{t('qualityConcept.its.submit')}</Button>}
        {data.can_review && <Button size="sm" loading={write.pending} onClick={() => run('review')}>{t('qualityConcept.its.review')}</Button>}
        {data.can_approve && <Button size="sm" loading={write.pending} onClick={() => run('approve')}>{t('qualityConcept.its.approve')}</Button>}
        {data.can_revise && <Button size="sm" loading={write.pending} onClick={() => run('revise')}>{t('qualityConcept.its.revise')}</Button>}
      </div>
      {!!data.items.length && (
        <ul className="divide-y divide-border-light">
          {data.items.map((report) => (
            <li key={report.id} className="flex flex-wrap gap-2 py-2 text-sm text-content-secondary">
              <span>{t('qualityConcept.its.revision', { number: report.revision_no })}</span>
              <span>{t(labels[report.state])}</span>
              {report.verdict && <span>{t(labels[report.verdict])}</span>}
              {report.ncr_id && (
                <Link className="text-oe-blue-text underline" to={`/projects/${projectId}/ncr?highlight=${report.ncr_id}`}>
                  {t('qualityConcept.its.open_ncr')}
                </Link>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
