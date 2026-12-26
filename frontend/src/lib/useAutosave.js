import { useCallback, useEffect, useRef, useState } from 'react';

/**
 * Save `value` shortly after it changes, one request at a time, and keep
 * retrying the newest value while saving fails. `shouldRetry(error)` can end
 * that for errors which will not go away.
 *
 * Returns the state to show and `stop`, which ends autosaving for good.
 *
 * @returns {{ status: 'saved' | 'saving' | 'failed', stop: () => void }}
 */
export function useAutosave(value, save, { delayMs = 800, retryMs = 5000, shouldRetry = () => true } = {}) {
  const [status, setStatus] = useState('saved');
  const latest = useRef(value);
  const saved = useRef(value);
  const timer = useRef(null);
  const busy = useRef(false);
  const stopped = useRef(false);
  const unmounted = useRef(false);
  const options = useRef({});

  useEffect(() => {
    options.current = { save, retryMs, shouldRetry };
  });

  const flush = useCallback(async () => {
    clearTimeout(timer.current);
    if (stopped.current || busy.current || latest.current === saved.current) return;
    const sending = latest.current;
    const next = options.current;
    busy.current = true;
    let wait = 0;
    try {
      await next.save(sending);
      saved.current = sending;
    } catch (err) {
      if (!next.shouldRetry(err)) stopped.current = true;
      wait = next.retryMs;
      setStatus('failed');
    }
    busy.current = false;
    if (latest.current === saved.current) setStatus('saved');
    // Once the page is left there is one last attempt and no retry: a late one
    // could overwrite newer answers, or run after another user signed in.
    else if (!unmounted.current) timer.current = setTimeout(flush, wait);
    else if (!wait) flush();
  }, []);

  useEffect(() => {
    latest.current = value;
    if (stopped.current || value === saved.current) return;
    setStatus((current) => (current === 'failed' ? current : 'saving'));
    clearTimeout(timer.current);
    timer.current = setTimeout(flush, delayMs);
  }, [value, flush, delayMs]);

  // A phone may never run the timer again once the page is hidden.
  useEffect(() => {
    unmounted.current = false; // StrictMode runs this effect twice
    const onHide = () => { if (document.visibilityState === 'hidden') flush(); };
    document.addEventListener('visibilitychange', onHide);
    return () => {
      document.removeEventListener('visibilitychange', onHide);
      unmounted.current = true;
      flush();
      clearTimeout(timer.current);
    };
  }, [flush]);

  const stop = useCallback(() => {
    stopped.current = true;
    clearTimeout(timer.current);
  }, []);

  return { status, stop };
}
