import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { N9_LINK_TRANSACTION } from '@/features/auth/OidcCallback';
import { apiGet, apiPost } from '@/shared/lib/api';
import { Button, Card, CardContent, CardHeader } from '@/shared/ui';

export function N9AccountCard() {
  const { t } = useTranslation();
  const status = useQuery({
    queryKey: ['n9-account-link'],
    queryFn: () => apiGet<{ enabled: boolean; linked: boolean }>('/v1/users/me/oidc-link/'),
  });
  const link = useMutation({
    mutationFn: () => apiPost<{ authorization_url: string; transaction: string }>('/v1/users/me/oidc-link/start/', {}),
    onSuccess: ({ authorization_url, transaction }) => {
      sessionStorage.setItem(N9_LINK_TRANSACTION, transaction);
      window.location.assign(authorization_url);
    },
  });

  if (!status.data?.enabled) return null;
  return (
    <Card className="lg:col-span-2">
      <CardHeader title={t('auth.n9_account', 'N9 account')} />
      <CardContent>
        {status.data.linked ? (
          <p className="text-sm">{t('auth.n9_linked', 'Your N9 account is linked.')}</p>
        ) : (
          <Button disabled={link.isPending} onClick={() => link.mutate()}>
            {t('auth.n9_link_action', 'Link N9 account')}
          </Button>
        )}
        {link.isError && <p role="alert" className="mt-2 text-sm text-semantic-error">{link.error.message}</p>}
      </CardContent>
    </Card>
  );
}
