import { useQueries } from '@tanstack/react-query';
import { apiGet } from '@/shared/lib/api';
import { useAuthStore } from '@/stores/useAuthStore';

type Resource = { kind: 'project' | 'boq'; id: string };

export function useManagedCapabilities(resources: Resource[]) {
  const userId = useAuthStore((s) => s.userId);
  const scope = useAuthStore((s) => s.managedPilotScope);
  const results = useQueries({
    queries: resources.map(({ kind, id }) => ({
      queryKey: ['managed-capabilities', userId, scope, kind, id],
      queryFn: () => apiGet<{ permissions: string[] }>(
        '/v1/users/me/managed-pilot/capabilities/?' + new URLSearchParams({ [kind + '_id']: id }),
      ),
      retry: false,
      gcTime: 0,
      staleTime: 0,
      refetchOnWindowFocus: true,
    })),
  });
  return (kind: Resource['kind'], id: string, key: string) => {
    const index = resources.findIndex((r) => r.kind === kind && r.id === id);
    const result = results[index];
    return result?.isSuccess === true && result.data.permissions.includes(key);
  };
}
