import React, { useContext, useRef, useState } from 'react';
import Sidebar from './Sidebar';
import PersistentLayoutContext from './PersistentLayoutContext';

const STUDENT_NAV = [
  { icon: 'home', label: 'Home', to: '/student' },
  { icon: 'chat_bubble', label: 'Chat', to: '/student/chat' },
  { icon: 'quiz', label: 'Quizzes', to: '/student/quizzes' },
  { icon: 'style', label: 'Flashcards', to: '/student/flashcards' },
  { icon: 'library_books', label: 'Resources', to: '/student/materials' },
];

const TEACHER_NAV = [
  { icon: 'dashboard', label: 'Dashboard', to: '/teacher' },
  { icon: 'upload_file', label: 'Materials', to: '/teacher/materials' },
  { icon: 'quiz', label: 'Quizzes', to: '/teacher/quiz/create' },
  { icon: 'bar_chart', label: 'Analytics', to: '/teacher/analytics' },
  { icon: 'groups', label: 'Student Progress', to: '/teacher/students' },
];

const ADMIN_NAV = [
  { icon: 'groups', label: 'Users', to: '/admin/users' },
  { icon: 'library_books', label: 'Subjects', to: '/admin/subjects' },
  { icon: 'group_add', label: 'Membership', to: '/admin/membership' },
];

/**
 * AppLayout wraps a sidebar + main content area.
 * @param {{ role: 'student' | 'teacher' | 'admin', children: React.ReactNode }} props
 */
export default function AppLayout({ role, children }) {
  const isNested = useContext(PersistentLayoutContext);
  const navItems = role === 'teacher' ? TEACHER_NAV : role === 'admin' ? ADMIN_NAV : STUDENT_NAV;
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const mobileMenuButtonRef = useRef(null);

  if (isNested) return children;

  return (
    <PersistentLayoutContext.Provider value>
      <div className="flex min-h-screen bg-surface text-on-surface" style={{ fontFamily: "'Geist Variable', sans-serif" }}>
        <Sidebar
          items={navItems}
          open={sidebarOpen}
          onOpenChange={setSidebarOpen}
          mobileMenuButtonRef={mobileMenuButtonRef}
        />
        <button
          ref={mobileMenuButtonRef}
          type="button"
          className="lg:hidden fixed top-4 left-4 z-[60] p-2 rounded-xl bg-white border border-outline-variant shadow-sm"
          onClick={() => setSidebarOpen(true)}
          aria-label="Open navigation menu"
        >
          <span aria-hidden="true" className="material-symbols-outlined text-[24px]">menu</span>
        </button>
        {/* Extra top padding below lg keeps page titles clear of the menu button. */}
        <main className="flex-1 min-w-0 lg:ml-64 p-margin-mobile pt-20 lg:p-margin-desktop min-h-screen">
          {children}
        </main>
      </div>
    </PersistentLayoutContext.Provider>
  );
}
