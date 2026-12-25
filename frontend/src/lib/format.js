export function formatDate(iso, { withYear = false } = {}) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return `${months[d.getMonth()]} ${d.getDate()}${withYear ? `, ${d.getFullYear()}` : ''}`;
}

/** Human label for a citation's source_locator, e.g. "Page 3" or "Slides 3–4". */
export function formatLocator(locator) {
  if (!locator?.type || locator.value === null || locator.value === undefined) return null;
  const type = `${locator.type.charAt(0).toUpperCase()}${locator.type.slice(1)}`;
  return locator.end ? `${type}s ${locator.value}–${locator.end}` : `${type} ${locator.value}`;
}
