import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import QuizTaking from './QuizTaking';
import QuizResults from './QuizResults';
import useAuthStore from '@/store/authStore';
import { clear } from '@/lib/apiCache';
import { preloadRoute } from '@/lib/lazyRoutes';
import { jsonResponse } from '@/test/helpers';

const QUIZ = {
  id: 'q1', subject_id: 's1', teacher_id: 't1', topic: 'Cells', source: 'manual', status: 'published',
  time_limit_seconds: 120,
  questions: [
    { id: 'a', question_text: 'First?', options: ['yes', 'no'] },
    { id: 'b', question_text: 'Second?', options: ['up', 'down'] },
  ],
};
const attempt = (score) => ({
  id: 'at1', quiz_id: 'q1', student_id: 'u1', quiz_title: 'Cells', answers: {}, score, correct_count: 1, total_questions: 2,
  weak_topics: [], submitted_at: '2026-01-01T00:00:00Z',
  questions: [
    { question_id: 'a', question_text: 'First?', options: ['yes', 'no'], correct_option: 'yes', selected_option: 'yes', is_correct: true },
    { question_id: 'b', question_text: 'Second?', options: ['up', 'down'], correct_option: 'up', selected_option: null, is_correct: false },
  ],
});

let attempts;
let submissions;

function open(path) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/student/quiz/:id" element={<QuizTaking />} />
        <Route path="/student/quiz/:id/results" element={<QuizResults />} />
        <Route path="/student/quizzes" element={<p>Quiz list</p>} />
      </Routes>
    </MemoryRouter>
  );
}

const settle = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms));

beforeEach(() => {
  vi.useFakeTimers();
  clear();
  attempts = [];
  submissions = [];
  useAuthStore.setState({ user: { id: 'u1', role: 'student' }, role: 'student', accessToken: 't' });
  vi.stubGlobal('fetch', vi.fn(async (url, options) => {
    if (url.includes('/api/quiz-attempts')) {
      submissions.push(JSON.parse(options.body));
      return jsonResponse({ success: true, data: attempt(50) }, 201);
    }
    if (url.includes('/attempts')) {
      return jsonResponse({ success: true, data: { items: attempts, total: attempts.length, page: 1, pages: 1, size: 100 } });
    }
    return jsonResponse({ success: true, data: QUIZ });
  }));
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('QuizTaking', () => {
  it('counts down to a deadline even when timer ticks are delayed, then submits', async () => {
    open('/student/quiz/q1');
    await settle();
    expect(screen.getByText('02:00')).toBeInTheDocument();

    // A sleeping tab: 90 seconds pass, but only one tick runs.
    vi.setSystemTime(Date.now() + 89_000);
    await settle(1000);
    expect(screen.getByText('00:30')).toBeInTheDocument();

    await settle(30_000);
    expect(submissions).toHaveLength(1);
  });

  it('asks before submitting with unanswered questions', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    open('/student/quiz/q1');
    await settle();
    fireEvent.click(screen.getByRole('button', { name: /yes/ }));
    fireEvent.click(screen.getByRole('button', { name: /Next/ }));
    fireEvent.click(screen.getByRole('button', { name: /Submit/ }));
    expect(confirm.mock.calls[0][0]).toMatch(/^1 question is unanswered/);
    expect(submissions).toHaveLength(0);

    fireEvent.click(screen.getByRole('button', { name: /down/ }));
    fireEvent.click(screen.getByRole('button', { name: /Submit/ }));
    await settle();
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(submissions[0].answers).toEqual({ a: 'yes', b: 'down' });
  });

  it('sends a student who already took the quiz to their results', async () => {
    attempts = [attempt(50)];
    open('/student/quiz/q1');
    await settle();
    expect(screen.getByText('50%')).toBeInTheDocument();
    expect(screen.getByText('F')).toBeInTheDocument();
    expect(screen.getByText(/Not answered/)).toBeInTheDocument();
  });
});

describe('QuizResults', () => {
  it('renders the attempt after the page was prefetched on hover', async () => {
    attempts = [attempt(90)];
    vi.useRealTimers();
    await preloadRoute('/student/quiz/q1/results');
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    vi.useFakeTimers();
    open('/student/quiz/q1/results');
    await settle();
    expect(screen.getByText('90%')).toBeInTheDocument();
  });

  it('offers a way back when there is no attempt', async () => {
    open('/student/quiz/q1/results');
    await settle();
    fireEvent.click(screen.getByRole('button', { name: 'Back to Quizzes' }));
    expect(screen.getByText('Quiz list')).toBeInTheDocument();
  });
});
