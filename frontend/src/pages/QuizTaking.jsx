import React, { useState, useEffect, useRef, useCallback } from 'react';
import { Navigate, useParams, useNavigate } from 'react-router-dom';
import { LoadingState, ErrorState } from '@/components/ui/states';
import { getLatestAttempt, getQuiz, submitAttempt } from '@/api/quizzes';
import { useApi } from '@/lib/useApi';

function formatTime(secs) {
  const m = Math.floor(secs / 60).toString().padStart(2, '0');
  const s = (secs % 60).toString().padStart(2, '0');
  return `${m}:${s}`;
}

// No sidebar — minimal chrome per agents.md spec for quiz-taking focus
export default function QuizTaking() {
  const { id } = useParams();
  const navigate = useNavigate();

  const [submitError, setSubmitError] = useState(null);
  const [current, setCurrent] = useState(0);
  const [answers, setAnswers] = useState({}); // { questionId: optionIndex }
  const [timeLeft, setTimeLeft] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const timerRef = useRef(null);
  const submittedRef = useRef(false);

  const { data: quiz, loading, error: loadError, reload } = useApi(
    () => getQuiz(id),
    [id],
    { key: ['quizzes', 'detail', id], staleMs: 60_000 }
  );

  // One attempt per quiz: the API returns the original attempt for a second
  // submission, so letting a student retake it would discard their answers.
  // A failed check does not block the quiz.
  const attemptApi = useApi(
    () => getLatestAttempt(id),
    [id],
    { key: ['students', 'me', 'attempts', 'quiz', id], staleMs: 30_000 }
  );

  // The route param can change while the component instance is reused
  // (e.g. /student/quiz/1 → /student/quiz/2). Reset the session state so the
  // new quiz starts clean and never inherits the previous quiz's index,
  // answers, or submission status.
  useEffect(() => {
    setCurrent(0);
    setAnswers({});
    setSubmitting(false);
    setSubmitError(null);
    submittedRef.current = false;
  }, [id]);

  // Count down to a fixed deadline, so a throttled background tab cannot gain
  // time. Keyed on the quiz id and limit rather than the quiz object: a
  // background revalidation returns a new object and must not restart it.
  const quizId = attemptApi.loading ? null : quiz?.id;
  const timeLimit = quiz?.timeLimitSeconds;
  useEffect(() => {
    if (!quizId || !timeLimit) {
      setTimeLeft(null);
      return undefined;
    }
    const deadline = Date.now() + timeLimit * 1000;
    const tick = () => setTimeLeft(Math.max(0, Math.ceil((deadline - Date.now()) / 1000)));
    tick();
    timerRef.current = setInterval(tick, 1000);
    return () => clearInterval(timerRef.current);
  }, [quizId, timeLimit]);

  const submitQuiz = useCallback(async () => {
    if (submittedRef.current || !quiz) return;
    submittedRef.current = true;
    clearInterval(timerRef.current);
    setSubmitting(true);
    setSubmitError(null);
    try {
      // Backend grades option TEXT strings — map { questionId: optionIndex } → text.
      const textAnswers = {};
      for (const [qid, idx] of Object.entries(answers)) {
        const question = quiz.questions.find((q) => q.id === qid);
        if (question && question.options[idx] !== undefined) textAnswers[qid] = question.options[idx];
      }
      const attempt = await submitAttempt({ quizId: id, answers: textAnswers });
      navigate(`/student/quiz/${id}/results`, { state: { attempt } });
    } catch (err) {
      submittedRef.current = false;
      setSubmitting(false);
      setSubmitError(err);
    }
  }, [quiz, answers, id, navigate]);

  useEffect(() => {
    if (timeLeft === 0 && quiz) submitQuiz();
  }, [timeLeft, quiz, submitQuiz]);

  if (loadError) {
    return (
      <div className="min-h-screen bg-surface flex items-center justify-center px-sp-md">
        <ErrorState message={loadError.message} onRetry={reload} />
      </div>
    );
  }

  if (attemptApi.data && !submitting) {
    return <Navigate to={`/student/quiz/${id}/results`} replace />;
  }

  if (loading || attemptApi.loading || !quiz) {
    return (
      <div className="min-h-screen bg-surface flex items-center justify-center">
        <LoadingState label="Loading quiz…" />
      </div>
    );
  }

  const question = quiz.questions[current];
  const total = quiz.questions.length;
  const progress = ((current + 1) / total) * 100;
  const isLast = current === total - 1;
  const isUrgent = timeLeft !== null && timeLeft < 60;

  const timeUp = timeLeft === 0;
  const unanswered = quiz.questions.filter((q) => answers[q.id] === undefined).length;

  function confirmAndSubmit() {
    if (unanswered > 0) {
      const noun = unanswered === 1 ? 'question is' : 'questions are';
      if (!window.confirm(`${unanswered} ${noun} unanswered and will be marked wrong. Submit anyway?`)) return;
    }
    submitQuiz();
  }

  function selectOption(idx) {
    setAnswers((prev) => ({ ...prev, [question.id]: idx }));
  }

  return (
    <div
      className="min-h-screen bg-surface flex flex-col"
      style={{ fontFamily: "'Geist Variable', sans-serif" }}
    >
      {/* Top bar */}
      <header className="h-16 bg-white border-b border-outline-variant flex items-center justify-between px-sp-xl shrink-0">
        <div>
          <h1 className="font-headline-md text-headline-md text-on-background">{quiz.topic}</h1>
        </div>
        <div className="flex items-center gap-sp-md">
          {timeLeft !== null && (
            <div className={`flex items-center gap-2 px-4 py-2 rounded-full font-label-md text-label-md font-bold ${isUrgent ? 'bg-error-container text-error' : 'bg-primary-fixed text-primary'}`}>
              <span className="material-symbols-outlined text-[18px]">timer</span>
              {formatTime(timeLeft)}
            </div>
          )}
          <span className="font-label-md text-label-md text-secondary">
            {current + 1} / {total}
          </span>
        </div>
      </header>

      {/* Progress bar */}
      <div className="w-full h-1 bg-surface-container-high shrink-0">
        <div className="bg-primary h-full transition-all duration-500" style={{ width: `${progress}%` }} />
      </div>

      {/* Question */}
      <main className="flex-1 flex items-center justify-center p-sp-lg">
        <div className="w-full max-w-2xl">
          <p className="font-label-sm text-label-sm text-secondary uppercase tracking-wider mb-sp-md">
            Question {current + 1} of {total}
          </p>
          <h2 className="font-headline-md text-headline-md text-on-background mb-sp-xl">
            {question.stem}
          </h2>

          <div className="space-y-3">
            {question.options.map((opt, idx) => {
              const selected = answers[question.id] === idx;
              return (
                <button
                  key={idx}
                  onClick={() => selectOption(idx)}
                  disabled={submitting || timeUp}
                  aria-pressed={selected}
                  className={`w-full text-left px-sp-md py-sp-md rounded-2xl border-2 transition-all duration-150 font-body-md text-body-md ${
                    selected
                      ? 'border-primary bg-primary-fixed text-primary font-semibold'
                      : 'border-outline-variant bg-white text-on-surface hover:border-primary/40 hover:bg-primary-fixed/10'
                  }`}
                >
                  <span className={`inline-flex w-7 h-7 rounded-full mr-3 items-center justify-center text-[13px] font-bold ${selected ? 'bg-primary text-on-primary' : 'bg-surface-container text-secondary'}`}>
                    {String.fromCharCode(65 + idx)}
                  </span>
                  {opt}
                </button>
              );
            })}
          </div>
        </div>
      </main>

      {/* Submission failure banner (distinct from loadError above) */}
      {submitError && (
        <div role="alert" className="px-sp-xl pt-2">
          <div className="bg-error-container text-error rounded-2xl px-sp-md py-sp-sm text-body-sm flex items-center justify-between gap-3">
            <span>Your answers could not be submitted: {submitError.message}</span>
            <button
              onClick={submitQuiz}
              className="shrink-0 h-9 px-4 rounded-lg bg-error text-on-error font-label-md text-label-md"
            >
              Retry
            </button>
          </div>
        </div>
      )}

      {/* Navigation footer */}
      <footer className="h-20 bg-white border-t border-outline-variant flex items-center justify-between px-sp-xl shrink-0">
        <button
          disabled={current === 0 || submitting}
          onClick={() => setCurrent((c) => c - 1)}
          className="flex items-center gap-2 px-6 h-10 rounded-xl border border-outline-variant text-secondary font-label-md text-label-md disabled:opacity-40 hover:bg-surface-container-low transition-colors"
        >
          <span className="material-symbols-outlined text-[18px]">arrow_back</span>
          Previous
        </button>

        {/* Dot indicators */}
        <div className="flex gap-2">
          {quiz.questions.map((q, i) => (
            <button
              key={q.id}
              onClick={() => setCurrent(i)}
              disabled={submitting}
              className={`w-2.5 h-2.5 rounded-full transition-all ${
                i === current ? 'bg-primary scale-125' : answers[q.id] !== undefined ? 'bg-tertiary' : 'bg-outline-variant'
              }`}
              title={`Question ${i + 1}`}
              aria-label={`Go to question ${i + 1}${answers[q.id] === undefined ? ' (unanswered)' : ''}`}
            />
          ))}
        </div>

        {isLast ? (
          <button
            onClick={confirmAndSubmit}
            disabled={submitting}
            className="flex items-center gap-2 px-6 h-10 rounded-xl bg-primary text-on-primary font-label-md text-label-md hover:scale-95 transition-all"
          >
            {submitting ? 'Submitting…' : 'Submit'}
            <span className="material-symbols-outlined text-[18px]">check</span>
          </button>
        ) : (
          <button
            onClick={() => setCurrent((c) => c + 1)}
            disabled={submitting}
            className="flex items-center gap-2 px-6 h-10 rounded-xl bg-primary text-on-primary font-label-md text-label-md hover:scale-95 transition-all"
          >
            Next
            <span className="material-symbols-outlined text-[18px]">arrow_forward</span>
          </button>
        )}
      </footer>
    </div>
  );
}
