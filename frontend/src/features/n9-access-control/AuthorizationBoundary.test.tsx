import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { useAuthStore } from '@/stores/useAuthStore';
import { AuthorizationBoundary } from './AuthorizationBoundary';

const original = useAuthStore.getState();
afterEach(() => useAuthStore.setState(original));

it('offers only verification and sign-out while Managed access is closed', () => {
  const logout = vi.fn();
  const verify = vi.fn().mockResolvedValue(undefined);
  useAuthStore.setState({ authzStatus: 'ready', authzMode: 'MANAGED', logout, syncRoleFromServer: verify });
  render(<MemoryRouter><AuthorizationBoundary /></MemoryRouter>);
  expect(screen.getByRole('status')).toHaveTextContent('Managed');
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  expect(verify).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
  expect(logout).toHaveBeenCalledOnce();
});
