import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ProfileEditor } from './ProfileEditor';
import type { Catalog } from './api';

const catalog: Catalog = {
  policy_revision: 1,
  base_roles: ['viewer', 'editor', 'manager'],
  role_permissions: { viewer: ['example.read'], editor: ['example.read', 'example.update'], manager: ['example.read', 'example.update'] },
  permissions: [
    { key: 'example.read', minimum_role: 'viewer', protected: false },
    { key: 'example.update', minimum_role: 'editor', protected: false },
    { key: 'example.admin', minimum_role: 'admin', protected: true },
  ],
  modules: { example: ['example.read', 'example.update', 'example.admin'] },
};

describe('ProfileEditor', () => {
  it('identifies selected grants that the None level makes inactive', () => {
    render(<ProfileEditor catalog={catalog} busy={false} onSave={vi.fn()} onCancel={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('Search permissions'), { target: { value: 'example.read' } });
    const checklist = screen.getByRole('button', { name: 'example permissions' });
    expect(checklist).toHaveAttribute('aria-expanded', 'true');
    expect(checklist).toBeDisabled();
    fireEvent.click(screen.getByLabelText('example.read'));
    expect(screen.getByLabelText('example.read')).toHaveAccessibleDescription(
      'Selected permissions are inactive while this module is set to None.',
    );
    fireEvent.click(screen.getByRole('button', { name: 'example' }));
    expect(screen.getByLabelText('example.read')).toBeChecked();
    expect(screen.getByLabelText('example.read')).not.toHaveAccessibleDescription();
  });

  it('keeps the profile open and prevents editing or submitting during a save', () => {
    const save = vi.fn();
    const cancel = vi.fn();
    const { container } = render(<ProfileEditor catalog={catalog} busy onSave={save} onCancel={cancel} />);
    expect(screen.getByLabelText('Name')).toBeDisabled();
    expect(screen.getByLabelText('Base role')).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled();
    fireEvent.submit(container.querySelector('form')!);
    expect(save).not.toHaveBeenCalled();
  });

  it('opens the registry checklist when enabling a module without selecting any permission', () => {
    const save = vi.fn();
    render(<ProfileEditor catalog={catalog} busy={false} onSave={save} onCancel={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Fixture profile' } });
    fireEvent.click(screen.getByRole('button', { name: 'example' }));
    expect(screen.getByLabelText('example.read')).not.toBeChecked();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(save).toHaveBeenCalledWith({
      name: 'Fixture profile', base_role: 'viewer', permissions: [], modules: { example: 'VIEW' },
    });
  });

  it('uses the live role ceiling for selected permissions and strips grants on demotion', () => {
    const save = vi.fn();
    render(<ProfileEditor catalog={catalog} busy={false} onSave={save} onCancel={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Fixture profile' } });
    fireEvent.click(screen.getByRole('button', { name: 'example permissions' }));
    expect(screen.getByLabelText('example.update')).toBeDisabled();
    expect(screen.getByLabelText('example.admin')).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Base role'), { target: { value: 'editor' } });
    fireEvent.click(screen.getByLabelText('example.update'));
    fireEvent.click(screen.getByLabelText('example.read'));
    fireEvent.change(screen.getByLabelText('Base role'), { target: { value: 'viewer' } });
    expect(screen.getByLabelText('example.update')).not.toBeChecked();
    expect(screen.getByLabelText('example.read')).toBeChecked();
    fireEvent.change(screen.getByLabelText('Search permissions'), { target: { value: 'example.read' } });
    expect(screen.queryByLabelText('example.update')).not.toBeInTheDocument();
    expect(screen.getByLabelText('example.read')).toBeChecked();
    fireEvent.click(screen.getByRole('button', { name: 'example' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(save).toHaveBeenCalledWith({
      name: 'Fixture profile', base_role: 'viewer', permissions: ['example.read'], modules: { example: 'VIEW' },
    });
  });
});
