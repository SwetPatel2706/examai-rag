import { describe, it, expect } from 'vitest';
import { landingPath } from './roleHome';

describe('landingPath', () => {
  it.each([
    ['admin', { pathname: '/admin/subjects' }, '/admin/subjects'],
    ['student', { pathname: '/student/quiz/1', search: '?a=1', hash: '#x' }, '/student/quiz/1?a=1#x'],
    ['student', { pathname: '/teacher/materials' }, '/student'],
    ['student', { pathname: '/student-old' }, '/student'],
    ['admin', undefined, '/admin/users'],
    ['teacher', undefined, '/teacher'],
  ])('%s from %o lands on %s', (role, from, expected) => {
    expect(landingPath(role, from)).toBe(expected);
  });
});
