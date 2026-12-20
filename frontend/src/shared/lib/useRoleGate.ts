// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Whether the signed-in role ranks at least `minRole`, and the sentence to show
 * on an action it cannot take. For modules whose routes check one role level
 * (their permission registry row names it) and have no named gate yet.
 * The backend stays the authority; this only decides enabled or disabled.
 */

import { useTranslation } from 'react-i18next';
import { useAuthStore } from '@/stores/useAuthStore';
import { roleAtLeast, roleReasonText, type ActionRole } from './permissionReason';

export interface RoleGate {
  allowed: boolean;
  /** Undefined when allowed; pass to `Button`'s `disabledReason` or a control's `title`. */
  reason: string | undefined;
}

export function useRoleGate(minRole: ActionRole): RoleGate {
  const { t } = useTranslation();
  const role = useAuthStore((s) => s.userRole);
  const managed = useAuthStore((s) => s.authzMode === 'MANAGED');
  const unavailable = useAuthStore((s) => s.isAuthenticated && s.authzStatus !== 'ready');
  const allowed = !managed && !unavailable && roleAtLeast(role, minRole);
  const reason = managed
    ? t('n9_access.operation_not_admitted', { defaultValue: 'This operation is not admitted in Managed mode.' })
    : unavailable
      ? t('n9_access.verification_failed', { defaultValue: 'The server could not verify your current access. Try again.' })
      : roleReasonText(t, minRole);
  return { allowed, reason: allowed ? undefined : reason };
}
