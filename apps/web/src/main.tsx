import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import i18n from 'i18next';
import { initReactI18next, useTranslation } from 'react-i18next';
import resources from './locales.json';
import './style.css';

void i18n.use(initReactI18next).init({ resources, lng: localStorage.getItem('language') || 'pl', fallbackLng: 'en', interpolation: { escapeValue: false } });
type Identity = { email: string; csrf: string };
function App() {
  const { t } = useTranslation();
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [status, setStatus] = useState('checking');
  const [pending, setPending] = useState(true);
  const [message, setMessage] = useState('');
  useEffect(() => {
    document.documentElement.lang = i18n.language;
    void fetch('/api/v1/health/ready').then(r => setStatus(r.ok ? 'ready' : 'offline')).catch(() => setStatus('offline'));
    void fetch('/api/v1/auth/session').then(async r => { if (r.ok) setIdentity(await r.json() as Identity); }).catch(() => setMessage('unavailable')).finally(() => setPending(false));
  }, []);
  async function authenticate(form: HTMLFormElement, action: string) {
    setPending(true); setMessage('');
    const data = new FormData(form);
    try {
      const response = await fetch(`/api/v1/auth/${action}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(Object.fromEntries(data)) });
      if (!response.ok) { setMessage(response.status === 401 ? 'invalid' : 'failed'); return; }
      if (action === 'login') setIdentity(await response.json() as Identity);
      else setMessage('registered');
    } catch { setMessage('unavailable'); } finally { setPending(false); }
  }
  async function logout() {
    setPending(true);
    try {
      const response = await fetch('/api/v1/auth/logout', { method: 'POST', headers: { 'X-CSRF-Token': identity?.csrf || '' } });
      if (response.ok || response.status === 401) setIdentity(null); else setMessage('failed');
    } catch { setMessage('unavailable'); } finally { setPending(false); }
  }
  return <main>
    <header><strong>IRONWINTER</strong><label>{t('language')} <select value={i18n.language} onChange={e => { const language = e.target.value; void i18n.changeLanguage(language); localStorage.setItem('language', language); document.documentElement.lang = language; }}><option value="pl">Polski</option><option value="en">English</option></select></label></header>
    <div className="layout"><section className="manifesto"><span className="eyebrow">1952 · IRONWINTER</span><h1>{t('tagline')}</h1><p>{t('intro')}</p><div className="furnace" aria-hidden="true"><div className="chimney"/><div className="core"/></div></section>
    <section className="terminal" aria-busy={pending}><p className="status">{t('network')} / {t(status)}</p><h2>{t(identity ? 'welcome' : 'access')}</h2>
      {identity ? <><p>{identity.email}</p><p>{t('foundation')}</p><button disabled={pending} onClick={() => void logout()}>{t('logout')}</button></> : <form onSubmit={e => { e.preventDefault(); const action = (e.nativeEvent as SubmitEvent).submitter?.getAttribute('value') || 'login'; void authenticate(e.currentTarget, action); }}>
        <label>{t('email')}<input name="email" type="email" autoComplete="email" maxLength={254} required/></label>
        <label>{t('password')}<input name="password" type="password" autoComplete="current-password" minLength={12} maxLength={128} required/></label>
        <button value="login" disabled={pending}>{t(pending ? 'waiting' : 'login')}</button><button value="register" className="secondary" disabled={pending}>{t('register')}</button>
      </form>}
      <p role="status" aria-live="polite">{message ? t(message) : '\u00a0'}</p>
    </section></div>
  </main>;
}
createRoot(document.getElementById('root')!).render(<React.StrictMode><App/></React.StrictMode>);
