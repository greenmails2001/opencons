import { useTranslation } from 'react-i18next';
import clsx from 'clsx';
import { Check } from 'lucide-react';
import type { ModuleAccess, ModuleAccessLevel } from './api';

export const ACCESS_LEVELS: readonly ModuleAccessLevel[] = ['none', 'view', 'edit', 'full'];

interface ModuleEntry {
  /** Stable module key (used as i18n suffix and access map key). */
  id: string;
}

interface ModuleGroupEntry {
  /** Stable group key (used as i18n suffix under `users.module_group.{key}`). */
  key: string;
  modules: ModuleEntry[];
}

// All manageable modules grouped by category. Labels are translated at
// render time via `t('users.modules.{id}')` and
// `t('users.module_group.{key}')`. English copy lives in en.ts.
export const MODULE_GROUPS: ModuleGroupEntry[] = [
  {
    key: 'core',
    modules: [
      { id: 'projects' },
      { id: 'boq' },
      { id: 'costs' },
      { id: 'assemblies' },
      { id: 'validation' },
    ],
  },
  {
    key: 'planning_finance',
    modules: [
      { id: 'schedule' },
      { id: 'costmodel' },
      { id: 'finance' },
      { id: 'procurement' },
      { id: 'changeorders' },
    ],
  },
  {
    key: 'communication',
    modules: [
      { id: 'tasks' },
      { id: 'meetings' },
      { id: 'rfi' },
      { id: 'correspondence' },
      { id: 'transmittals' },
    ],
  },
  {
    key: 'quality_safety',
    modules: [
      { id: 'inspections' },
      { id: 'ncr' },
      { id: 'safety' },
      { id: 'punchlist' },
      { id: 'submittals' },
    ],
  },
  {
    key: 'documents_bim',
    modules: [
      { id: 'documents' },
      { id: 'cde' },
      { id: 'bim_hub' },
      { id: 'fieldreports' },
      { id: 'contacts' },
    ],
  },
  {
    key: 'ai_analytics',
    modules: [
      { id: 'ai' },
      { id: 'takeoff' },
      { id: 'reporting' },
      { id: 'risk' },
    ],
  },
];

export function ModuleAccessRow({ name, access, onToggle, onLevel, disabled = false }: {
  name: string;
  access: ModuleAccess;
  onToggle: () => void;
  onLevel: (level: ModuleAccessLevel) => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <div className={clsx(
      'flex flex-wrap items-center gap-2 sm:gap-3 px-3 py-2 rounded-lg transition-colors',
      access.visible ? 'bg-surface-secondary/50' : 'opacity-50',
    )}>
      <button
        type="button"
        aria-label={name}
        aria-pressed={access.visible}
        disabled={disabled}
        onClick={onToggle}
        className={clsx(
          'w-5 h-5 rounded border flex items-center justify-center transition-colors shrink-0',
          access.visible ? 'bg-oe-blue border-oe-blue text-white' : 'border-border hover:border-border-hover',
        )}
      >
        {access.visible && <Check size={12} />}
      </button>
      <span className="text-sm font-medium flex-1 min-w-0 break-words">{name}</span>
      <div role="group" aria-label={name} className="flex flex-wrap items-center gap-0.5 bg-surface-primary rounded-lg border border-border p-0.5">
        {ACCESS_LEVELS.map((level) => (
          <button
            key={level}
            type="button"
            aria-pressed={access.access === level}
            disabled={disabled}
            onClick={() => onLevel(level)}
            className={clsx(
              'px-2 py-0.5 text-2xs font-medium rounded transition-all',
              access.access === level ? 'bg-oe-blue text-white shadow-sm' : 'hover:bg-surface-secondary text-content-secondary',
            )}
          >
            {t(`users.access_levels.${level}`)}
          </button>
        ))}
      </div>
    </div>
  );
}
