import { render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import ErrorBoundary from './ErrorBoundary';

afterEach(() => vi.restoreAllMocks());

it('replaces a crashed screen with a message until the user navigates', () => {
  vi.spyOn(console, 'error').mockImplementation(() => {});
  const Broken = () => { throw new Error('boom'); };
  const { rerender } = render(<ErrorBoundary key="/a"><Broken /></ErrorBoundary>);
  expect(screen.getByRole('alert')).toHaveTextContent('could not be shown');
  expect(screen.queryByText(/boom/)).not.toBeInTheDocument();

  rerender(<ErrorBoundary key="/b"><p>Next screen</p></ErrorBoundary>);
  expect(screen.getByText('Next screen')).toBeInTheDocument();
});
