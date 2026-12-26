import React from 'react';
import { Link } from 'react-router-dom';
import useAuthStore from '@/store/authStore';
import { roleHome } from '@/lib/roleHome';

export default function NotFound() {
  const role = useAuthStore((s) => s.role);
  return (
    <main className="min-h-screen bg-surface flex flex-col items-center justify-center gap-sp-md text-center px-sp-md">
      <h1 className="font-headline-lg text-headline-lg text-on-background">Page not found</h1>
      <p className="font-body-md text-body-md text-secondary">The link may be out of date, or the address was mistyped.</p>
      <Link
        to={role ? roleHome(role) : '/login'}
        className="h-12 px-8 rounded-2xl bg-primary text-on-primary font-label-md text-label-md flex items-center"
      >
        {role ? 'Back to home' : 'Go to login'}
      </Link>
    </main>
  );
}
