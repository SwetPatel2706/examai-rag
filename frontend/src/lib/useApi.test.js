import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';
import { useApi } from '@/lib/useApi';
import { clear } from '@/lib/apiCache';
import useAuthStore from '@/store/authStore';
import { deferred } from '@/test/helpers';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

beforeEach(() => {
  clear();
  useAuthStore.setState({ user: { id: 'u1', role: 'student' }, role: 'student', accessToken: 't' });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('useApi', () => {
  it('serves a fresh cached result without refetching on remount', async () => {
    const fetcher = vi.fn().mockResolvedValue('v1');

    const first = renderHook(() => useApi(fetcher, [], { key: ['subjects'], staleMs: 60_000 }));
    await waitFor(() => expect(first.result.current.loading).toBe(false));
    expect(first.result.current.data).toBe('v1');
    first.unmount();

    const second = renderHook(() => useApi(fetcher, [], { key: ['subjects'], staleMs: 60_000 }));
    await waitFor(() => expect(second.result.current.loading).toBe(false));
    expect(second.result.current.data).toBe('v1');

    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('adopts a fresh cache snapshot before the first destination render', async () => {
    const fetcher = vi.fn().mockResolvedValue('warm');
    const first = renderHook(() => useApi(fetcher, [], { key: ['subjects'], staleMs: 60_000 }));
    await waitFor(() => expect(first.result.current.loading).toBe(false));
    first.unmount();

    const second = renderHook(() => useApi(vi.fn(), [], { key: ['subjects'], staleMs: 60_000 }));
    expect(second.result.current.loading).toBe(false);
    expect(second.result.current.data).toBe('warm');
  });

  it('refetches on every mount when no key is given', async () => {
    const fetcher = vi.fn().mockResolvedValue('v1');

    const first = renderHook(() => useApi(fetcher, []));
    await waitFor(() => expect(first.result.current.loading).toBe(false));
    first.unmount();

    const second = renderHook(() => useApi(fetcher, []));
    await waitFor(() => expect(second.result.current.loading).toBe(false));

    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it('skips the fetch while enabled is false', () => {
    const fetcher = vi.fn();
    const hook = renderHook(() => useApi(fetcher, [], { key: ['x'], staleMs: 60_000, enabled: false }));

    expect(hook.result.current.loading).toBe(false);
    expect(hook.result.current.data).toBeUndefined();
    expect(fetcher).not.toHaveBeenCalled();
  });

  it('reload invalidates the cached entry and refetches', async () => {
    const fetcher = vi.fn().mockResolvedValue('v1');
    const hook = renderHook(() => useApi(fetcher, [], { key: ['subjects'], staleMs: 60_000 }));
    await waitFor(() => expect(hook.result.current.loading).toBe(false));

    fetcher.mockResolvedValue('v2');
    act(() => {
      hook.result.current.reload();
    });

    await waitFor(() => expect(hook.result.current.data).toBe('v2'));
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it('renders stale data while a background revalidation runs', async () => {
    const fetcher = vi.fn().mockResolvedValue('v1');
    const first = renderHook(() => useApi(fetcher, [], { key: ['subjects'], staleMs: 10 }));
    await waitFor(() => expect(first.result.current.data).toBe('v1'));
    first.unmount();

    await sleep(40);

    fetcher.mockResolvedValue('v2');
    const second = renderHook(() => useApi(fetcher, [], { key: ['subjects'], staleMs: 10 }));
    expect(second.result.current.data).toBe('v1');
    expect(second.result.current.loading).toBe(false);
    expect(second.result.current.validating).toBe(true);

    await waitFor(() => expect(second.result.current.data).toBe('v2'));
    expect(second.result.current.validating).toBe(false);
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it('preserves stale data but sets error when background revalidation fails', async () => {
    const fetcher = vi.fn().mockResolvedValue('v1');
    const first = renderHook(() => useApi(fetcher, [], { key: ['subjects'], staleMs: 10 }));
    await waitFor(() => expect(first.result.current.data).toBe('v1'));
    first.unmount();

    await sleep(40);

    fetcher.mockRejectedValue(new Error('boom'));
    const second = renderHook(() => useApi(fetcher, [], { key: ['subjects'], staleMs: 10 }));
    expect(second.result.current.data).toBe('v1');
    expect(second.result.current.validating).toBe(true);

    await waitFor(() => expect(second.result.current.error?.message).toBe('boom'));
    expect(second.result.current.data).toBe('v1');
    expect(second.result.current.validating).toBe(false);
  });

  it('clears data and sets error when a cache-miss fetch fails', async () => {
    const fetcher = vi.fn().mockRejectedValue(new Error('boom'));
    const hook = renderHook(() => useApi(fetcher, [], { key: ['subjects'], staleMs: 60_000 }));

    await waitFor(() => expect(hook.result.current.error?.message).toBe('boom'));
    expect(hook.result.current.data).toBeUndefined();
    expect(hook.result.current.loading).toBe(false);
  });

  it('clears data and sets error when an uncached fetch fails', async () => {
    const fetcher = vi.fn().mockRejectedValue(new Error('boom'));
    const hook = renderHook(() => useApi(fetcher, []));

    await waitFor(() => expect(hook.result.current.error?.message).toBe('boom'));
    expect(hook.result.current.data).toBeUndefined();
    expect(hook.result.current.loading).toBe(false);
  });

  it('ignores a stale response when the key changes before it resolves', async () => {
    const slow = deferred();
    const fetcher = vi.fn((part) => (part === 'a' ? slow.promise : Promise.resolve('v2')));

    const hook = renderHook(({ part }) => useApi(() => fetcher(part), [part], { key: ['x', part], staleMs: 60_000 }), {
      initialProps: { part: 'a' },
    });

    act(() => hook.rerender({ part: 'b' }));
    await waitFor(() => expect(hook.result.current.data).toBe('v2'));

    slow.resolve('v1');
    await sleep(10);

    expect(hook.result.current.data).toBe('v2');
    expect(hook.result.current.loading).toBe(false);
  });

  it('keeps the current data on screen while a reload runs, even if it fails', async () => {
    const fetcher = vi.fn().mockResolvedValue('v1');
    const hook = renderHook(() => useApi(fetcher, [], { key: ['subjects'] }));
    await waitFor(() => expect(hook.result.current.data).toBe('v1'));

    const slow = deferred();
    fetcher.mockReturnValue(slow.promise);
    act(() => hook.result.current.reload());
    expect(hook.result.current).toMatchObject({ data: 'v1', loading: false, validating: true });

    await act(async () => slow.reject(new Error('offline')));
    expect(hook.result.current).toMatchObject({ data: 'v1', loading: false, validating: false });
    expect(hook.result.current.error.message).toBe('offline');
  });

  it('keepPreviousData bridges a key change; without it the old data is hidden', async () => {
    for (const keepPreviousData of [true, false]) {
      clear();
      const next = deferred();
      const fetcher = vi.fn((part) => (part === 'a' ? Promise.resolve('A') : next.promise));
      const hook = renderHook(
        ({ part }) => useApi(() => fetcher(part), [part], { key: ['list', part], keepPreviousData }),
        { initialProps: { part: 'a' } }
      );
      await waitFor(() => expect(hook.result.current.data).toBe('A'));
      hook.rerender({ part: 'b' });
      expect(hook.result.current).toMatchObject(
        keepPreviousData ? { data: 'A', loading: false, validating: true } : { data: undefined, loading: true }
      );
      await act(async () => next.resolve('B'));
      expect(hook.result.current).toMatchObject({ data: 'B', loading: false, validating: false });
      hook.unmount();
    }
  });
});
