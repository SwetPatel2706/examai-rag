import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AppRoutes } from '@/App';
import { clear } from '@/lib/apiCache';
import useAuthStore from '@/store/authStore';
import { jsonResponse } from '@/test/helpers';

const STUDENT = { id: 'u1', email: 's@test.edu', role: 'student', name: 'Sam' };
const TEACHER = { id: 't1', email: 't@test.edu', role: 'teacher', name: 'Dr Lee' };
const ADMIN = { id: 'a1', email: 'admin@examai.local', role: 'admin', name: 'Admin' };

function stubApi({ profile, subjects = [], stats = {}, teacherSubjects = [], dashboardStats = {}, refresh }) {
  const handler = vi.fn(async (url) => {
    if (url.includes('/api/auth/refresh')) {
      if (refresh) return jsonResponse(refresh, 200);
      return jsonResponse({ success: false, error: { code: 'NO_SESSION' } }, 401);
    }
    if (url.includes('/api/auth/me')) return jsonResponse({ success: true, data: profile });
    if (url.includes('/api/students/me/subjects')) return jsonResponse({ success: true, data: subjects });
    if (url.includes('/api/students/me/stats')) return jsonResponse({ success: true, data: stats });
    if (url.includes('/api/teachers/me/subjects')) return jsonResponse({ success: true, data: teacherSubjects });
    if (url.includes('/api/teacher/dashboard-stats')) return jsonResponse({ success: true, data: dashboardStats });
    if (url.includes('/api/admin/users')) {
      return jsonResponse({ success: true, data: { items: [], total: 0, page: 1, pages: 0, size: 100 } });
    }
    if (url.includes('/api/admin/subjects')) return jsonResponse({ success: true, data: [] });
    return jsonResponse({ success: true, data: null });
  });
  vi.stubGlobal('fetch', handler);
  return handler;
}

function studentSubjects() {
  return [{ subject_id: 's1', name: 'Algorithms', teachers: [], progress: 50 }];
}

function studentStats() {
  return { quizzes_taken: 2, weak_topics_count: 1, avg_score: 75, recent_materials: [] };
}

beforeEach(() => {
  clear();
  useAuthStore.setState({ user: null, role: null, accessToken: null });
});

afterEach(() => vi.unstubAllGlobals());

describe('AppRoutes', () => {
  it('renders the student dashboard from a lazy route', async () => {
    useAuthStore.setState({ user: STUDENT, role: 'student', accessToken: 't' });
    stubApi({
      profile: STUDENT,
      subjects: studentSubjects(),
      stats: studentStats(),
    });

    render(
      <MemoryRouter initialEntries={['/student']}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(await screen.findByText('Welcome back')).toBeInTheDocument();
    expect(screen.getByText('Algorithms')).toBeInTheDocument();
    expect(screen.getAllByLabelText('Open navigation menu')).toHaveLength(1);
  });

  it('renders the teacher dashboard from a lazy route', async () => {
    useAuthStore.setState({ user: TEACHER, role: 'teacher', accessToken: 't' });
    stubApi({
      profile: TEACHER,
      teacherSubjects: [],
      dashboardStats: {
        active_students: 3,
        subject_materials: 5,
        quizzes_created: 2,
        avg_section_score: 70,
        grade_distribution: [],
        recent_activity: [],
      },
    });

    render(
      <MemoryRouter initialEntries={['/teacher']}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(await screen.findByText('Dashboard Overview')).toBeInTheDocument();
    // The whole name: teachers are stored with a title ("Dr. Alice Smith").
    expect(screen.getByText('Welcome back, Dr Lee')).toBeInTheDocument();
    // The closed drawer must not be reachable by keyboard.
    expect(document.querySelector('aside')).toHaveAttribute('inert');
  });

  it('redirects an unauthenticated visitor to login', async () => {
    stubApi({ profile: STUDENT, subjects: studentSubjects(), stats: studentStats() });

    render(
      <MemoryRouter initialEntries={['/student']}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(await screen.findByText('Welcome Back')).toBeInTheDocument();
  });

  it('redirects a student away from a teacher route', async () => {
    useAuthStore.setState({ user: STUDENT, role: 'student', accessToken: 't' });
    stubApi({ profile: STUDENT, subjects: studentSubjects(), stats: studentStats() });

    render(
      <MemoryRouter initialEntries={['/teacher']}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(await screen.findByText('Welcome back')).toBeInTheDocument();
    expect(screen.getByText('Algorithms')).toBeInTheDocument();
  });

  it('renders the admin users page for the admin role', async () => {
    useAuthStore.setState({ user: ADMIN, role: 'admin', accessToken: 't' });
    stubApi({ profile: ADMIN });

    render(
      <MemoryRouter initialEntries={['/admin/users']}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(await screen.findByRole('heading', { name: 'Users' })).toBeInTheDocument();
  });

  it('renders the admin subjects and membership pages', async () => {
    useAuthStore.setState({ user: ADMIN, role: 'admin', accessToken: 't' });
    stubApi({ profile: ADMIN });

    const { unmount } = render(
      <MemoryRouter initialEntries={['/admin/subjects']}>
        <AppRoutes />
      </MemoryRouter>
    );
    expect(await screen.findByRole('heading', { name: 'Subjects' })).toBeInTheDocument();
    unmount();

    render(
      <MemoryRouter initialEntries={['/admin/membership']}>
        <AppRoutes />
      </MemoryRouter>
    );
    expect(await screen.findByRole('heading', { name: 'Membership' })).toBeInTheDocument();
  });

  it('redirects /admin to the users page', async () => {
    useAuthStore.setState({ user: ADMIN, role: 'admin', accessToken: 't' });
    stubApi({ profile: ADMIN });

    render(
      <MemoryRouter initialEntries={['/admin']}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(await screen.findByRole('heading', { name: 'Users' })).toBeInTheDocument();
  });

  it('redirects a student away from the admin routes', async () => {
    useAuthStore.setState({ user: STUDENT, role: 'student', accessToken: 't' });
    stubApi({ profile: STUDENT, subjects: studentSubjects(), stats: studentStats() });

    render(
      <MemoryRouter initialEntries={['/admin/users']}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(await screen.findByText('Welcome back')).toBeInTheDocument();
  });

  it('shows a not-found page with a way home for an unknown address', async () => {
    useAuthStore.setState({ user: TEACHER, role: 'teacher', accessToken: 't' });
    stubApi({ profile: TEACHER });
    render(
      <MemoryRouter initialEntries={['/teacher/nope']}>
        <AppRoutes />
      </MemoryRouter>
    );
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to home' })).toHaveAttribute('href', '/teacher');
  });

  it('does not restore the session again when the token is refreshed', async () => {
    useAuthStore.setState({ user: STUDENT, role: 'student', accessToken: 't' });
    const fetch = stubApi({ profile: STUDENT, subjects: studentSubjects(), stats: studentStats() });
    render(
      <MemoryRouter initialEntries={['/student']}>
        <AppRoutes />
      </MemoryRouter>
    );
    await screen.findByText('Welcome back');
    const meCalls = () => fetch.mock.calls.filter(([url]) => url.includes('/api/auth/me')).length;
    expect(meCalls()).toBe(1);
    await act(async () => useAuthStore.getState().setAccessToken('t2'));
    expect(meCalls()).toBe(1);
  });

  it('highlights only the open page in the sidebar', async () => {
    useAuthStore.setState({ user: ADMIN, role: 'admin', accessToken: 't' });
    stubApi({ profile: ADMIN });
    render(
      <MemoryRouter initialEntries={['/admin/subjects']}>
        <AppRoutes />
      </MemoryRouter>
    );
    await screen.findByRole('heading', { name: 'Subjects' });
    expect(screen.getAllByRole('link', { current: 'page', hidden: true })).toHaveLength(1);
  });

  it('keeps Home unhighlighted on other student pages', async () => {
    useAuthStore.setState({ user: STUDENT, role: 'student', accessToken: 't' });
    stubApi({ profile: STUDENT, subjects: studentSubjects(), stats: studentStats() });
    render(
      <MemoryRouter initialEntries={['/student/materials']}>
        <AppRoutes />
      </MemoryRouter>
    );
    await screen.findByRole('heading', { name: 'Resources' });
    const current = screen.getAllByRole('link', { current: 'page', hidden: true });
    expect(current.map((link) => link.getAttribute('href'))).toEqual(['/student/materials']);
  });
});
