import {createRoot} from 'react-dom/client';
import App from './App.tsx';
import './index.css';
import { initTheme } from './utils/theme';
import { installBetaCapture } from './utils/betaLog';

initTheme();
installBetaCapture();

// PWA SW только в production-сборке (в dev virtual:pwa-register недоступен).
if (import.meta.env.PROD) {
  void import('virtual:pwa-register').then(({ registerSW }) => {
    registerSW({ immediate: true });
  });
}

createRoot(document.getElementById('root')!).render(<App />);