import React, { useState } from 'react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { INPUT_CLASS } from '@/lib/adminStyles';
import { useApi } from '@/lib/useApi';
import { listAdminUsers } from '@/api/admin';
import { Field, FormError } from './common';

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const describe = (item) => `${plural(item.materials, 'material', 'materials')}, ${plural(item.quizzes, 'quiz', 'quizzes')}`;

/**
 * Picks a new owner for a teacher's materials and quizzes. With `thenDelete`
 * everything moves and the account is deleted afterwards.
 *
 * @param {{ teacher: object, content: Array<{subject_id, subject_name, materials, quizzes}>, thenDelete: boolean }} props
 */
export default function TransferContentDialog({ teacher, content, thenDelete, onClose, onSubmit }) {
  const [subjectId, setSubjectId] = useState('');
  const [targetId, setTargetId] = useState('');
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState(null);

  const [search, setSearch] = useState('');
  const teachersApi = useApi(
    () => listAdminUsers({ role: 'teacher', search: search || undefined, size: 100 }),
    [search],
    { key: ['admin', 'users', 'transfer-targets', search], staleMs: 30_000, keepPreviousData: true }
  );
  const targets = (teachersApi.data?.items || []).filter((t) => t.id !== teacher.id);

  const total = content.reduce(
    (sum, item) => ({ materials: sum.materials + item.materials, quizzes: sum.quizzes + item.quizzes }),
    { materials: 0, quizzes: 0 }
  );
  const action = thenDelete ? 'Transfer and delete' : 'Transfer';

  async function submit(e) {
    e.preventDefault();
    setSaving(true);
    setFormError(null);
    try {
      await onSubmit({ teacherId: targetId, subjectId });
      onClose();
    } catch (err) {
      setFormError(err.message || 'Could not transfer the content.');
      setSaving(false);
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="max-w-lg w-full">
        <DialogHeader>
          <DialogTitle>{thenDelete ? `Delete ${teacher.name}` : `Transfer content of ${teacher.name}`}</DialogTitle>
          <DialogDescription>
            {`${teacher.name} owns ${describe(total)}. Student results stay with the quizzes, and the new owner is assigned to the subjects.`}
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="flex flex-col gap-sp-md">
          {!thenDelete && (
            <Field label="What to transfer" htmlFor="transfer-subject">
              <select id="transfer-subject" value={subjectId} onChange={(e) => setSubjectId(e.target.value)} className={INPUT_CLASS}>
                <option value="">Everything</option>
                {content.map((item) => (
                  <option key={item.subject_id} value={item.subject_id}>
                    {item.subject_name} ({describe(item)})
                  </option>
                ))}
              </select>
            </Field>
          )}
          {/* The list holds 100 teachers at most. */}
          {(search || teachersApi.data?.total > 100) && (
            <Field label="Search teachers" htmlFor="transfer-search">
              <input
                id="transfer-search"
                type="search"
                value={search}
                onChange={(e) => { setSearch(e.target.value); setTargetId(''); }}
                className={INPUT_CLASS}
              />
            </Field>
          )}
          <Field label="New owner" htmlFor="transfer-target">
            <select id="transfer-target" required value={targetId} onChange={(e) => setTargetId(e.target.value)} className={INPUT_CLASS}>
              <option value="">{teachersApi.loading ? 'Loading teachers…' : 'Choose a teacher'}</option>
              {targets.map((t) => (
                <option key={t.id} value={t.id}>{t.name} ({t.email})</option>
              ))}
            </select>
          </Field>
          <FormError message={formError || teachersApi.error?.message} />
          <DialogFooter>
            <button
              type="button"
              onClick={onClose}
              className="h-9 px-4 rounded-lg border border-outline-variant text-secondary font-label-md text-label-md hover:bg-surface-container-low transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving || !targetId}
              className="h-9 px-6 rounded-lg bg-primary text-on-primary font-label-md text-label-md hover:scale-[0.98] transition-all disabled:opacity-40"
            >
              {saving ? 'Working…' : action}
            </button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
