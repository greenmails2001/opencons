// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
import { useTranslation } from 'react-i18next';
import { Badge } from '@/shared/ui';
import type { BadgeVariant } from '@/shared/ui/Badge';
import { DateDisplay } from '@/shared/ui/DateDisplay';
import type { CalibrationStatus, ITSKind, ITSProfile } from '../api';

export const ITS_KINDS: ITSKind[] = ['camera_anpr', 'wim_sensor', 'plc_cabinet', 'other'];
export const CALIBRATION_STATUSES: CalibrationStatus[] = ['not_recorded', 'valid', 'due_soon', 'expired'];

const CALIBRATION_VARIANTS: Record<CalibrationStatus, BadgeVariant> = {
  not_recorded: 'neutral',
  valid: 'success',
  due_soon: 'warning',
  expired: 'error',
};

function useITSLabels() {
  const { t } = useTranslation();
  return {
    kinds: {
      camera_anpr: t('equipment.its.camera_anpr'),
      wim_sensor: t('equipment.its.wim_sensor'),
      plc_cabinet: t('equipment.its.plc_cabinet'),
      other: t('equipment.its.other'),
    },
    statuses: {
      not_recorded: t('equipment.its.not_recorded'),
      valid: t('equipment.its.valid'),
      due_soon: t('equipment.its.due_soon'),
      expired: t('equipment.its.expired'),
    },
  };
}

export function ITSCalibrationFilter({
  value,
  onChange,
}: {
  value: CalibrationStatus | '';
  onChange: (value: CalibrationStatus | '') => void;
}) {
  const { t } = useTranslation();
  const { statuses } = useITSLabels();
  return (
    <select
      aria-label={t('equipment.its.calibration_expiry')}
      className="oe-input oe-select max-w-[220px]"
      value={value}
      onChange={(event) => onChange(event.target.value as CalibrationStatus | '')}
    >
      <option value="">{t('equipment.its.all_calibration')}</option>
      {CALIBRATION_STATUSES.map((status) => (
        <option key={status} value={status}>{statuses[status]}</option>
      ))}
    </select>
  );
}

export function CalibrationBadge({ profile }: { profile: ITSProfile }) {
  const { statuses } = useITSLabels();
  const status = profile.calibration_status ?? 'not_recorded';
  return <Badge variant={CALIBRATION_VARIANTS[status]} size="sm">{statuses[status]}</Badge>;
}

export function ITSProfileDetails({ profile, serial }: { profile: ITSProfile; serial?: string | null }) {
  const { t } = useTranslation();
  const { kinds } = useITSLabels();
  const facts = [
    [t('equipment.serial'), serial],
    [t('equipment.its.mac_address'), profile.mac_address],
    [t('equipment.its.ip_address'), profile.ip_address],
    [t('equipment.its.co_reference'), profile.co_reference],
    [t('equipment.its.cq_reference'), profile.cq_reference],
    [t('survey.setting_out.col.chainage'), profile.station_chainage_m],
    [t('geo_hub.coords.lat'), profile.latitude],
    [t('geo_hub.coords.lon'), profile.longitude],
  ];
  return (
    <section className="border-b border-border-light p-5">
      <h3 className="oe-overline mb-2">{kinds[profile.kind]}</h3>
      <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        {facts.map(([label, value]) => (
          <div key={label}>
            <dt className="text-xs text-content-secondary">{label}</dt>
            <dd className="break-words">{value ?? '—'}</dd>
          </div>
        ))}
        <div className="col-span-2">
          <dt className="text-xs text-content-secondary">{t('equipment.its.calibration_expiry')}</dt>
          <dd className="flex items-center gap-2">
            {profile.calibration_expires_on && <DateDisplay value={profile.calibration_expires_on} />}
            <CalibrationBadge profile={profile} />
          </dd>
        </div>
      </dl>
    </section>
  );
}

export function ITSProfileFields({
  profile,
  onChange,
}: {
  profile: ITSProfile | null;
  onChange: (profile: ITSProfile | null) => void;
}) {
  const { t } = useTranslation();
  const { kinds } = useITSLabels();
  const fields = [
    { key: 'mac_address', label: t('equipment.its.mac_address'), maxLength: 17 },
    { key: 'ip_address', label: t('equipment.its.ip_address'), maxLength: 45 },
    { key: 'co_reference', label: t('equipment.its.co_reference'), maxLength: 150 },
    { key: 'cq_reference', label: t('equipment.its.cq_reference'), maxLength: 150 },
    { key: 'calibration_expires_on', label: t('equipment.its.calibration_expiry'), type: 'date' },
    { key: 'station_chainage_m', label: t('survey.setting_out.col.chainage'), type: 'number', min: 0, max: 999999999.999, step: 0.001 },
    { key: 'latitude', label: t('geo_hub.coords.lat'), type: 'number', min: -90, max: 90, step: 0.0000001 },
    { key: 'longitude', label: t('geo_hub.coords.lon'), type: 'number', min: -180, max: 180, step: 0.0000001 },
  ] as const;
  return (
    <fieldset className="space-y-3">
      <legend className="oe-overline mb-2">{t('equipment.its.title')}</legend>
      <label className="block space-y-1">
        <span>{t('equipment.col_type')}</span>
        <select
          className="oe-input oe-select w-full"
          value={profile?.kind ?? ''}
          onChange={(event) => {
            const kind = event.target.value as ITSKind | '';
            onChange(kind ? { ...profile, kind } : null);
          }}
        >
          <option value="">{t('equipment.its.no_profile')}</option>
          {ITS_KINDS.map((kind) => <option key={kind} value={kind}>{kinds[kind]}</option>)}
        </select>
      </label>
      {profile && (
        <div className="grid gap-3 sm:grid-cols-2">
          {fields.map(({ key, label, ...input }) => (
            <label className="space-y-1" key={key}>
              <span>{label}</span>
              <input
                {...input}
                className="oe-input w-full"
                value={profile[key] ?? ''}
                onChange={(event) => onChange({ ...profile, [key]: event.target.value })}
              />
            </label>
          ))}
        </div>
      )}
    </fieldset>
  );
}
