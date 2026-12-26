import { create } from 'zustand';
import useAuthStore from './authStore';
import useMaterialScopeStore from './materialScopeStore';

const useSubjectStore = create((set, get) => ({
  currentSubjectId: null,   // string | null
  subjects: [],             // [{ id, name, teachers: [{id, name}], progress? }]
  // Selected materials belong to one subject: keeping them across a switch
  // would send another subject's ids and the API would refuse the question.
  setCurrentSubject: (id) => {
    if (get().currentSubjectId === id) return;
    useMaterialScopeStore.getState().reset();
    set({ currentSubjectId: id });
  },
  setSubjects: (subjects) => set({ subjects }),
}));

// The next person to sign in on this tab must not inherit these choices.
useAuthStore.subscribe((state, previous) => {
  if (state.user?.id === previous.user?.id) return;
  useMaterialScopeStore.getState().reset();
  useSubjectStore.setState({ currentSubjectId: null, subjects: [] });
});

export default useSubjectStore;
