import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './styles/tokens.css';
import './styles/glass.css';
import './styles/app.css';
import { LucideProvider } from 'lucide-react';
import { App } from './App';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <LucideProvider size={18} strokeWidth={1.75}>
      <App />
    </LucideProvider>
  </StrictMode>,
);
