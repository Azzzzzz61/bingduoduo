import { Component, type ErrorInfo, type ReactNode } from 'react';
import { AlertTriangle, RotateCcw } from 'lucide-react';

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // 捕获渲染异常，防止整页白屏。
  }

  render() {
    if (!this.state.hasError) return this.props.children;
    return (
      <section className="card empty error-boundary" role="alert">
        <AlertTriangle size={32} />
        <h2>页面渲染出现异常</h2>
        <p className="subtitle">可能是数据分片异常或链接参数有误，可尝试刷新或返回首页。</p>
        <div className="flex wrap">
          <button
            className="primary"
            onClick={() => {
              this.setState({ hasError: false });
            }}
          >
            <RotateCcw size={16} />
            重试渲染
          </button>
          <a
            className="button"
            href="#overview"
            onClick={() => {
              this.setState({ hasError: false });
            }}
          >
            返回年度总览
          </a>
        </div>
      </section>
    );
  }
}
