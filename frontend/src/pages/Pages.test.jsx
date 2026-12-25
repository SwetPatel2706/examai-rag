import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom';
import Analytics from './Analytics';
import Chat from './Chat';
import FlashcardDecks from './FlashcardDecks';
import FlashcardStudy from './FlashcardStudy';
import QuizCreateEdit from './QuizCreateEdit';
import StudentMaterials from './StudentMaterials';
import StudentProgress from './StudentProgress';
import TeacherMaterials from './TeacherMaterials';
import AdminUsers from './admin/Users';
import useAuthStore from '@/store/authStore';
import useMaterialScopeStore from '@/store/materialScopeStore';
import { clear } from '@/lib/apiCache';
import { deferred, jsonResponse } from '@/test/helpers';

const ok = (data, status = 200) => jsonResponse({ success: true, data }, status);
const fail = (message, status) => jsonResponse({ success: false, error: { code: 'X', message } }, status);
const page = (items, total = items.length) => ok({ items, total, page: 1, pages: Math.ceil(total / 20), size: 20 });

const SUBJECTS = [
  { subject_id: 's1', id: 's1', name: 'Biology', progress: null, teachers: [{ id: 't1', name: 'Dr. Vance' }] },
  { subject_id: 's2', id: 's2', name: 'Physics', progress: null, teachers: [{ id: 't2', name: 'Dr. Nair' }] },
];
const material = (over) => ({
  id: 'm1', subject_id: 's1', teacher_id: 't1', teacher_name: 'Dr. Vance', filename: 'Cells.pdf', file_type: 'pdf', status: 'ready',
  uploaded_at: '2026-01-01T00:00:00Z', ...over,
});
const quiz = (over) => ({
  id: 'q1', subject_id: 's1', teacher_id: 't1', teacher_name: 'Dr. Vance', topic: 'Cells', source: 'manual', status: 'draft',
  time_limit_seconds: null, question_count: 1, ...over,
});

let calls;

/** routes: { 'METHOD /path-part': response | (url, body) => response }, first match wins. */
function serve(routes) {
  calls = [];
  vi.stubGlobal('fetch', vi.fn(async (url, options = {}) => {
    const method = options.method ?? 'GET';
    const body = typeof options.body === 'string' ? JSON.parse(options.body) : options.body;
    calls.push({ method, url, body });
    for (const [key, reply] of Object.entries(routes)) {
      const [wantedMethod, part] = key.split(' ');
      if (method === wantedMethod && url.includes(part)) return typeof reply === 'function' ? reply(url, body) : reply;
    }
    return ok(null);
  }));
}

function signIn(role, id) {
  useAuthStore.setState({ user: { id, role, name: 'Me' }, role, accessToken: 't' });
}

const show = (ui, entry = '/') => render(<MemoryRouter initialEntries={[entry]}>{ui}</MemoryRouter>);

beforeEach(() => {
  clear();
  useMaterialScopeStore.getState().reset();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('QuizCreateEdit', () => {
  const lists = { 'GET /teachers/me/subjects': ok(SUBJECTS), 'GET /api/materials': page([material()]) };

  async function fillNewQuiz(user) {
    await user.click(await screen.findByRole('button', { name: /Create Quiz/ }));
    await user.type(screen.getByLabelText('Quiz Title'), 'Cells');
    await user.type(screen.getByLabelText('Question 1 text'), 'Powerhouse?');
    await user.type(screen.getByLabelText('Question 1 option A'), 'Mitochondria');
    await user.type(screen.getByLabelText('Question 1 option B'), 'Nucleus');
  }

  it('reuses the draft when publishing fails after it was created', async () => {
    signIn('teacher', 't1');
    let publishes = 0;
    serve({
      ...lists,
      'POST /publish': () => { publishes += 1; return publishes === 1 ? fail('Provider down', 503) : ok(null); },
      'POST /api/quizzes': ok({ id: 'new' }, 201),
      'PATCH /api/quizzes/new': ok(null),
      'GET /api/quizzes': ok([]),
    });
    const user = userEvent.setup();
    show(<QuizCreateEdit />);
    await fillNewQuiz(user);
    await user.type(screen.getByLabelText('Time limit (minutes)'), '15');
    await user.click(screen.getByRole('button', { name: 'Publish' }));
    expect(await screen.findByText('Provider down')).toBeInTheDocument();
    expect(screen.getByLabelText('Question 1 text')).toHaveValue('Powerhouse?');
    await user.click(screen.getByRole('button', { name: 'Publish' }));
    await waitFor(() => expect(publishes).toBe(2));

    const creates = calls.filter((c) => c.method === 'POST' && c.url.endsWith('/api/quizzes'));
    expect(creates).toHaveLength(1);
    expect(creates[0].body).toMatchObject({
      source: 'manual', time_limit_seconds: 900,
      questions: [{ options: ['Mitochondria', 'Nucleus'], correct_option: 'Mitochondria' }],
    });
  });

  it('saves AI drafts with their topic, difficulty and source', async () => {
    signIn('teacher', 't1');
    serve({
      ...lists,
      'POST /api/quiz/generate': ok({ questions: [{ question_text: 'What makes ATP?', options: ['A', 'B'], correct_option: 'B', topic_tag: 'Energy', difficulty: 'hard' }] }),
      'POST /api/quizzes': ok({ id: 'new' }, 201),
      'GET /api/quizzes': ok([]),
    });
    const user = userEvent.setup();
    show(<QuizCreateEdit />);
    await user.click(await screen.findByRole('button', { name: /Create Quiz/ }));
    await user.type(screen.getByLabelText('Quiz Title'), 'Energy');
    await user.click(screen.getByRole('button', { name: /AI-Assisted/ }));
    await user.click(await screen.findByLabelText(/Cells\.pdf/));
    await user.click(screen.getByRole('button', { name: /Generate Draft/ }));
    expect(await screen.findByLabelText('Question 1 topic')).toHaveValue('Energy');
    await user.click(screen.getByRole('button', { name: 'Save Draft' }));
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/api/quizzes'))).toBe(true));
    const { body } = calls.find((c) => c.method === 'POST' && c.url.endsWith('/api/quizzes'));
    expect(body.source).toBe('ai_generated');
    expect(body.questions[0]).toMatchObject({ topic_tag: 'Energy', difficulty: 'hard', correct_option: 'B' });
  });

  it("offers no actions on a co-teacher's quiz", async () => {
    signIn('teacher', 't1');
    serve({ ...lists, 'GET /api/quizzes': ok([quiz(), quiz({ id: 'q2', teacher_id: 't2', teacher_name: 'Dr. Nair', topic: 'Optics' })]) });
    show(<QuizCreateEdit />);
    expect(await screen.findByText('By Dr. Nair')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Edit' })).toHaveLength(1);
    expect(screen.queryByRole('button', { name: 'Delete Optics' })).not.toBeInTheDocument();
  });
});

describe('TeacherMaterials', () => {
  it('lets only the owner retry, rejects oversized files, and lists a failed upload', async () => {
    signIn('teacher', 't1');
    let rows = [
      material({ id: 'm1', filename: 'Mine.pdf', status: 'failed' }),
      material({ id: 'm4', filename: 'Stuck.pdf', status: 'processing', stalled: true }),
      material({ id: 'm5', filename: 'Running.pdf', status: 'processing' }),
      material({ id: 'm2', filename: 'Theirs.pdf', status: 'failed', teacher_id: 't2', teacher_name: 'Dr. Nair' }),
    ];
    serve({
      'GET /teachers/me/subjects': ok(SUBJECTS),
      'POST /materials': () => { rows = [...rows, material({ id: 'm3', filename: 'Broken.pdf', status: 'failed' })]; return fail('Unreadable file', 422); },
      'GET /api/materials': () => page(rows),
    });
    show(<TeacherMaterials />);
    expect(await screen.findByRole('button', { name: 'Retry Mine.pdf' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Retry Theirs.pdf' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Retry Stuck.pdf' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Retry Running.pdf' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Click to upload/ }));
    const dialog = await screen.findByRole('dialog');
    const input = dialog.querySelector('input[type="file"]');
    const big = new File(['x'], 'big.pdf');
    Object.defineProperty(big, 'size', { value: 26 * 1024 * 1024 });
    fireEvent.change(input, { target: { files: [big] } });
    expect(within(dialog).getByRole('alert')).toHaveTextContent('25 MB limit');
    expect(within(dialog).getByRole('button', { name: 'Upload' })).toBeDisabled();

    fireEvent.change(input, { target: { files: [new File(['x'], 'Broken.pdf')] } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Upload' }));
    expect(await within(dialog).findByText('Unreadable file')).toBeInTheDocument();
    expect(await screen.findByText('Broken.pdf', { selector: 'td span' })).toBeInTheDocument();
  });
});

describe('StudentMaterials', () => {
  it('keeps the search box focused and lists only the chosen course\'s teachers', async () => {
    signIn('student', 'u1');
    const search = deferred();
    serve({
      'GET /me/subjects': ok(SUBJECTS),
      'GET /me/stats': ok({ quizzes_taken: 0, weak_topics_count: 0, avg_score: null, recent_materials: [] }),
      'GET /me/materials': (url) => (url.includes('search=') ? search.promise : page([material()])),
    });
    const user = userEvent.setup();
    show(<StudentMaterials />);
    const box = await screen.findByPlaceholderText('Search resources...');
    await user.type(box, 'atp');
    await waitFor(() => expect(calls.some((c) => c.url.includes('search=atp'))).toBe(true));
    expect(box).toHaveFocus();
    expect(screen.getByText('Cells.pdf')).toBeInTheDocument();
    search.resolve(page([material({ id: 'm9', filename: 'ATP.pdf' })]));
    expect(await screen.findByText('ATP.pdf')).toBeInTheDocument();

    await user.click(screen.getByLabelText('Dr. Nair'));
    await user.click(screen.getByRole('button', { name: 'Biology' }));
    expect(screen.queryByLabelText('Dr. Nair')).not.toBeInTheDocument();
    // The hidden teacher's filter is gone too, so results still show.
    expect(await screen.findByText('ATP.pdf')).toBeInTheDocument();
  });
});

describe('Chat and flashcards', () => {
  const student = {
    'GET /materials': page([material()]),
    'GET /me/subjects': ok(SUBJECTS),
    'GET /api/subjects': ok(SUBJECTS),
  };

  it('explains a too-short question instead of sending it, and shows where a citation is from', async () => {
    signIn('student', 'u1');
    serve({
      ...student,
      'POST /api/chat': ok({
        answer_text: 'It is **ATP** [1].',
        citations: [{ marker: 1, teacher_name: 'Dr. Vance', material_filename: 'Cells.pdf', material_id: 'm1', source_locator: { type: 'page', value: 3 } }],
      }),
    });
    const user = userEvent.setup();
    show(<Chat />);
    await user.click(await screen.findByRole('button', { name: 'Show materials' }));
    await user.click(await screen.findByLabelText(/Cells\.pdf/));
    const box = screen.getByLabelText('Your question');
    await user.type(box, 'hi{Enter}');
    expect(await screen.findByText(/longer question/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'POST')).toBe(false);
    await user.clear(box);
    await user.type(box, 'What stores energy?{Enter}');
    expect(await screen.findByText(/Cells\.pdf · Page 3/)).toBeInTheDocument();
    expect(screen.getByText('ATP').tagName).toBe('STRONG');

    await user.selectOptions(screen.getByLabelText('Subject'), 'Physics');
    expect(await screen.findByText(/Switched to/)).toBeInTheDocument();
    expect(useMaterialScopeStore.getState().getSelectedArray()).toEqual([]);
  });

  it('leaves the chat selection alone when a deck is being set up', async () => {
    signIn('student', 'u1');
    serve({ ...student, 'GET /flashcard-decks': ok([]) });
    const user = userEvent.setup();
    show(<FlashcardDecks />);
    await user.click(await screen.findByRole('button', { name: /Generate New Deck/ }));
    useMaterialScopeStore.getState().selectAll(['chat-choice']);
    const box = await screen.findByLabelText(/Cells\.pdf/);
    await user.click(box);
    expect(box).toBeChecked();
    expect(useMaterialScopeStore.getState().getSelectedArray()).toEqual(['chat-choice']);
    expect(screen.getByRole('button', { name: 'Generate' })).toBeEnabled();
  });

  it('starts from the first card when another deck is opened', async () => {
    signIn('student', 'u1');
    const deck = (id) => ok({ id, subject_id: 's1', title: `Deck ${id}`, cards: [1, 2].map((n) => ({ id: `${id}${n}`, front: `${id} front ${n}`, back: 'b', mastery_state: 'new' })) });
    serve({ 'GET /flashcard-decks/x': deck('x'), 'GET /flashcard-decks/y': deck('y') });
    const Next = () => { const navigate = useNavigate(); return <button onClick={() => navigate('/deck/y')}>next deck</button>; };
    show(<><Next /><Routes><Route path="/deck/:id" element={<FlashcardStudy />} /></Routes></>, '/deck/x');
    fireEvent.click(await screen.findByRole('button', { name: 'Reveal answer' }));
    fireEvent.click(screen.getByRole('button', { name: /Got It/ }));
    expect(await screen.findByText('x front 2')).toBeInTheDocument();
    fireEvent.click(screen.getByText('next deck'));
    expect(await screen.findByText('y front 1')).toBeInTheDocument();
  });
});

describe('Teacher reports', () => {
  it('falls back to another quiz, and says so, when the subject has none', async () => {
    signIn('teacher', 't1');
    serve({
      'GET /teachers/me/subjects': ok(SUBJECTS),
      'GET /api/quizzes': ok([quiz({ status: 'published' })]),
      'GET /api/analytics': ok({ quiz_id: 'q1', quiz_topic: 'Cells', subject_id: 's1', class_size: 2, attempt_count: 1, completion_pct: 50, avg_score: 100, grade_distribution: [], question_accuracy: [], weak_topics: [], empty: false }),
    });
    show(<Analytics />, { pathname: '/', state: { subjectId: 's2' } });
    expect(await screen.findByText(/Physics has no published quizzes yet/)).toBeInTheDocument();
    expect(await screen.findByText('No weak topics in this quiz.')).toBeInTheDocument();
  });

  it('does not call a student without attempts "null%" or "On Track"', async () => {
    signIn('teacher', 't1');
    serve({
      'GET /teachers/me/subjects': ok(SUBJECTS),
      'GET /api/student-progress': ok({ students: [{ student_id: 'u1', name: 'Sam Lee', subjects: [], avg_score: null, completion_pct: 0, last_active: null, at_risk: false, assessed: false }] }),
    });
    show(<StudentProgress />);
    expect(await screen.findByText('No attempts')).toBeInTheDocument();
    expect(screen.queryByText('On Track')).not.toBeInTheDocument();
    expect(document.body.textContent).not.toContain('null%');
  });
});

describe('AdminUsers', () => {
  it('steps back a page when the last user on it is deleted', async () => {
    signIn('admin', 'a1');
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    let total = 21;
    const person = (n) => ({ id: `p${n}`, email: `p${n}@x.edu`, name: `Person ${n}`, role: 'student' });
    serve({
      'DELETE /api/admin/users/p21': () => { total = 20; return ok(null); },
      'GET /api/admin/users': (url) => {
        const second = url.includes('page=2');
        return page(second ? (total > 20 ? [person(21)] : []) : [person(1)], total);
      },
    });
    show(<AdminUsers />);
    await screen.findByText('Person 1');
    fireEvent.click(screen.getByRole('button', { name: '2' }));
    await screen.findByText('Person 21');
    // Past the search debounce: it must not send the admin back to page 1.
    await new Promise((resolve) => setTimeout(resolve, 350));
    fireEvent.click(screen.getByRole('button', { name: 'Delete Person 21' }));
    expect(await screen.findByText('Person 1')).toBeInTheDocument();
  });
});
