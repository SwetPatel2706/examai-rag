import React, { useState, useEffect, useRef, useCallback } from 'react';
import { Link, Navigate, useParams, useNavigate } from 'react-router-dom';
import { LoadingState, ErrorState } from '@/components/ui/states';
import { getLatestAttempt, getQuiz, saveQuizProgress, startQuiz, submitAttempt } from '@/api/quizzes';
import { useApi } from '@/lib/useApi';
import { useAutosave } from '@/lib/useAutosave';

function formatTime(secs) {
  const m = Math.floor(secs / 60).toString().padStart(2, '0');
  const s = (secs % 60).toString().padStart(2, '0');
  return `${m}:${s}`;
}

function formatLimit(secs) {
  if (!secs) return 'No time limit';
  const minutes = Math.round(secs / 60);
  return minutes < 1 ? `${secs} seconds` : `${minutes} minute${minutes === 1 ? '' : 's'}`;
}

function FullPage({ children }) {
  return <div className="min-h-screen bg-surface flex items-center justify-center px-sp-md">{children}</div>;
}

export default function QuizTaking() {
  const { id } = useParams();
  // Keyed: the route param can change while the component instance is reused,
  // and a new quiz must not inherit the previous one's session.
  return <QuizEntry key={id} id={id} />;
}

/** Decides between results, the start screen and the running quiz. */
function QuizEntry({ id }) {
  const [session, setSession] = useState(null);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState(null);

  const quizApi = useApi(() => getQuiz(id), [id], { key: ['quizzes', 'detail', id], staleMs: 60_000 });
  // One attempt per quiz: the API returns the original attempt for a second
  // submission, so letting a student retake it would discard their answers.
  // A failed check does not block the quiz.
  const attemptApi = useApi(
    () => getLatestAttempt(id),
    [id],
    { key: ['students', 'me', 'attempts', 'quiz', id], staleMs: 30_000 }
  );

  const start = useCallback(async () => {
    setStarting(true);
    setStartError(null);
    try {
      setSession(await startQuiz(id));
    } catch (err) {
      setStartError(err);
    } finally {
      setStarting(false);
    }
  }, [id]);

  // Already running, e.g. after a reload: the clock did not stop, so go
  // straight back in.
  const resume = !attemptApi.loading && !attemptApi.data && quizApi.data?.started;
  useEffect(() => {
    if (resume) start();
  }, [resume, start]);

  if (session) return <QuizSession id={id} session={session} />;
  if (attemptApi.data) return <Navigate to={`/student/quiz/${id}/results`} replace />;

  const quiz = quizApi.data;
  if (!quiz && quizApi.error) {
    return <FullPage><ErrorState message={quizApi.error.message} onRetry={quizApi.reload} /></FullPage>;
  }
  if (resume && startError) {
    return <FullPage><ErrorState message={startError.message} onRetry={start} /></FullPage>;
  }
  if (!quiz || attemptApi.loading || resume) {
    return <FullPage><LoadingState label="Loading quiz…" /></FullPage>;
  }

  return (
    <FullPage>
      <main className="w-full max-w-lg bg-white rounded-2xl ambient-shadow p-sp-xl">
        <h1 className="font-headline-lg text-headline-lg text-on-background">{quiz.topic}</h1>
        <p className="mt-2 font-label-md text-label-md text-secondary">
          {quiz.questionCount} question{quiz.questionCount === 1 ? '' : 's'} · {formatLimit(quiz.timeLimitSeconds)}
        </p>
        <ul className="mt-sp-md space-y-1 list-disc pl-5 font-body-md text-body-md text-on-surface">
          {quiz.timeLimitSeconds && <li>The timer starts when you press Start and keeps running if you leave.</li>}
          <li>Your answers are saved as you go.</li>
          <li>You can take this quiz once.</li>
        </ul>
        {startError && (
          <p role="alert" className="mt-sp-md p-3 rounded-xl bg-error-container text-error font-label-md text-label-md">
            {startError.message}
          </p>
        )}
        <div className="mt-sp-lg flex items-center gap-3">
          <button
            type="button"
            onClick={start}
            disabled={starting}
            className="h-10 px-6 rounded-xl bg-primary text-on-primary font-label-md text-label-md hover:scale-95 transition-all disabled:opacity-40"
          >
            {starting ? 'Starting…' : 'Start quiz'}
          </button>
          <Link to="/student/quizzes" className="h-10 px-4 inline-flex items-center rounded-xl text-secondary font-label-md text-label-md hover:bg-surface-container-low">
            Not now
          </Link>
        </div>
      </main>
    </FullPage>
  );
}

// No sidebar — minimal chrome per agents.md spec for quiz-taking focus
function QuizSession({ id, session: quiz }) {
  const navigate = useNavigate();
  const [submitError, setSubmitError] = useState(null);
  const [current, setCurrent] = useState(0);
  const [answers, setAnswers] = useState(quiz.answers); // { questionId: option text }
  const [submitting, setSubmitting] = useState(false);
  const submittedRef = useRef(false);

  // Count down to a fixed deadline, so a throttled background tab cannot gain
  // time. The server keeps the real clock; this one only shows it.
  const [deadline] = useState(() => (quiz.secondsLeft === null ? null : Date.now() + quiz.secondsLeft * 1000));
  const [timeLeft, setTimeLeft] = useState(quiz.secondsLeft);
  useEffect(() => {
    if (deadline === null) return undefined;
    const tick = () => setTimeLeft(Math.max(0, Math.ceil((deadline - Date.now()) / 1000)));
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [deadline]);

  // Trying again cannot help when the server refuses, e.g. with 409 because the
  // quiz is over (submitted elsewhere, or out of time).
  const { status: saveStatus, stop: stopSaving } = useAutosave(answers, (value) => saveQuizProgress(id, value), {
    shouldRetry: (err) => !(err.status >= 400 && err.status < 500) || err.status === 408 || err.status === 429,
  });

  const submitQuiz = useCallback(async () => {
    if (submittedRef.current) return;
    submittedRef.current = true;
    setSubmitting(true);
    setSubmitError(null);
    try {
      const attempt = await submitAttempt({ quizId: id, answers });
      stopSaving();
      navigate(`/student/quiz/${id}/results`, { state: { attempt } });
    } catch (err) {
      submittedRef.current = false;
      setSubmitting(false);
      setSubmitError(err);
    }
  }, [answers, id, navigate, stopSaving]);

  // Submit by itself once; if that fails the banner offers a retry.
  const autoSubmittedRef = useRef(false);
  useEffect(() => {
    if (timeLeft !== 0 || autoSubmittedRef.current) return;
    autoSubmittedRef.current = true;
    submitQuiz();
  }, [timeLeft, submitQuiz]);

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

  function selectOption(option) {
    setAnswers((prev) => ({ ...prev, [question.id]: option }));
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
          <span role="status" className={`font-label-sm text-label-sm ${saveStatus === 'failed' ? 'text-error' : 'text-secondary'}`}>
            {saveStatus === 'failed' ? 'Not saved' : saveStatus === 'saving' ? 'Saving…' : 'Saved'}
          </span>
          {timeLeft !== null && (
            <div className={`flex items-center gap-2 px-4 py-2 rounded-full font-label-md text-label-md font-bold ${isUrgent ? 'bg-error-container text-error' : 'bg-primary-fixed text-primary'}`}>
              <span aria-hidden="true" className="material-symbols-outlined text-[18px]">timer</span>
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
              const selected = answers[question.id] === opt;
              return (
                <button
                  key={idx}
                  onClick={() => selectOption(opt)}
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
          <span aria-hidden="true" className="material-symbols-outlined text-[18px]">arrow_back</span>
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
            <span aria-hidden="true" className="material-symbols-outlined text-[18px]">check</span>
          </button>
        ) : (
          <button
            onClick={() => setCurrent((c) => c + 1)}
            disabled={submitting}
            className="flex items-center gap-2 px-6 h-10 rounded-xl bg-primary text-on-primary font-label-md text-label-md hover:scale-95 transition-all"
          >
            Next
            <span aria-hidden="true" className="material-symbols-outlined text-[18px]">arrow_forward</span>
          </button>
        )}
      </footer>
    </div>
  );
}
