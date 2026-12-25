import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useAutosave } from './useAutosave';

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());
const pass = (ms) => act(() => vi.advanceTimersByTimeAsync(ms));

it('saves a pending change on unmount but never retries afterwards', async () => {
  const save = vi.fn().mockRejectedValue(new Error('offline'));
  const { rerender, unmount } = renderHook(({ value }) => useAutosave(value, save), { initialProps: { value: 'a' } });
  rerender({ value: 'b' });
  unmount();
  await pass(60_000);
  expect(save.mock.calls).toEqual([['b']]);
});

it('sends the newest value after a save that was under way at unmount', async () => {
  let finish;
  const save = vi.fn().mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; })).mockResolvedValue();
  const { rerender, unmount } = renderHook(({ value }) => useAutosave(value, save), { initialProps: { value: 'a' } });
  rerender({ value: 'b' });
  await pass(1000);
  rerender({ value: 'c' });
  unmount();
  finish();
  await pass(60_000);
  expect(save.mock.calls).toEqual([['b'], ['c']]);
});
