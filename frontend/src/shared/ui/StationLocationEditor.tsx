// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from './Button';

export interface StationLocation {
  station_chainage_m?: string | null;
  latitude?: string | null;
  longitude?: string | null;
}

export function StationLocationEditor({
  location,
  onSave,
  disabled = false,
  busy = false,
}: {
  location: StationLocation;
  onSave: (location: StationLocation) => void;
  disabled?: boolean;
  busy?: boolean;
}) {
  const { t } = useTranslation();
  const [station, setStation] = useState(location.station_chainage_m ?? '');
  const [latitude, setLatitude] = useState(location.latitude ?? '');
  const [longitude, setLongitude] = useState(location.longitude ?? '');

  return (
    <form
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        onSave({ station_chainage_m: station || null, latitude: latitude || null, longitude: longitude || null });
      }}
    >
      <fieldset className="grid gap-2 sm:grid-cols-3" disabled={disabled || busy}>
        <label className="space-y-1">
          <span>{t('survey.setting_out.col.chainage', { defaultValue: 'Chainage (m)' })}</span>
          <input className="oe-input w-full" type="number" min="0" max="999999999.999" step="0.001" value={station} onChange={(event) => setStation(event.target.value)} />
        </label>
        <label className="space-y-1">
          <span>{t('geo_hub.coords.lat', { defaultValue: 'Latitude' })}</span>
          <input className="oe-input w-full" type="number" min="-90" max="90" step="0.0000001" required={longitude !== ''} value={latitude} onChange={(event) => setLatitude(event.target.value)} />
        </label>
        <label className="space-y-1">
          <span>{t('geo_hub.coords.lon', { defaultValue: 'Longitude' })}</span>
          <input className="oe-input w-full" type="number" min="-180" max="180" step="0.0000001" required={latitude !== ''} value={longitude} onChange={(event) => setLongitude(event.target.value)} />
        </label>
      </fieldset>
      {!disabled && <Button type="submit" size="sm" loading={busy}>{t('common.save', { defaultValue: 'Save' })}</Button>}
    </form>
  );
}
