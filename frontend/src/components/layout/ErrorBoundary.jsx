import React from 'react';
import { ErrorState } from '@/components/ui/states';

/**
 * Shows a message instead of a blank page when a screen crashes. Give it the
 * current path as `key`, so that navigating away clears the message.
 */
export default class ErrorBoundary extends React.Component {
  state = { error: null };

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error('Screen crashed', error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    // A full reload, because after a new release the old page may ask for
    // files that no longer exist.
    return (
      <ErrorState
        message="This page could not be shown. Reload it to try again."
        onRetry={() => window.location.reload()}
      />
    );
  }
}
