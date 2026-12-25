import React, { useState, useEffect } from 'react';
import AppLayout from '@/components/layout/AppLayout';
import { EmptyState, ErrorState } from '@/components/ui/states';
import { QuizCreateEditSkeleton } from '@/components/ui/skeletons';
import { cn } from '@/lib/utils';
import { useApi } from '@/lib/useApi';
import { preloadTeacherSiblingsIdle } from '@/lib/lazyRoutes';
import { runWhenIdle } from '@/lib/idlePrefetch';
import { getTeacherSubjects } from '@/api/analytics';
import {
  listQuizzes,
  getQuiz,
  createQuiz,
  updateQuiz,
  deleteQuiz,
  publishQuiz,
  generateQuiz,
} from '@/api/quizzes';
import { listMaterials } from '@/api/materials';
import useAuthStore from '@/store/authStore';
import { prepareQuestions } from '@/lib/quizDraft';

const MAX_TIME_LIMIT_MINUTES = 180;

const BLANK_QUESTION = () => ({
  id: `q-${Date.now()}-${Math.random()}`,
  stem: '',
  options: ['', '', '', ''],
  correct: 0,
  topicTag: '',
  difficulty: 'medium',
});

function QuestionEditor({ question, index, onChange, onDelete }) {
  return (
    <div className="bg-white rounded-2xl border border-outline-variant p-sp-md space-y-3">
      <div className="flex items-center justify-between">
        <span className="font-label-sm text-label-sm text-secondary uppercase tracking-wider">Question {index + 1}</span>
        <button
          type="button"
          onClick={onDelete}
          aria-label={`Delete question ${index + 1}`}
          className="p-sp-xs rounded-lg hover:bg-error-container text-outline hover:text-error transition-colors"
        >
          <span className="material-symbols-outlined text-[18px]">delete</span>
        </button>
      </div>

      {/* Question stem */}
      <textarea
        className="w-full resize-none border border-outline-variant rounded-xl px-3 py-2 font-body-md text-body-md outline-none focus:border-primary transition-colors min-h-[60px]"
        placeholder="Enter question…"
        aria-label={`Question ${index + 1} text`}
        value={question.stem}
        onChange={(e) => onChange({ ...question, stem: e.target.value })}
        rows={2}
      />

      {/* Options */}
      <div className="space-y-2">
        {question.options.map((opt, oi) => (
          <div key={oi} className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onChange({ ...question, correct: oi })}
              aria-pressed={question.correct === oi}
              aria-label={`Mark option ${String.fromCharCode(65 + oi)} of question ${index + 1} as correct`}
              className={cn(
                'w-5 h-5 rounded-full border-2 flex items-center justify-center shrink-0 transition-all',
                question.correct === oi ? 'border-primary bg-primary' : 'border-outline-variant hover:border-primary/60'
              )}
            >
              {question.correct === oi && (
                <span className="material-symbols-outlined text-on-primary text-[12px]">check</span>
              )}
            </button>
            <input
              type="text"
              className="flex-1 border border-outline-variant rounded-lg px-3 py-1.5 font-label-md text-label-md outline-none focus:border-primary transition-colors"
              placeholder={`Option ${String.fromCharCode(65 + oi)}`}
              aria-label={`Question ${index + 1} option ${String.fromCharCode(65 + oi)}`}
              value={opt}
              onChange={(e) => {
                const opts = [...question.options];
                opts[oi] = e.target.value;
                onChange({ ...question, options: opts });
              }}
            />
          </div>
        ))}
      </div>

      {/* Weak-topic reports group by this tag; untagged questions are left out. */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <input
          type="text"
          maxLength={200}
          className="border border-outline-variant rounded-lg px-3 py-1.5 font-label-md text-label-md outline-none focus:border-primary transition-colors"
          placeholder="Topic, for weak-topic reports"
          aria-label={`Question ${index + 1} topic`}
          value={question.topicTag ?? ''}
          onChange={(e) => onChange({ ...question, topicTag: e.target.value })}
        />
        <select
          className="border border-outline-variant rounded-lg px-3 py-1.5 font-label-md text-label-md outline-none focus:border-primary transition-colors bg-white"
          aria-label={`Question ${index + 1} difficulty`}
          value={question.difficulty ?? 'medium'}
          onChange={(e) => onChange({ ...question, difficulty: e.target.value })}
        >
          <option value="easy">Easy</option>
          <option value="medium">Medium</option>
          <option value="hard">Hard</option>
        </select>
      </div>
    </div>
  );
}

const STATUS_BADGE = {
  draft: { label: 'Draft', cls: 'bg-surface-container-high text-on-surface-variant' },
  published: { label: 'Published', cls: 'bg-tertiary-fixed/30 text-tertiary' },
};

export default function QuizCreateEdit() {
  const user = useAuthStore((s) => s.user);
  const [formOpen, setFormOpen] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [mode, setMode] = useState('manual'); // 'manual' | 'ai'
  const [title, setTitle] = useState('');
  const [timeLimit, setTimeLimit] = useState(''); // minutes; blank = untimed
  const [source, setSource] = useState('manual');
  const [subjectId, setSubjectId] = useState('');
  const [questions, setQuestions] = useState(() => [BLANK_QUESTION()]);
  const [selectedMats, setSelectedMats] = useState(new Set());
  const [generating, setGenerating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [actionError, setActionError] = useState(null);

  const subjectsApi = useApi(getTeacherSubjects, [], { key: ['teachers', 'me', 'subjects'], staleMs: 60_000 });
  const quizzesApi = useApi(listQuizzes, [], { key: ['quizzes', 'all'], staleMs: 30_000 });

  // Sibling defaults were warmed at login; re-warm idly for deep-link arrivals.
  useEffect(() => {
    runWhenIdle(() => preloadTeacherSiblingsIdle());
  }, []);

  // Ready materials for AI generation, scoped to the selected subject.
  const materialsApi = useApi(
    () => listMaterials({ subjectId, status: 'ready', size: 100 }),
    [subjectId],
    { key: ['materials', subjectId, 'ready'], staleMs: 60_000, enabled: !!subjectId }
  );
  const readyMaterials = materialsApi.data?.items || [];

  useEffect(() => {
    setSelectedMats(new Set());
  }, [subjectId]);

  function openCreate() {
    setFormOpen(true);
    setEditingId(null);
    setMode('manual');
    setTitle('');
    setTimeLimit('');
    setSource('manual');
    setSubjectId(subjectsApi.data?.[0]?.subjectId ?? '');
    setQuestions([BLANK_QUESTION()]);
    setSelectedMats(new Set());
    setActionError(null);
  }

  async function openEdit(quizId) {
    setActionError(null);
    try {
      const quiz = await getQuiz(quizId);
      setFormOpen(true);
      setEditingId(quizId);
      setMode('manual');
      setTitle(quiz.topic);
      setTimeLimit(quiz.timeLimitSeconds ? String(quiz.timeLimitSeconds / 60) : '');
      setSubjectId(quiz.subjectId);
      setQuestions(
        quiz.questions.map((q) => ({
          id: `edit-${q.id}`,
          stem: q.stem,
          options: [...q.options],
          correct: q.options.indexOf(q.correct),
          topicTag: q.topicTag ?? '',
          difficulty: q.difficulty ?? 'medium',
        }))
      );
    } catch (err) {
      setActionError(err);
    }
  }

  function cancelForm() {
    setFormOpen(false);
    setEditingId(null);
    setActionError(null);
  }

  function addQuestion() {
    setQuestions((prev) => [...prev, BLANK_QUESTION()]);
  }

  function updateQuestion(index, updated) {
    setQuestions((prev) => prev.map((q, i) => (i === index ? updated : q)));
  }

  function deleteQuestion(index) {
    setQuestions((prev) => prev.filter((_, i) => i !== index));
  }

  function toggleMaterial(id) {
    setSelectedMats((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  async function runAIGenerate() {
    if (!selectedMats.size || generating) return;
    setGenerating(true);
    setActionError(null);
    try {
      const drafts = await generateQuiz({
        subjectId,
        materialIds: [...selectedMats],
        topic: title.trim() || 'Untitled Quiz',
        questionCount: 10,
      });
      setQuestions((prev) => [
        ...prev.filter((q) => q.stem.trim()),
        ...drafts.map((d, i) => ({
          id: `ai-${Date.now()}-${i}`,
          stem: d.stem,
          options: [...d.options],
          correct: d.options.indexOf(d.correct),
          topicTag: d.topicTag ?? '',
          difficulty: d.difficulty ?? 'medium',
        })),
      ]);
      setSource('ai_generated');
      setMode('manual');
    } catch (err) {
      setActionError(err);
    } finally {
      setGenerating(false);
    }
  }

  async function saveDraft() {
    await persist(false);
  }

  async function publish() {
    await persist(true);
  }

  async function persist(publishNow) {
    const { questions: cleanQuestions, error } = prepareQuestions(questions);
    const minutes = timeLimit.trim() === '' ? null : Number(timeLimit);
    const problem = !title.trim() ? 'Enter a quiz title.'
      : !subjectId ? 'Choose a subject.'
      : minutes !== null && !(minutes > 0 && minutes <= MAX_TIME_LIMIT_MINUTES)
        ? `Time limit must be between 1 and ${MAX_TIME_LIMIT_MINUTES} minutes, or blank for no limit.`
      : error;
    if (problem) {
      setActionError({ message: problem });
      return;
    }
    const timeLimitSeconds = minutes === null ? null : Math.max(1, Math.round(minutes * 60));
    setSaving(true);
    setActionError(null);
    try {
      let id = editingId;
      if (id) {
        await updateQuiz(id, { topic: title.trim(), timeLimitSeconds, questions: cleanQuestions });
      } else {
        id = await createQuiz({
          subjectId,
          topic: title.trim(),
          source,
          timeLimitSeconds,
          questions: cleanQuestions,
        });
        // If publishing fails below, a second try must update this draft
        // rather than create another copy.
        setEditingId(id);
      }
      if (publishNow) await publishQuiz(id);
      cancelForm();
      quizzesApi.reload();
    } catch (err) {
      setActionError(err);
      quizzesApi.reload();
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(quizId) {
    const ok = window.confirm('Delete this quiz? A quiz that students have already taken cannot be deleted.');
    if (!ok) return;
    try {
      await deleteQuiz(quizId);
      quizzesApi.reload();
    } catch (err) {
      setActionError(err);
    }
  }

  if (subjectsApi.loading || quizzesApi.loading) {
    return (
      <AppLayout role="teacher">
        <QuizCreateEditSkeleton />
      </AppLayout>
    );
  }

  // A failed refresh keeps the last data, and must not replace an open form.
  if ((subjectsApi.error && !subjectsApi.data) || (quizzesApi.error && !quizzesApi.data)) {
    return (
      <AppLayout role="teacher">
        <ErrorState
          message={subjectsApi.error?.message || quizzesApi.error?.message}
          onRetry={() => (subjectsApi.error ? subjectsApi.reload() : quizzesApi.reload())}
        />
      </AppLayout>
    );
  }

  const subjects = subjectsApi.data || [];
  const quizzes = quizzesApi.data || [];

  return (
    <AppLayout role="teacher">
      <header className="mb-sp-lg flex items-start justify-between">
        <div>
          <h1 className="font-headline-lg text-headline-lg text-on-background">
            {formOpen ? (editingId ? 'Edit Quiz' : 'Create Quiz') : 'Quizzes'}
          </h1>
          <p className="font-body-md text-body-md text-secondary mt-1">
            {formOpen
              ? 'Author manually or generate a draft from your uploaded materials.'
              : 'All students in a subject take the same published quiz.'}
          </p>
        </div>
        {!formOpen && (
          <button
            onClick={openCreate}
            className="h-10 px-6 bg-primary text-on-primary rounded-full font-label-md text-label-md flex items-center gap-2 hover:scale-95 transition-all duration-150 shadow-md shrink-0"
          >
            <span className="material-symbols-outlined text-[18px]">add</span>
            Create Quiz
          </button>
        )}
      </header>

      {actionError && (
        <div role="alert" className="mb-sp-md p-sp-md bg-error-container text-error rounded-2xl flex items-center justify-between font-label-md">
          <span>{actionError.message}</span>
          <button onClick={() => setActionError(null)} className="hover:opacity-75" aria-label="Dismiss error">
            <span className="material-symbols-outlined text-[18px]">close</span>
          </button>
        </div>
      )}

      {!formOpen ? (
        /* ── Quiz list (teacher view) ── */
        quizzes.length === 0 ? (
          <EmptyState
            icon="quiz"
            title="No quizzes yet"
            description="Create your first quiz manually or with AI assistance."
          />
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-gutter">
            {quizzes.map((quiz) => {
              const isOwn = quiz.teacherId === user?.id;
              const badge = STATUS_BADGE[quiz.status] ?? STATUS_BADGE.draft;
              const subjectName = subjects.find((s) => s.subjectId === quiz.subjectId)?.name || 'Unknown';
              return (
                <div key={quiz.id} className="bg-white rounded-2xl ambient-shadow card-hover p-sp-md flex flex-col gap-3">
                  <div className="flex items-center justify-between">
                    <span className="font-label-sm text-label-sm text-secondary uppercase tracking-wider">{subjectName}</span>
                    <span className={cn('px-2 py-0.5 rounded-full text-[11px] font-bold', badge.cls)}>{badge.label}</span>
                  </div>
                  <h3 className="font-headline-md text-[18px] text-on-background">{quiz.topic}</h3>
                  <div className="flex items-center gap-4 text-secondary font-label-sm text-label-sm">
                    <span className="flex items-center gap-1">
                      <span className="material-symbols-outlined text-[16px]">help_outline</span>
                      {quiz.questionCount} questions
                    </span>
                    <span className="flex items-center gap-1">
                      <span className="material-symbols-outlined text-[16px]">source</span>
                      {quiz.source === 'ai_generated' ? 'AI' : 'Manual'}
                    </span>
                    {quiz.timeLimitSeconds && (
                      <span className="flex items-center gap-1">
                        <span className="material-symbols-outlined text-[16px]">timer</span>
                        {Math.round(quiz.timeLimitSeconds / 60) || '<1'} min
                      </span>
                    )}
                  </div>
                  {/* Only the author can change a quiz; the API enforces this too. */}
                  {!isOwn ? (
                    <p className="mt-auto pt-1 font-label-sm text-label-sm text-secondary">By {quiz.teacherName || 'a co-teacher'}</p>
                  ) : (
                  <div className="flex gap-2 mt-auto pt-1">
                    <button
                      onClick={() => openEdit(quiz.id)}
                      className="flex-1 h-9 rounded-lg border border-outline-variant text-secondary font-label-md text-label-md hover:bg-surface-container-low transition-colors"
                    >
                      Edit
                    </button>
                    {quiz.status === 'draft' && (
                      <button
                        onClick={() => {
                          setActionError(null);
                          publishQuiz(quiz.id)
                            .then(() => quizzesApi.reload())
                            .catch((err) => setActionError(err));
                        }}
                        className="flex-1 h-9 rounded-lg bg-primary text-on-primary font-label-md text-label-md hover:scale-[0.98] transition-all"
                      >
                        Publish
                      </button>
                    )}
                    <button
                      onClick={() => handleDelete(quiz.id)}
                      className="p-2 rounded-lg text-outline hover:text-error hover:bg-error-container transition-colors"
                      aria-label={`Delete ${quiz.topic}`}
                    >
                      <span className="material-symbols-outlined text-[18px]">delete</span>
                    </button>
                  </div>
                  )}
                </div>
              );
            })}
          </div>
        )
      ) : (
        /* ── Create/Edit form ── */
        <>
          {/* Quiz meta */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-sp-md mb-sp-lg">
            <div>
              <label htmlFor="quiz-title" className="font-label-sm text-label-sm text-secondary uppercase tracking-wider block mb-1">Quiz Title</label>
              <input
                id="quiz-title"
                maxLength={200}
                type="text"
                className="w-full border border-outline-variant rounded-xl px-sp-md py-sp-sm font-body-md text-body-md outline-none focus:border-primary transition-colors"
                placeholder="e.g. Sorting Algorithms Quiz"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </div>
            <div>
              <label htmlFor="quiz-subject" className="font-label-sm text-label-sm text-secondary uppercase tracking-wider block mb-1">Subject</label>
              <select
                id="quiz-subject"
                className="w-full border border-outline-variant rounded-xl px-sp-md py-sp-sm font-body-md text-body-md outline-none focus:border-primary transition-colors bg-white disabled:opacity-50 disabled:cursor-not-allowed"
                value={subjectId}
                onChange={(e) => setSubjectId(e.target.value)}
                disabled={!!editingId}
              >
                {subjects.map((s) => (
                  <option key={s.subjectId} value={s.subjectId}>{s.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="quiz-time-limit" className="font-label-sm text-label-sm text-secondary uppercase tracking-wider block mb-1">Time limit (minutes)</label>
              <input
                id="quiz-time-limit"
                type="number"
                min="1"
                max={MAX_TIME_LIMIT_MINUTES}
                step="any"
                className="w-full border border-outline-variant rounded-xl px-sp-md py-sp-sm font-body-md text-body-md outline-none focus:border-primary transition-colors"
                placeholder="No limit"
                value={timeLimit}
                onChange={(e) => setTimeLimit(e.target.value)}
              />
            </div>
          </div>

          {/* Mode tabs */}
          <div className="flex gap-2 border-b border-outline-variant mb-sp-lg">
            {[
              { id: 'manual', label: 'Manual', icon: 'edit' },
              { id: 'ai', label: 'AI-Assisted', icon: 'auto_awesome' },
            ].map((tab) => (
              <button
                key={tab.id}
                onClick={() => setMode(tab.id)}
                className={cn(
                  'flex items-center gap-2 px-sp-md py-sp-sm rounded-t-xl font-label-md text-label-md transition-all -mb-px',
                  mode === tab.id
                    ? 'text-primary bg-primary-fixed/30 border-b-2 border-primary'
                    : 'text-secondary hover:bg-surface-container-low'
                )}
              >
                <span className="material-symbols-outlined text-[18px]">{tab.icon}</span>
                {tab.label}
              </button>
            ))}
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-sp-lg">
            {/* Questions panel */}
            <div className="lg:col-span-2 space-y-sp-md">
              {mode === 'ai' ? (
                <div className="bg-white rounded-2xl p-sp-md border border-outline-variant space-y-sp-md">
                  <div className="flex items-center gap-2 mb-2">
                    <span className="material-symbols-outlined text-primary" style={{ fontVariationSettings: "'FILL' 1" }}>auto_awesome</span>
                    <h3 className="font-headline-md text-headline-md text-on-background">AI-Assisted Generation</h3>
                  </div>
                  <p className="font-body-md text-body-md text-secondary">
                    Select your uploaded materials on the right. ExamAI will generate a draft quiz — then switch to Manual mode to review and edit.
                  </p>
                  <button
                    onClick={runAIGenerate}
                    disabled={!selectedMats.size || generating}
                    className="h-12 px-8 bg-primary text-on-primary rounded-xl font-label-md text-label-md hover:scale-[0.98] transition-all disabled:opacity-40 flex items-center gap-2"
                  >
                    {generating ? (
                      <>
                        <div className="w-4 h-4 border-2 border-on-primary/30 border-t-on-primary rounded-full animate-spin" />
                        Generating…
                      </>
                    ) : (
                      <>
                        <span className="material-symbols-outlined text-[18px]">auto_awesome</span>
                        Generate Draft ({selectedMats.size} material{selectedMats.size !== 1 ? 's' : ''})
                      </>
                    )}
                  </button>
                </div>
              ) : (
                <>
                  {questions.map((q, i) => (
                    <QuestionEditor
                      key={q.id}
                      question={q}
                      index={i}
                      onChange={(updated) => updateQuestion(i, updated)}
                      onDelete={() => deleteQuestion(i)}
                    />
                  ))}
                  <button
                    onClick={addQuestion}
                    className="w-full h-12 rounded-2xl border-2 border-dashed border-outline-variant text-secondary font-label-md text-label-md hover:border-primary hover:text-primary transition-all flex items-center justify-center gap-2"
                  >
                    <span className="material-symbols-outlined">add</span>
                    Add Question
                  </button>
                </>
              )}
            </div>

            {/* Materials selector for AI mode */}
            <div>
              <h3 className="font-label-md text-label-md font-bold uppercase tracking-wider text-secondary mb-sp-md">Source Materials</h3>
              <div className="bg-white rounded-2xl border border-outline-variant p-sp-md space-y-2">
                {materialsApi.loading ? (
                  <p className="text-secondary font-label-sm text-label-sm py-2">Loading materials…</p>
                ) : materialsApi.error ? (
                  <ErrorState message={materialsApi.error.message} onRetry={materialsApi.reload} />
                ) : readyMaterials.length === 0 ? (
                  <p className="text-on-surface-variant font-label-sm text-label-sm py-2">
                    No ready materials for this subject. Upload some in Resources first.
                  </p>
                ) : (
                  readyMaterials.map((mat) => (
                    <label key={mat.id} className="flex items-center gap-3 p-2 rounded-xl cursor-pointer hover:bg-surface-container-low transition-colors">
                      <input
                        type="checkbox"
                        className="accent-primary w-4 h-4 rounded"
                        checked={selectedMats.has(mat.id)}
                        onChange={() => toggleMaterial(mat.id)}
                      />
                      <div className="min-w-0">
                        <p className="font-label-md text-label-md text-on-surface truncate max-w-[180px]">{mat.name}</p>
                        <p className="text-[11px] text-secondary uppercase">{mat.fileType}</p>
                      </div>
                    </label>
                  ))
                )}
              </div>
              <p className="font-label-sm text-label-sm text-secondary mt-2 text-center">
                {mode === 'ai' ? 'Select materials to generate from' : 'Materials used for AI generation'}
              </p>
            </div>
          </div>

          {/* Form actions */}
          <div className="flex justify-end gap-3 mt-sp-lg">
            <button
              onClick={cancelForm}
              disabled={saving}
              className="h-10 px-5 rounded-xl border border-outline-variant text-secondary font-label-md text-label-md hover:bg-surface-container-low transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={saveDraft}
              disabled={saving}
              className="h-10 px-5 rounded-xl border border-outline-variant text-secondary font-label-md text-label-md hover:bg-surface-container-low transition-colors"
            >
              {editingId ? 'Save' : 'Save Draft'}
            </button>
            <button
              onClick={publish}
              disabled={saving}
              className="h-10 px-5 rounded-xl bg-primary text-on-primary font-label-md text-label-md hover:scale-[0.98] transition-all"
            >
              {saving ? 'Saving…' : 'Publish'}
            </button>
          </div>
        </>
      )}
    </AppLayout>
  );
}
