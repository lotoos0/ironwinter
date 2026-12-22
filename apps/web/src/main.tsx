import './style.css';
import { Branding, PanelFrame, PrimaryActionButton } from './design-system';
import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import i18n from 'i18next';
import { initReactI18next, useTranslation } from 'react-i18next';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Game } from './game/Game';
import { forgetPendingChat } from './game/chatPrivacy';
import { identityFrom, type Identity } from './api/client';
import resources from './locales.json';
import './shell.css';

const language = localStorage.getItem('language');
void i18n.use(initReactI18next).init({ resources, lng: language === 'en' ? 'en' : 'pl', fallbackLng: 'en', interpolation: { escapeValue: false } });
const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 1000 } } });
function endSession() {
  queryClient.clear();
  try { forgetPendingChat(sessionStorage); } catch { /* Browser storage is disabled. */ }
}
function App() {
  const { t } = useTranslation();
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [status, setStatus] = useState('checking');
  const [pending, setPending] = useState(true);
  const [restoring, setRestoring] = useState(true);
  const [message, setMessage] = useState('');
  useEffect(() => {
    let active = true;
    document.documentElement.lang = i18n.language;
    void fetch('/api/v1/health/ready').then(r => { if (active) setStatus(r.ok ? 'ready' : 'offline'); }).catch(() => { if (active) setStatus('offline'); });
    void fetch('/api/v1/auth/session').then(async r => { if (r.ok) { const session = identityFrom(await r.json()); if (active) setIdentity(session); }
      else if (active && r.status === 401) endSession();
    }).catch(() => { if (active) setMessage('unavailable'); }).finally(() => {
      if (active) { setPending(false); setRestoring(false); }
    });
    function expired() { endSession(); setIdentity(null); setMessage('sessionExpired'); }
    window.addEventListener('ironwinter-session-expired', expired);
    return () => { active = false; window.removeEventListener('ironwinter-session-expired', expired); };
  }, []);
  async function authenticate(form: HTMLFormElement, action: string) {
    setPending(true); setMessage('');
    const data = new FormData(form);
    try {
      const response = await fetch(`/api/v1/auth/${action}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(Object.fromEntries(data)) });
      if (!response.ok) { setMessage(response.status === 401 ? 'invalid' : 'failed'); return; }
      if (action === 'login') setIdentity(identityFrom(await response.json()));
      else setMessage('registered');
    } catch { setMessage('unavailable'); } finally { setPending(false); }
  }
  async function logout() {
    setPending(true);
    try {
      const response = await fetch('/api/v1/auth/logout', { method: 'POST', headers: { 'X-CSRF-Token': identity?.csrf || '' } });
      if (response.ok || response.status === 401) { endSession(); setIdentity(null); setMessage(''); } else setMessage('failed');
    } catch { setMessage('unavailable'); } finally { setPending(false); }
  }
  const picker = <label className="language">{t('language')} <select value={i18n.language} onChange={e => { const language = e.target.value; void i18n.changeLanguage(language); localStorage.setItem('language', language); document.documentElement.lang = language; }}><option value="pl">Polski</option><option value="en">English</option></select></label>;
  if (restoring) return <main><p role="status">{t('waiting')}</p></main>;
  return <main className={identity ? "playing":"entry"}>
    {identity && message && <p role="alert">{t(message)}</p>}
    {identity ? <Game picker={picker} key={identity.email} identity={identity} logout={() => void logout()} loggingOut={pending}/> : <><header><Branding/>{picker}</header>
    <div className="gate">
      <section className="intro"><Branding variant="emblem" alt=""/><h1>{t('tagline')}</h1><p>{t('intro')}</p></section>
      <PanelFrame frost><section className="access" aria-busy={pending}><p className="status">{t('network')} / {t(status)}</p><h2>{t('access')}</h2>
      <form onSubmit={e => { e.preventDefault(); const action = (e.nativeEvent as SubmitEvent).submitter?.getAttribute('value') || 'login'; void authenticate(e.currentTarget, action); }}>
        <label>{t('email')}<input name="email" type="email" autoComplete="email" maxLength={254} required/></label>
        <label>{t('password')}<input name="password" type="password" autoComplete="current-password" minLength={12} maxLength={128} required/></label>
        <PrimaryActionButton type="submit" value="login" disabled={pending}>{t(pending ? 'waiting' : 'login')}</PrimaryActionButton><button value="register" className="secondary" disabled={pending}>{t('register')}</button>
      </form>
      <p role="status" aria-live="polite">{message ? t(message) : '\u00a0'}</p>
    </section></PanelFrame></div></>}
  </main>;
}
createRoot(document.getElementById('root')!).render(<React.StrictMode><QueryClientProvider client={queryClient}><App/></QueryClientProvider></React.StrictMode>);
