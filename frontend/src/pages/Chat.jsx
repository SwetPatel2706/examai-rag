import React, { useState, useRef, useEffect } from 'react';
import AppLayout from '@/components/layout/AppLayout';
import MaterialScopePanel from '@/components/MaterialScopePanel';
import MessageContent from '@/components/MessageContent';
import useMaterialScopeStore from '@/store/materialScopeStore';
import useSubjectStore from '@/store/subjectStore';
import { EmptyState, ErrorState } from '@/components/ui/states';
import { ChatSkeleton, SkeletonScopePanel } from '@/components/ui/skeletons';
import { useApi } from '@/lib/useApi';
import { preloadStudentSiblingsIdle } from '@/lib/lazyRoutes';
import { runWhenIdle } from '@/lib/idlePrefetch';
import { listSubjects, listSubjectMaterials } from '@/api/subjects';
import { askQuestion } from '@/api/chat';
import { cn } from '@/lib/utils';
import { groupByTeacher } from '@/lib/materials';
import { formatLocator } from '@/lib/format';

// Stable fallback so `subjects` keeps a constant identity while loading,
// keeping the effect below from re-running on every render.
const EMPTY_SUBJECTS = [];

// Mirrors the API's limits on a question.
const MIN_QUESTION_LENGTH = 3;
const MAX_QUESTION_LENGTH = 4000;

export default function Chat() {
  const { currentSubjectId, setCurrentSubject, setSubjects } = useSubjectStore();
  const { selectedIds, getSelectedArray } = useMaterialScopeStore();

  const subjectsApi = useApi(listSubjects, [], { key: ['subjects'], staleMs: 60_000 });

  // Sibling defaults were warmed at login; re-warm idly for deep-link arrivals.
  useEffect(() => {
    runWhenIdle(() => preloadStudentSiblingsIdle());
  }, []);

  const subjects = subjectsApi.data ?? EMPTY_SUBJECTS;
  // Fall back when the remembered subject is no longer one of ours.
  const activeSubject = subjects.find((s) => s.id === currentSubjectId) ?? subjects[0];
  const activeSubjectId = activeSubject?.id;

  useEffect(() => {
    if (subjectsApi.data) setSubjects(subjectsApi.data);
  }, [subjectsApi.data, setSubjects]);

  const materialsApi = useApi(
    () => listSubjectMaterials(activeSubjectId, { status: 'ready', size: 100 }),
    [activeSubjectId],
    { key: ['subjects', activeSubjectId, 'materials', 'ready'], staleMs: 60_000, enabled: !!activeSubjectId }
  );
  const materialsByTeacher = groupByTeacher(materialsApi.data?.items);

  useEffect(() => {
    if (activeSubjectId) setCurrentSubject(activeSubjectId);
  }, [activeSubjectId, setCurrentSubject]);

  // Open by default where there is room beside the conversation.
  const [scopeOpen, setScopeOpen] = useState(() => window.matchMedia('(min-width: 768px)').matches);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const bottomRef = useRef(null);
  const epochRef = useRef(0);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  // Greeting once a subject is resolved.
  useEffect(() => {
    if (activeSubject && messages.length === 0) {
      setMessages([
        {
          id: 'init',
          role: 'assistant',
          text: `Hello! I'm your AI study assistant for **${activeSubject.name}**. Choose study materials, then ask me anything.`,
          citations: [],
        },
      ]);
    }
  }, [activeSubject, messages.length]);

  function handleSubjectChange(id) {
    if (id === activeSubjectId) return;
    epochRef.current += 1;
    setCurrentSubject(id);
    setLoading(false);
    setMessages([
      {
        id: `init-${id}`,
        role: 'assistant',
        text: `Switched to **${subjects.find((s) => s.id === id)?.name}**. Select materials and ask away!`,
        citations: [],
      },
    ]);
  }

  async function sendMessage() {
    const q = input.trim();
    if (!q || loading) return;

    let hint = null;
    if (selectedIds.size === 0) {
      hint = 'Please select at least one study material from the materials panel so I can answer from the right sources.';
    } else if (q.length < MIN_QUESTION_LENGTH) {
      hint = `Please type a longer question (at least ${MIN_QUESTION_LENGTH} characters).`;
    }
    if (hint) {
      setMessages((prev) => [
        ...prev,
        {
          id: `hint-${Date.now()}`,
          role: 'assistant',
          text: hint,
          citations: [],
        },
      ]);
      return;
    }

    const currentEpoch = epochRef.current;
    const userMsg = { id: `u-${Date.now()}`, role: 'user', text: q, citations: [] };
    setMessages((prev) => [...prev, userMsg]);
    setInput('');
    setLoading(true);

    try {
      const response = await askQuestion({
        subjectId: activeSubjectId,
        selectedMaterialIds: getSelectedArray(),
        question: q,
      });
      if (currentEpoch !== epochRef.current) return;
      setMessages((prev) => [...prev, { id: `a-${Date.now()}`, role: 'assistant', text: response.answerText, citations: response.citations, ungrounded: !response.grounded }]);
    } catch (err) {
      if (currentEpoch !== epochRef.current) return;
      setMessages((prev) => [
        ...prev,
        {
          id: `a-err-${Date.now()}`,
          role: 'assistant',
          text: `I couldn't answer that: ${err.message}`,
          citations: [],
          isError: true,
        },
      ]);
    } finally {
      if (currentEpoch === epochRef.current) setLoading(false);
    }
  }

  function handleKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  }

  if (subjectsApi.loading) {
    return (
      <AppLayout role="student">
        <ChatSkeleton />
      </AppLayout>
    );
  }

  if (subjectsApi.error) {
    return (
      <AppLayout role="student">
        <ErrorState message={subjectsApi.error.message} onRetry={subjectsApi.reload} />
      </AppLayout>
    );
  }

  if (!subjects.length) {
    return (
      <AppLayout role="student">
        <EmptyState
          icon="school"
          title="No subjects yet"
          description="You are not enrolled in any subjects. Contact a teacher to get enrolled."
        />
      </AppLayout>
    );
  }

  return (
    <AppLayout role="student">
      {/* Two-panel layout fills the content area */}
      <div className="flex gap-0 h-dvh -mx-margin-mobile -mb-margin-mobile -mt-20 lg:-m-margin-desktop">

        {/* ── Left: Materials Scope Panel ── */}
        <aside
          inert={!scopeOpen}
          className={cn(
            'flex-shrink-0 border-r border-outline-variant bg-white transition-all duration-300 overflow-y-auto custom-scrollbar',
            scopeOpen ? 'w-72 p-sp-md' : 'w-0 p-0 overflow-hidden'
          )}
        >
          {materialsApi.loading ? (
            <div className="pt-2"><SkeletonScopePanel /></div>
          ) : materialsApi.error ? (
            <ErrorState message={materialsApi.error.message} onRetry={materialsApi.reload} className="py-8" />
          ) : (
            <MaterialScopePanel materialsByTeacher={materialsByTeacher} />
          )}
        </aside>

        {/* ── Right: Chat Area ── */}
        <div className="flex-1 flex flex-col min-w-0">
          {/* Chat Toolbar */}
          <div className="flex items-center gap-3 pl-16 lg:pl-sp-md pr-sp-md py-sp-sm border-b border-outline-variant bg-white shrink-0">
            {/* Toggle scope panel */}
            <button
              onClick={() => setScopeOpen((v) => !v)}
              title={scopeOpen ? 'Hide materials' : 'Show materials'}
              aria-label={scopeOpen ? 'Hide materials' : 'Show materials'}
              aria-expanded={scopeOpen}
              className="p-sp-xs rounded-lg hover:bg-surface-container-low text-secondary transition-colors"
            >
              <span aria-hidden="true" className="material-symbols-outlined">{scopeOpen ? 'menu_open' : 'checklist'}</span>
            </button>

            <div className="flex items-center gap-2 flex-1 min-w-0">
              <label htmlFor="chat-subject" className="hidden sm:inline font-label-sm text-label-sm text-secondary uppercase tracking-wider">Subject:</label>
              <select
                id="chat-subject"
                aria-label="Subject"
                value={activeSubjectId}
                onChange={(e) => handleSubjectChange(e.target.value)}
                className="h-10 min-w-0 max-w-full truncate border border-outline-variant rounded-xl px-3 font-label-md text-label-md outline-none focus:border-primary bg-white"
              >
                {subjects.map((s) => (
                  <option key={s.id} value={s.id}>{s.name}</option>
                ))}
              </select>
            </div>

            <span className="font-label-sm text-label-sm text-secondary shrink-0">
              {selectedIds.size} selected
            </span>
          </div>

          {/* Messages */}
          <div className="flex-1 overflow-y-auto custom-scrollbar p-sp-md space-y-4 bg-surface">
            {messages.map((msg) => (
              <div
                key={msg.id}
                className={cn('flex', msg.role === 'user' ? 'justify-end' : 'justify-start')}
              >
                <div
                  className={cn(
                    'max-w-[75%] px-sp-md py-sp-sm rounded-2xl font-body-md text-body-md leading-relaxed',
                    msg.role === 'user'
                      ? 'bg-primary text-on-primary rounded-br-sm'
                      : msg.isError
                        ? 'bg-error-container text-on-error-container rounded-bl-sm'
                        : 'bg-white text-on-surface ambient-shadow rounded-bl-sm'
                  )}
                >
                  {msg.role === 'user'
                    ? <p className="whitespace-pre-wrap break-words">{msg.text}</p>
                    : <MessageContent text={msg.text} citations={msg.citations} />}
                  {msg.ungrounded && (
                    <p className="mt-3 pt-3 border-t border-outline-variant/30 text-[12px] text-secondary">
                      No source in your selected materials was cited for this answer.
                    </p>
                  )}
                  {msg.citations.length > 0 && (
                    <div className="mt-3 pt-3 border-t border-outline-variant/30 space-y-1">
                      {msg.citations.map((c) => (
                        <p key={c.num} className="text-[12px] text-secondary">
                          <span className="font-bold text-primary">[{c.num}]</span> {c.teacherName} — {c.materialFilename}
                          {formatLocator(c.sourceLocator) && ` · ${formatLocator(c.sourceLocator)}`}
                        </p>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ))}
            {loading && (
              <div className="flex justify-start">
                <div className="bg-white ambient-shadow px-sp-md py-sp-sm rounded-2xl rounded-bl-sm flex items-center gap-2">
                  <div className="flex gap-1">
                    {[0, 1, 2].map((i) => (
                      <span
                        key={i}
                        className="w-2 h-2 bg-primary rounded-full animate-bounce"
                        style={{ animationDelay: `${i * 0.15}s` }}
                      />
                    ))}
                  </div>
                  <span className="font-label-sm text-label-sm text-secondary">Thinking…</span>
                </div>
              </div>
            )}
            <div ref={bottomRef} />
          </div>

          {/* Input Bar */}
          <div className="shrink-0 p-sp-md bg-white border-t border-outline-variant">
            <div className="flex items-end gap-3 bg-surface-container-low rounded-2xl px-sp-md py-sp-sm">
              <textarea
                rows={1}
                className="flex-1 bg-transparent resize-none outline-none font-body-md text-body-md text-on-surface placeholder:text-secondary max-h-40 min-h-[24px]"
                placeholder="Ask about your study material…"
                aria-label="Your question"
                maxLength={MAX_QUESTION_LENGTH}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
              />
              <button
                onClick={sendMessage}
                disabled={!input.trim() || loading}
                aria-label="Send question"
                className="w-10 h-10 flex items-center justify-center rounded-xl bg-primary text-on-primary disabled:opacity-40 hover:scale-95 transition-all duration-150"
              >
                <span aria-hidden="true" className="material-symbols-outlined text-[20px]" style={{ fontVariationSettings: "'FILL' 1" }}>send</span>
              </button>
            </div>
            <p className="text-[11px] text-secondary text-center mt-2">
              AI answers cite sources — hover <span className="font-bold text-primary">[ ]</span> markers to see teacher + material.
            </p>
          </div>
        </div>
      </div>
    </AppLayout>
  );
}
