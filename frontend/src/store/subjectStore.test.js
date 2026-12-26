import { describe, it, expect, beforeEach } from 'vitest';
import useAuthStore from './authStore';
import useMaterialScopeStore from './materialScopeStore';
import useSubjectStore from './subjectStore';

describe('subjectStore', () => {
  beforeEach(() => {
    useAuthStore.setState({ user: { id: 'u1' }, role: 'student' });
    useSubjectStore.getState().setCurrentSubject('s1');
    useMaterialScopeStore.getState().selectAll(['m1']);
  });

  it('drops the material selection only when the subject really changes', () => {
    useSubjectStore.getState().setCurrentSubject('s1');
    expect(useMaterialScopeStore.getState().getSelectedArray()).toEqual(['m1']);
    useSubjectStore.getState().setCurrentSubject('s2');
    expect(useMaterialScopeStore.getState().getSelectedArray()).toEqual([]);
  });

  it('forgets the subject and selection when the user signs out', () => {
    useAuthStore.getState().clearAuth();
    expect(useSubjectStore.getState().currentSubjectId).toBeNull();
    expect(useMaterialScopeStore.getState().getSelectedArray()).toEqual([]);
  });
});
