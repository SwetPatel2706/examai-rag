import React from 'react';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import useAuthStore from '@/store/authStore';
import { initials as getInitials } from '@/lib/utils';

/**
 * Fixed top bar with search and the signed-in user's avatar — spans main content area beside sidebar.
 */
export default function TopAppBar({ searchPlaceholder = 'Search…', searchValue, onSearchChange }) {
  const { user, role } = useAuthStore();
  const displayName = user?.name ?? (role === 'teacher' ? 'Professor' : 'Student');
  const initials = getInitials(displayName);

  return (
    <header className="fixed top-0 left-0 lg:left-64 right-0 w-full lg:w-[calc(100%-16rem)] h-16 bg-surface/80 backdrop-blur-md z-40 pl-16 pr-sp-md lg:px-sp-lg gap-sp-md flex items-center justify-between border-b border-outline-variant/10">
      <div className="flex-1 max-w-xl">
        <div className="relative group">
          <span aria-hidden="true" className="material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant">
            search
          </span>
          <input
            type="text"
            aria-label={searchPlaceholder}
            value={searchValue}
            onChange={(e) => onSearchChange?.(e.target.value)}
            placeholder={searchPlaceholder}
            className="w-full bg-surface-container-low border-none rounded-full py-2 pl-10 pr-4 text-label-md focus:ring-2 focus:ring-primary/20 transition-all outline-none"
          />
        </div>
      </div>
      <div className="flex items-center gap-4">
        <Avatar className="h-8 w-8 border border-outline-variant/20">
          {user?.avatarUrl && <AvatarImage src={user.avatarUrl} alt={displayName} />}
          <AvatarFallback className="bg-primary-fixed text-primary text-xs">{initials}</AvatarFallback>
        </Avatar>
      </div>
    </header>
  );
}
