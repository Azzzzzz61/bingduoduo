import { initialize } from './model';
import { loadSite } from './data/store';
import { Loading } from './components/Loading';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './styles/tokens.css';
import './styles/glass.css';
import './styles/base.css';
import './styles/layout.css';
import './styles/overview.css';
import './styles/industries.css';
import './styles/browse.css';
import './styles/dialogs.css';
import './styles/company.css';
import './styles/compare.css';
import { LucideProvider } from 'lucide-react';
import { App } from './App';

if (!window.__BINGDUODUO_UNSUPPORTED__) {
  const root = createRoot(document.getElementById('root')!);
  async function start() {
    root.render(<Loading retry={start} />);
    try {
      initialize(await loadSite());
    } catch {
      root.render(<Loading failed retry={start} />);
      return;
    }
    root.render(
      <StrictMode>
        <LucideProvider size={18} strokeWidth={1.75}>
          <App />
        </LucideProvider>
      </StrictMode>,
    );
  }
  void start();
}
