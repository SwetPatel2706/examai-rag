import React from 'react';
import { useNavigate } from 'react-router-dom';
import AppLayout from '@/components/layout/AppLayout';
import { SectionHeader } from '@/components/ui/shared';
import { EmptyState, ErrorState } from '@/components/ui/states';
import { SkeletonCardGrid } from '@/components/ui/skeletons';
import { useApi } from '@/lib/useApi';
import { preloadStudentSiblingsIdle } from '@/lib/lazyRoutes';
import { runWhenIdle } from '@/lib/idlePrefetch';
import { listQuizzes, listMyAttempts } from '@/api/quizzes';
import { getStudentSubjects } from '@/api/analytics';
import { cn } from '@/lib/utils';
import { navigationIntentProps, navigateWithIntent } from '@/lib/navigationIntent';

const STATUS_CONFIG = {
  completed: { label: 'Completed', bg: 'bg-tertiary-fixed/30 text-tertiary', icon: 'check_circle' },
  in_progress: { label: 'In Progress', bg: 'bg-primary-fixed text-primary', icon: 'pending' },
  not_started: { label: 'Not Started', bg: 'bg-surface-container-high text-on-surface-variant', icon: 'radio_button_unchecked' },
};

function QuizCard({ quiz, onAction }) {
  const cfg = STATUS_CONFIG[quiz.status] ?? STATUS_CONFIG.not_started;
  const target = quiz.status === 'completed' ? `/student/quiz/${quiz.id}/results` : `/student/quiz/${quiz.id}`;
  return (
    <div className="bg-white rounded-2xl ambient-shadow card-hover p-sp-md flex flex-col gap-3">
      {/* Subject + Status */}
      <div className="flex items-center justify-between">
        <span className="font-label-sm text-label-sm text-secondary uppercase tracking-wider">{quiz.subject}</span>
        <span className={cn('flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold', cfg.bg)}>
          <span aria-hidden="true" className="material-symbols-outlined text-[14px]">{cfg.icon}</span>
          {cfg.label}
        </span>
      </div>

      {/* Title */}
      <h3 className="font-headline-md text-[18px] text-on-background">{quiz.title}</h3>

      {/* Meta */}
      <div className="flex items-center gap-4 text-secondary font-label-sm text-label-sm">
        <span className="flex items-center gap-1">
          <span aria-hidden="true" className="material-symbols-outlined text-[16px]">help_outline</span>
          {quiz.questions} questions
        </span>
        <span className="flex items-center gap-1">
          <span aria-hidden="true" className="material-symbols-outlined text-[16px]">person</span>
          {quiz.teacher}
        </span>
      </div>

      {quiz.status === 'completed' && quiz.score !== null && (
        <p className="font-label-md text-label-md text-tertiary font-bold">Score: {quiz.score}%</p>
      )}

      {/* Action */}
      <button
        {...navigationIntentProps(target)}
        onClick={() => onAction(quiz)}
        className={cn(
          'mt-auto h-10 rounded-xl font-label-md text-label-md transition-all hover:scale-[0.98]',
          quiz.status === 'completed'
            ? 'bg-surface-container-high text-on-surface-variant hover:bg-surface-container'
            : 'bg-primary text-on-primary'
        )}
      >
        {quiz.status === 'completed' ? 'View Results' : 'Start Quiz'}
      </button>
    </div>
  );
}

export default function Quizzes() {
  const navigate = useNavigate();

  const quizzesApi = useApi(listQuizzes, [], { key: ['quizzes', 'all'], staleMs: 30_000 });
  const attemptsApi = useApi(listMyAttempts, [], { key: ['students', 'me', 'attempts', 'all'], staleMs: 30_000 });
  const subjectsApi = useApi(getStudentSubjects, [], { key: ['students', 'me', 'subjects'], staleMs: 60_000 });

  // Sibling defaults (dashboard, materials, flashcards, chat) were warmed at
  // login; re-warm idly so a deep link straight here still fills them.
  React.useEffect(() => {
    runWhenIdle(() => preloadStudentSiblingsIdle());
  }, []);

  const loading = quizzesApi.loading || attemptsApi.loading || subjectsApi.loading;
  const error = quizzesApi.error || attemptsApi.error || subjectsApi.error;
  const reload = () => {
    quizzesApi.reload();
    attemptsApi.reload();
    subjectsApi.reload();
  };

  function handleAction(quiz) {
    if (quiz.status === 'completed') {
      navigateWithIntent(navigate, `/student/quiz/${quiz.id}/results`);
    } else {
      navigateWithIntent(navigate, `/student/quiz/${quiz.id}`);
    }
  }

  if (loading) {
    return (
      <AppLayout role="student">
        <div className="space-y-sp-lg">
          <SkeletonCardGrid count={6} cardClassName="h-52" />
        </div>
      </AppLayout>
    );
  }

  if (error) {
    return (
      <AppLayout role="student">
        <ErrorState message={error.message} onRetry={reload} />
      </AppLayout>
    );
  }

  const subjectNames = new Map((subjectsApi.data || []).map((s) => [s.subjectId, s.name]));
  const attemptsByQuiz = new Map();
  for (const attempt of attemptsApi.data?.items || []) {
    const previous = attemptsByQuiz.get(attempt.quizId);
    if (!previous || new Date(attempt.submittedAt || 0) > new Date(previous.submittedAt || 0)) attemptsByQuiz.set(attempt.quizId, attempt);
  }

  const quizCards = (quizzesApi.data || []).map((quiz) => {
    const attempt = attemptsByQuiz.get(quiz.id);
    return {
      id: quiz.id,
      title: quiz.topic,
      subject: subjectNames.get(quiz.subjectId) || 'Unknown',
      teacher: quiz.teacherName || '—',
      questions: quiz.questionCount,
      status: attempt ? 'completed' : 'not_started',
      score: attempt ? attempt.score : null,
    };
  });

  return (
    <AppLayout role="student">
      <header className="mb-sp-xl">
        <h1 className="font-headline-lg text-headline-lg text-on-background">Available Quizzes</h1>
        <p className="font-body-md text-body-md text-secondary mt-1">
          Teacher-authored quizzes across all your enrolled subjects.
        </p>
      </header>

      <SectionHeader title={`All Quizzes (${quizCards.length})`} />
      {quizCards.length === 0 ? (
        <EmptyState
          icon="quiz"
          title="No quizzes available"
          description="Your teachers haven't published any quizzes for your subjects yet."
        />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-gutter">
          {quizCards.map((quiz) => (
            <QuizCard key={quiz.id} quiz={quiz} onAction={handleAction} />
          ))}
        </div>
      )}
    </AppLayout>
  );
}
