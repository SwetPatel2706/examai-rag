import { request } from './client';
import { invalidate } from '@/lib/apiCache';

/**
 * Drop cached GET data that teacher quiz authoring makes stale: quiz lists
 * and the subject-overview bundle, plus teacher dashboard aggregates.
 */
function invalidateQuizData() {
  invalidate(['quizzes']);
  invalidate(['subjects']);
  invalidate(['teacher', 'dashboard-stats']);
}

// ── Quiz summaries / detail ────────────────────────────────────────────────

export function mapQuizSummary(q) {
  return {
    id: q.id,
    subjectId: q.subject_id,
    teacherId: q.teacher_id,
    teacherName: q.teacher_name ?? null,
    topic: q.topic,
    source: q.source,
    status: q.status,
    timeLimitSeconds: q.time_limit_seconds ?? null,
    questionCount: q.question_count ?? 0,
    createdAt: q.created_at,
  };
}

/** GET /api/quizzes — role-aware: teacher sees drafts+published, student published only. */
export async function listQuizzes(subjectId) {
  const data = await request('/api/quizzes', { params: subjectId ? { subject_id: subjectId } : undefined });
  return (data || []).map(mapQuizSummary);
}

function mapQuizDetail(data) {
  return {
    id: data.id,
    subjectId: data.subject_id,
    teacherId: data.teacher_id,
    teacherName: data.teacher_name ?? null,
    topic: data.topic,
    source: data.source,
    status: data.status,
    timeLimitSeconds: data.time_limit_seconds ?? null,
    questionCount: data.question_count ?? data.questions?.length ?? 0,
    started: data.started ?? false,
    createdAt: data.created_at,
    questions: (data.questions || []).map((q) => ({
      id: q.id,
      stem: q.question_text,
      options: q.options,
      correct: q.correct_option ?? null,
      topicTag: q.topic_tag ?? null,
      difficulty: q.difficulty ?? null,
    })),
  };
}

/**
 * GET /api/quizzes/:id — role-aware. A student gets no correct answers, and no
 * questions until they have started the quiz.
 */
export async function getQuiz(id) {
  return mapQuizDetail(await request(`/api/quizzes/${id}`));
}

// ── Teacher authoring ──────────────────────────────────────────────────────

function toQuestionInput(q) {
  // The editor stores `correct` as a 0-based option index; the backend
  // grades on the option TEXT, so resolve the index to the actual option
  // string. Only real numeric values (or non-empty numeric strings) are
  // treated as indexes; null, empty strings, and booleans pass through.
  const isIndex = typeof q.correct === 'number' || (typeof q.correct === 'string' && q.correct.trim() !== '');
  const correctIndex = isIndex ? Number(q.correct) : NaN;
  const correctOption =
    Number.isInteger(correctIndex) && correctIndex >= 0 && correctIndex < q.options.length
      ? q.options[correctIndex]
      : q.correct;
  return {
    question_text: q.stem,
    options: q.options,
    correct_option: correctOption,
    topic_tag: q.topicTag ?? null,
    difficulty: q.difficulty ?? 'medium',
  };
}

/** POST /api/quizzes — creates a draft. */
export async function createQuiz({ subjectId, topic, source = 'manual', timeLimitSeconds, questions }) {
  const data = await request('/api/quizzes', {
    method: 'POST',
    body: {
      subject_id: subjectId,
      topic,
      source,
      time_limit_seconds: timeLimitSeconds ?? null,
      questions: questions.map(toQuestionInput),
    },
  });
  invalidateQuizData();
  return data.id;
}

/** PATCH /api/quizzes/:id — update a draft in place. */
export async function updateQuiz(id, { topic, timeLimitSeconds, questions } = {}) {
  const body = {};
  if (topic !== undefined) body.topic = topic;
  if (timeLimitSeconds !== undefined) body.time_limit_seconds = timeLimitSeconds;
  if (questions !== undefined) body.questions = questions.map(toQuestionInput);
  const result = await request(`/api/quizzes/${id}`, { method: 'PATCH', body });
  invalidateQuizData();
  return result;
}

/** DELETE /api/quizzes/:id */
export async function deleteQuiz(id) {
  const result = await request(`/api/quizzes/${id}`, { method: 'DELETE' });
  invalidateQuizData();
  return result;
}

/** POST /api/quizzes/:id/publish */
export async function publishQuiz(id) {
  const result = await request(`/api/quizzes/${id}/publish`, { method: 'POST' });
  invalidateQuizData();
  return result;
}

/** POST /api/quiz/generate — AI draft, not persisted. */
export async function generateQuiz({ subjectId, materialIds, topic, questionCount = 10 }) {
  const data = await request('/api/quiz/generate', {
    method: 'POST',
    body: {
      subject_id: subjectId,
      material_ids: materialIds,
      topic,
      question_count: questionCount,
    },
  });
  return (data.questions || []).map((q) => ({
    stem: q.question_text,
    options: q.options,
    correct: q.correct_option,
    topicTag: q.topic_tag ?? null,
    difficulty: q.difficulty ?? 'medium',
  }));
}

// ── Student attempts ───────────────────────────────────────────────────────

function mapAttempt(a) {
  return {
    id: a.id,
    quizId: a.quiz_id,
    studentId: a.student_id,
    quizTitle: a.quiz_title,
    subject: a.subject_name ?? null,
    answers: a.answers || {},
    score: a.score,
    correctCount: a.correct_count,
    totalQuestions: a.total_questions,
    weakTopics: (a.weak_topics || []).map((wt) => ({ topic: wt.topic, accuracy: wt.accuracy })),
    submittedAt: a.submitted_at,
    questions: (a.questions || []).map((q) => ({
      id: q.question_id,
      stem: q.question_text,
      options: q.options,
      correct: q.correct_option,
      selected: q.selected_option ?? null,
      isCorrect: q.is_correct,
    })),
  };
}

/**
 * POST /api/quizzes/:id/start — starts the clock, or resumes a running
 * session. `answers` maps questionId → option text; `secondsLeft` is null for
 * an untimed quiz.
 */
export async function startQuiz(id) {
  const data = await request(`/api/quizzes/${id}/start`, { method: 'POST' });
  invalidate(['quizzes', 'detail', id]);
  return { ...mapQuizDetail(data), answers: data.answers || {}, secondsLeft: data.seconds_left ?? null };
}

/** PATCH /api/quizzes/:id/session — autosave the answers so far. */
export async function saveQuizProgress(id, answers) {
  return request(`/api/quizzes/${id}/session`, { method: 'PATCH', body: { answers } });
}

/**
 * POST /api/quiz-attempts — submit answers.
 * `answers` maps questionId → option TEXT (the backend grades option strings).
 * Idempotent: resubmitting returns the existing attempt.
 */
export async function submitAttempt({ quizId, answers }) {
  const data = await request('/api/quiz-attempts', {
    method: 'POST',
    body: { quiz_id: quizId, answers },
  });
  // A new graded attempt changes attempt lists, quiz completion status,
  // student stats, subject progress, and class-wide teacher analytics — drop all of them.
  invalidate(['students', 'me', 'attempts']);
  invalidate(['students', 'me', 'stats']);
  invalidate(['students', 'me', 'subjects']);
  invalidate(['quizzes']);
  invalidate(['subjects']);
  invalidate(['analytics']);
  invalidate(['student-progress']);
  invalidate(['teacher', 'dashboard-stats']);
  return mapAttempt(data);
}

/** GET /api/quiz-attempts/:id — a single own attempt. */
export async function getAttempt(id) {
  const data = await request(`/api/quiz-attempts/${id}`);
  return mapAttempt(data);
}

/** GET /api/students/me/attempts — own attempts (newest first), optional quiz filter, paginated. */
export async function listMyAttempts({ quizId, page = 1, size = 100 } = {}) {
  const data = await request('/api/students/me/attempts', {
    params: { quiz_id: quizId, page, size },
  });
  return {
    items: (data.items || []).map(mapAttempt),
    total: data.total ?? 0,
    page: data.page ?? 1,
    pages: data.pages ?? 0,
    size: data.size ?? 0,
  };
}

/** The student's newest attempt at one quiz, or null when not taken yet. */
export async function getLatestAttempt(quizId) {
  const { items } = await listMyAttempts({ quizId });
  return [...items].sort((a, b) => new Date(b.submittedAt || 0) - new Date(a.submittedAt || 0))[0] ?? null;
}
