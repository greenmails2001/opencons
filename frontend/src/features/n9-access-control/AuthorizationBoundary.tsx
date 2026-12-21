import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button, Card, ToastContainer } from '@/shared/ui';
import { useLocation, useNavigate } from 'react-router-dom';
import { BOQListPage } from '@/features/boq/BOQListPage';
import { ManagedProjectsPage } from '@/features/projects/ManagedProjectsPage';
import { useAuthStore } from '@/stores/useAuthStore';
import { ManagedPilot } from './ManagedPilot';

export function AuthorizationBoundary() {
  const { t } = useTranslation();
  const location = useLocation();
  const navigate = useNavigate();
  const status = useAuthStore((s) => s.authzStatus);
  const managed = useAuthStore((s) => s.authzMode === 'MANAGED');
  const pilotScope = useAuthStore((s) => s.managedPilotScope);
  const userId = useAuthStore((s) => s.userId);
  const logout = useAuthStore((s) => s.logout);
  const verify = useAuthStore((s) => s.syncRoleFromServer);
  const [retrying, setRetrying] = useState(false);
  const checking = status === 'checking' || retrying;
  const pilot = managed && status === 'ready' && !checking && pilotScope && userId;
  const isBoqPage = pilotScope === 'projects-boq' && location.pathname === '/boq';
  if (pilot && (isBoqPage || location.pathname === '/projects')) {
    return <main className="bg-surface-primary min-h-screen p-4 sm:p-6 space-y-4">
      <div className="flex gap-2 justify-between items-center">
        <Button size="sm" variant="secondary" onClick={() => navigate('/projects')}>Projects</Button>
        {pilotScope === 'projects-boq' && <Button size="sm" variant="secondary" onClick={() => navigate('/boq')}>BOQ</Button>}
        <Button size="sm" variant="secondary" onClick={logout}>{t('auth.sign_out', { defaultValue: 'Sign out' })}</Button>
      </div>
      {isBoqPage ? <BOQListPage key={userId + ':' + pilotScope} managed /> : <ManagedProjectsPage key={userId + ':' + pilotScope} />}
      <ToastContainer />
    </main>;
  }
  return (
    <main className="min-h-screen bg-surface-primary grid place-items-center p-6" aria-busy={checking}>
      <Card className={pilot ? "max-w-2xl w-full space-y-4" : "max-w-md w-full space-y-4"}>
        {pilot ? <>
          <h1 className="oe-section-title">{t('n9_access.pilot_title', { defaultValue: 'Managed pilot' })}</h1>
          <Button size="sm" onClick={() => navigate("/projects")}>{t("projects.title", { defaultValue: "Projects" })}</Button>
          {pilotScope === 'projects-boq' && <Button size="sm" onClick={() => navigate('/boq')}>
            {t('boq.title', { defaultValue: 'Bid Schedule' })}
          </Button>}
          <ManagedPilot key={userId + ':' + pilotScope} userId={userId} scope={pilotScope} />
        </> : <>
        <h1 className="oe-section-title">
          {checking
            ? t('n9_access.checking', { defaultValue: 'Checking access' })
            : t('n9_access.access_unavailable', { defaultValue: 'Workspace access unavailable' })}
        </h1>
        <p className="text-sm text-content-secondary" role="status">
          {checking
            ? t('n9_access.checking_detail', { defaultValue: 'Verifying your current account permissions.' })
            : managed
              ? t('n9_access.managed_workspace_closed', { defaultValue: 'Managed workspace operations are pending acceptance. Contact your administrator.' })
              : t('n9_access.verification_failed', { defaultValue: 'The server could not verify your current access. Try again.' })}
        </p>
        </>}
        <div className="flex flex-wrap gap-2">
          <Button size="sm" disabled={checking} onClick={async () => {
            setRetrying(true);
            try { await verify(); } finally { setRetrying(false); }
          }}>{t('common.retry', { defaultValue: 'Retry' })}</Button>
          <Button size="sm" variant="secondary" onClick={logout}>{t('auth.sign_out', { defaultValue: 'Sign out' })}</Button>
        </div>
      </Card>
    </main>
  );
}
