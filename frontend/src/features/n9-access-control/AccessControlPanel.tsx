import { useQuery } from '@tanstack/react-query';
import { useAuthStore } from '@/stores/useAuthStore';
import { apiGet } from '@/shared/lib/api';
import { normalizeRole } from '@/shared/lib/roles';
import { ProfilesPanel } from './ProfilesPanel';
import { GroupsPanel } from './GroupsPanel';

export function useAccessControlEnabled() {
  const role = useAuthStore((state) => state.userRole);
  const admin = normalizeRole(role) === 'admin';
  const modules = useQuery({
    queryKey: ['system-modules'],
    queryFn: () => apiGet<{ name: string; enabled: boolean; loaded?: boolean }[]>('/v1/modules/'),
    enabled: admin,
    staleTime: 30_000,
  });
  const installed = modules.data?.some((module) =>
    module.name === 'oe_n9_access_control' && module.enabled && module.loaded);
  return admin && Boolean(installed);
}

export function AccessControlPanel() {
  if (!useAccessControlEnabled()) return null;
  return <div className="space-y-4"><ProfilesPanel /><GroupsPanel /></div>;
}
