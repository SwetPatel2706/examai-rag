/** Landing page for each role. */
export function roleHome(role) {
  if (role === 'teacher') return '/teacher';
  if (role === 'admin') return '/admin/users';
  return '/student';
}

/**
 * Where to send a user after sign-in: the page they were trying to open when
 * it belongs to their role, otherwise their role home. `from` is the router
 * location that RequireAuth stored.
 */
export function landingPath(role, from) {
  const base = `/${role}`;
  const path = from?.pathname;
  if (path === base || path?.startsWith(`${base}/`)) {
    return `${path}${from.search ?? ''}${from.hash ?? ''}`;
  }
  return roleHome(role);
}
