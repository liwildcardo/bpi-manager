/**
 * Last-resort render guard: a runtime error inside the shell degrades to
 * a readable panel instead of a white page — React does not catch render
 * errors on its own and this app has no other boundary.
 *
 * Note: React never invokes error boundaries during server-side rendering,
 * so render-smoke cannot exercise this class; it is client-side defence
 * for failures the fixed optional chaining (and future code) may hit.
 */

import { Component, type ErrorInfo, type ReactNode } from 'react';
import { Button, Typography } from 'antd';
import { I18nContext } from '../i18n';

const { Paragraph } = Typography;

interface Props {
  children: ReactNode;
}

interface State {
  error: Error | null;
}

export default class ErrorBoundary extends Component<Props, State> {
  static contextType = I18nContext;
  declare context: React.ContextType<typeof I18nContext>;

  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Unhandled UI error:', error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      return (
        <div className="shell-fallback" role="alert">
          <Paragraph className="shell-fallback__msg">{this.state.error.message}</Paragraph>
          <Button
            type="primary"
            onClick={() => {
              window.location.reload();
            }}
          >
            {this.context.t('refresh')}
          </Button>
        </div>
      );
    }
    return this.props.children;
  }
}
