'use client';

import Link from 'next/link';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Activity, ArrowDownToLine, AudioLines, BadgeCheck, ChevronDown, ChevronRight, Headphones, Languages, Loader2, LockKeyhole, Mic, RotateCcw, ShieldCheck, Square, Store, X, XCircle } from 'lucide-react';
import { api, downloadJson, label } from '@/lib/api';
import type { CallEvent, Health, Language, Merchant, Metrics, OutcomeData, Session } from '@/lib/types';
import { transcriptRows, type LiveCaption } from '@/lib/transcripts';
import { VoiceSession, type VoiceSessionHandle } from './VoiceSession';

type View = 'console' | 'outcomes';
const languageNames = {en: 'English', hi: 'हिंदी', hinglish: 'Hinglish'};
const emptyMetrics: Metrics = {aggregates: {}, samples: []};
const outcomeTone = (outcome: string | null) => outcome === 'RETAINED_CONFIRMED' ? 'green' : outcome?.includes('CANCELLATION') ? 'blue' : outcome === 'UNRESOLVED_TECHNICAL_ERROR' ? 'red' : 'amber';
const timeOf = (value: string) => new Date(value).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});
const niceMs = (value?: number) => value === undefined ? '—' : value >= 1000 ? `${(value / 1000).toFixed(2)} s` : `${Math.round(value)} ms`;
function Pill({children, tone = 'neutral'}: {children: React.ReactNode; tone?: string}) { return <span className={`pill ${tone}`}>{children}</span>; }

export function Dashboard({view}: {view: View}) {
  const [health, setHealth] = useState<Health | null>(null);
  const [merchants, setMerchants] = useState<Merchant[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [language, setLanguage] = useState<Language>('hinglish');
  const [session, setSession] = useState<Session | null>(null);
  const [token, setToken] = useState('');
  const [metrics, setMetrics] = useState<Metrics>(emptyMetrics);
  const [captions, setCaptions] = useState<Record<string, CallEvent>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [voiceStatus, setVoiceStatus] = useState('ready');
  const [consent, setConsent] = useState(false);
  const [outcomes, setOutcomes] = useState<OutcomeData | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const voiceControl = useRef<VoiceSessionHandle | null>(null);
  const endingSession = useRef<string | null>(null);
  const active = !!session && !session.ended_at;
  const merchant = session?.merchant || merchants.find(m => m.id === selectedId);
  const title = view === 'console' ? 'Call console' : 'Call history';
  const transcript = transcriptRows(session?.events || [], 'voice', captions);

  const refreshHistory = useCallback(async () => {setOutcomes(await api<OutcomeData>('outcomes'));}, []);
  useEffect(() => {
    let disposed = false;
    void Promise.all([api<Health>('health'), api<Merchant[]>('merchants')]).then(([h, list]) => {
      if (disposed) return;
      setHealth(h); setMerchants(list); setSelectedId(current => current || list[0]?.id || '');
    }).catch(e => {if (!disposed) setError(e.message);});
    if (view === 'outcomes') void refreshHistory().catch(e => setError(e.message));
    if (view === 'console') {
      try {
        const saved = sessionStorage.getItem('merchantsave-session');
        if (saved) {
          const data = JSON.parse(saved) as {id: string; token: string};
          void api<Session>(`sessions/${data.id}`, {token: data.token}).then(s => {
            if (disposed) return;
            if (s.mode !== 'voice') {sessionStorage.removeItem('merchantsave-session'); return;}
            setSession(s); setToken(data.token); setSelectedId(s.merchant_id); setLanguage(s.language);
          }).catch(() => sessionStorage.removeItem('merchantsave-session'));
        }
      } catch {sessionStorage.removeItem('merchantsave-session');}
    }
    const healthPoll = setInterval(() => {void api<Health>('health').then(setHealth).catch(() => {});}, 15000);
    return () => {disposed = true; clearInterval(healthPoll);};
  }, [view, refreshHistory]);

  const refreshSession = useCallback(async (id: string, accessToken: string) => {
    const current = await api<Session>(`sessions/${id}`, {token: accessToken});
    setSession(previous => {
      if (previous?.id !== id) return previous;
      const events = new Map([...current.events, ...previous.events].map(event => [event.id, event]));
      const snapshot = previous.revision > current.revision || (previous.ended_at && !current.ended_at) ? previous : current;
      return {...snapshot, events: [...events.values()].sort((a, b) => a.id - b.id)};
    });
    setLanguage(current.language);
    return current;
  }, []);

  useEffect(() => {
    if (!session?.id || !token || session.ended_at) return;
    const controller = new AbortController();
    let debounce: ReturnType<typeof setTimeout>;
    let retry: ReturnType<typeof setTimeout>;
    const id = session.id;
    let cursor = Math.max(0, ...session.events.map(event => event.id));
    async function stream() {
      let ended = false;
      try {
        const response = await fetch(`/api/sessions/${id}/events?after=${cursor}`, {headers: {Authorization: `Bearer ${token}`}, signal: controller.signal});
        if (!response.ok || !response.body) throw new Error('Conversation updates unavailable');
        const reader = response.body.getReader(); const decoder = new TextDecoder(); let buffer = '';
        while (!controller.signal.aborted) {
          const {value, done} = await reader.read(); if (done) break;
          buffer += decoder.decode(value, {stream: true});
          const messages = buffer.split('\n\n'); buffer = messages.pop() || '';
          for (const message of messages) {
            const line = message.split('\n').find(value => value.startsWith('data: '));
            if (!line || line === 'data: {}') continue;
            const event = JSON.parse(line.slice(6)) as CallEvent;
            cursor = Math.max(cursor, event.id);
            setSession(current => current?.id === id && !current.events.some(e => e.id === event.id) ? {...current, events: [...current.events, event]} : current);
            if (event.type === 'status' && event.payload.status) setVoiceStatus(event.payload.status);
            if (event.type === 'voice_notice' && typeof event.payload.message === 'string') setError(event.payload.message);
            // Captions update locally; fetch account and state changes only.
            if (['state', 'outcome', 'tool_result', 'turn_completed', 'language', 'session_ended', 'provider_error'].includes(event.type)) {
              clearTimeout(debounce);
              debounce = setTimeout(() => {void refreshSession(id, token).catch(() => {});}, 100);
            }
          }
        }
        if (!controller.signal.aborted) ended = !!(await refreshSession(id, token)).ended_at;
      } catch { /* Reconnect after both errors and normal transport EOF. */ }
      finally {
        if (!controller.signal.aborted && !ended) retry = setTimeout(() => {void stream();}, 700);
      }
    }
    void stream();
    const poll = setInterval(() => {void api<Metrics>(`sessions/${id}/metrics`, {token}).then(setMetrics).catch(() => {});}, 5000);
    return () => {controller.abort(); clearTimeout(debounce); clearTimeout(retry); clearInterval(poll);};
  }, [session?.id, !!session?.ended_at, token, refreshSession]);

  useEffect(() => {setCaptions({});}, [session?.id]);
  useEffect(() => {bottom.current?.scrollIntoView({block: 'nearest'});}, [session?.events.length, captions]);
  const receiveCaption = useCallback((caption: LiveCaption) => {
    const key = `${caption.speaker}:${caption.id}`;
    const text = /\botp\b|\bpin\b|password|bank details|upi details|ओटीपी|पासवर्ड|पिन/i.test(caption.text)
      ? '[sensitive content omitted]' : caption.text.replace(/\b\d{4,}\b/g, '[redacted digits]');
    setCaptions(previous => ({...previous, [key]: {id: previous[key]?.id || -Date.now(), timestamp: previous[key]?.timestamp || caption.timestamp,
      type: 'transcript_partial', actor: caption.speaker === 'merchant' ? 'merchant' : 'voice_agent', correlation_id: null,
      payload: {text, segment_id: caption.id, source: 'live_audio_transcription', provisional: !caption.final}}}));
  }, []);

  async function startSession() {
    if (!merchant || active) return;
    setBusy(true); setError(''); setMetrics(emptyMetrics);
    try {
      const current = await api<Session>('sessions', {method: 'POST', body: {merchant_id: merchant.id, mode: 'voice', language, media_consent: consent}});
      setSession(current); setToken(current.token!); setVoiceStatus('connecting');
      sessionStorage.setItem('merchantsave-session', JSON.stringify({id: current.id, token: current.token}));
    } catch (e) {setError((e as Error).message);} finally {setBusy(false);}
  }
  const endSession = useCallback(async (reason = 'user_ended') => {
    if (!session || session.ended_at || endingSession.current === session.id) return;
    endingSession.current = session.id;
    setBusy(true);
    try {
      await voiceControl.current?.disconnect();
      setSession(await api<Session>(`sessions/${session.id}/end`, {method: 'POST', token, body: {reason}}));
    } catch (e) {setError((e as Error).message);} finally {endingSession.current = null; setBusy(false);}
  }, [session, token]);
  async function exportSession(id: string) {
    try {downloadJson(await api(`outcomes/${id}/export`), `${id}.json`);} catch (e) {setError((e as Error).message);}
  }
  function chooseMerchant(id: string) {
    setSelectedId(id); setSession(null); setToken(''); setCaptions({}); setMetrics(emptyMetrics);
    setLanguage(merchants.find(m => m.id === id)?.language_preference || 'hinglish');
    sessionStorage.removeItem('merchantsave-session');
  }

  return <div className="app-shell">
    <aside className="sidebar">
      <Link className="brand" href="/" aria-label="MerchantSave home"><span className="brand-icon"><AudioLines size={22}/></span><span>merchant<span className="brand-light">save</span><small>VOICE AGENT WORKSPACE</small></span></Link>
      <div className="workspace-label">WORKSPACE</div>
      <nav aria-label="Main navigation"><Link className={`nav-item ${view === 'console' ? 'active' : ''}`} href="/" aria-label="Call console" aria-current={view === 'console' ? 'page' : undefined}><Headphones size={18}/>Call console</Link><Link className={`nav-item ${view === 'outcomes' ? 'active' : ''}`} href="/outcomes" aria-label="Call history" aria-current={view === 'outcomes' ? 'page' : undefined}><Activity size={18}/>Call history</Link></nav>
      <div className="sidebar-card"><ShieldCheck size={20}/><h4>Built on trust.</h4><p>Every decision respected.</p></div>
      <div className="sidebar-bottom"><div className="user-row"><div className="user-avatar">M</div><div><strong>MerchantSave</strong><span>Voice workspace</span></div></div></div>
    </aside>
    <main className="main" id="main-content" tabIndex={-1}>
      <header className="topbar"><div className="breadcrumb">Workspace<ChevronRight size={14}/><strong>{title}</strong></div><div className="topbar-right"><span className="synthetic-label"><span className="dot amber-dot"/>Synthetic accounts</span><span className="header-avatar">M</span></div></header>
      <div className="page-content">
        <div className="page-heading"><div><div className="eyebrow">MERCHANT SUPPORT</div><h1>{title}</h1><p>{view === 'console' ? 'A conversation that listens and helps.' : 'Your conversations and confirmed outcomes.'}</p></div><Pill tone={health?.voice.worker_online ? 'green' : 'amber'}><span className="dot"/>{health?.voice.worker_online ? 'Voice ready' : 'Connecting'}</Pill></div>
        {error && <div className="error-banner" role="alert"><XCircle size={18}/><span>{error}</span><button className="icon-button" onClick={() => setError('')} aria-label="Dismiss error"><X size={16}/></button></div>}
        {view === 'console' && <>
          <div className="session-toolbar"><div className="toolbar-start"><Headphones size={17}/><strong>Live conversation</strong></div><div className="language-select"><Languages size={16}/><select aria-label="Conversation language" value={language} disabled={active} onChange={e => setLanguage(e.target.value as Language)}>{Object.entries(languageNames).map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></div></div>
          <div className="console-grid">
            <section className="panel merchant-panel"><div className="panel-header"><h2>Merchant profile</h2><Store size={16}/></div><div className="panel-body">
              <label className="field-label" htmlFor="merchant-select">MERCHANT</label><div className="select-wrap"><select id="merchant-select" aria-label="Merchant" value={selectedId} disabled={active} onChange={e => chooseMerchant(e.target.value)}>{merchants.map(m => <option key={m.id} value={m.id}>{m.display_name}</option>)}</select><ChevronDown size={14}/></div>
              {merchant && <><div className="merchant-identity"><div className="merchant-avatar">{merchant.display_name.split(' ').slice(0, 2).map(n => n[0]).join('')}</div><h3>{merchant.display_name}</h3><Pill tone={merchant.contact_allowed ? 'green' : 'red'}>{merchant.contact_allowed ? 'Contact allowed' : 'Contact suppressed'}</Pill></div>
                <div className="profile-details"><div><span>Business status</span><strong>{label(merchant.business_status)}</strong></div><div><span>Preferred language</span><strong>{languageNames[merchant.language_preference]}</strong></div><div><span>Monthly transactions</span><strong>{merchant.monthly_transactions.toLocaleString('en-IN')}</strong></div></div>
                <div className="subsection-title">CONNECTED DEVICES<span>{merchant.devices.length}</span></div>{merchant.devices.map(d => <div className={`device-card ${session?.device_id === d.id ? 'selected-device' : ''}`} key={d.id}><span className="device-icon"><AudioLines size={22}/></span><div><strong>Soundbox · {d.label}</strong><small>{label(d.status)}</small></div><div className="device-price">₹{d.rental_inr}<small>/ month</small></div></div>)}
                <div className="privacy-note"><LockKeyhole size={13}/><span>The agent verifies identity before discussing account details.</span></div></>}
            </div></section>
            <section className="panel conversation-panel"><div className="panel-header"><h2>Conversation</h2><div className="status-label"><span className={`dot ${active ? 'green-dot pulse' : ''}`}/>{session?.ended_at ? 'Ended' : active ? label(voiceStatus) : 'Ready'}</div></div>
              <div className={`conversation-body ${!session ? 'empty-conversation' : ''}`}>{!session ? <div className="conversation-empty"><div className="orb"><AudioLines size={40}/><span className="orb-ring"/></div><h2>Let’s talk.</h2><p>Start a call and speak naturally in Hindi, English, or Hinglish.</p></div> : <div className="transcript-list" aria-label="Conversation transcript">{transcript.map(e => <div className={`transcript-row ${e.actor === 'merchant' ? 'merchant-turn' : 'agent-turn'}`} key={`${e.actor}:${e.payload.segment_id || e.payload.turn_id || e.id}`}><div className="speaker-avatar">{e.actor === 'merchant' ? <Store size={14}/> : <AudioLines size={15}/>}</div><div className="transcript-content"><div className="speaker-meta"><strong>{e.actor === 'merchant' ? 'Merchant' : 'MerchantSave'}</strong>{e.actor !== 'merchant' && <span className="mini-tag">AI</span>}<time>{timeOf(e.timestamp)}</time></div><p>{e.payload.text}</p>{e.type === 'transcript_partial' && e.payload.provisional !== false ? <small>{e.actor === 'merchant' ? 'Transcribing…' : 'Speaking…'}</small> : e.payload.language && <small>{label(e.payload.language)}</small>}</div></div>)}<div ref={bottom}/></div>}</div>
              <div className="conversation-footer">
                {!active && <label className="consent-label"><input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)}/>I consent to sending microphone audio to LiveKit and Gemini. Audio is not recorded.</label>}
                {active && <VoiceSession ref={voiceControl} sessionId={session.id} token={token} onStatus={setVoiceStatus} onCaption={receiveCaption} onError={(message, fatal) => {setError(message); if (fatal) void endSession('provider_error');}} onDisconnect={() => {void endSession('disconnect');}}/>}
                <div className="call-actions"><span className="session-detail"><span className="dot"/>{session?.ended_at ? 'Session completed' : active ? 'Microphone connected' : 'Ready when you are'}</span>{active ? <button className="button danger" disabled={busy} onClick={() => {void endSession();}}><Square size={14}/>End call</button> : <button className="button primary" disabled={busy || !merchant?.contact_allowed || !health?.voice.configured || !health.voice.worker_online || !consent} onClick={() => {void startSession();}}>{busy ? <Loader2 size={16} className="spin"/> : <Mic size={16}/>} {session ? 'New call' : 'Start call'}</button>}</div>
                {health && !health.voice.configured && <p className="small-text">Voice is not configured yet. Add the server credentials to enable calls.</p>}
              </div>
            </section>
            <aside className="insight-column"><div className="panel"><div className="panel-header"><h2>Response time</h2><Activity size={16}/></div><div className="panel-body"><div className="big-metric">{niceMs(metrics.aggregates.estimated_playout_ms?.p50)}</div><p className="small-text">Estimated time from your last spoken words to the agent’s audio.</p></div></div>
              <div className="panel outcome-card"><div className="panel-header"><h2>Resolution</h2><BadgeCheck size={16}/></div><div className="panel-body">{session?.outcome ? <><Pill tone={outcomeTone(session.outcome)}>{label(session.outcome)}</Pill><p>{session.outcome === 'CANCELLATION_REQUESTED' ? 'Request submitted. Device return and cancellation review are pending.' : session.outcome === 'ESCALATED_TO_HUMAN' || session.outcome === 'SUPPORT_TICKET_CREATED' ? 'Support ticket created. Human review is pending; this is not a live transfer.' : 'Recorded from the confirmed account result.'}</p><button className="text-button" onClick={() => {void exportSession(session.id);}}><ArrowDownToLine size={13}/>Download record</button></> : <p>Your confirmed outcome will appear here.</p>}</div></div>
              {session?.handoff_summary && <div className="panel"><div className="panel-header"><h2>Support handoff</h2><Headphones size={16}/></div><div className="panel-body"><Pill tone="amber">Human review pending</Pill><p><strong>{label(session.handoff_summary.reason)}</strong></p>{session.handoff_summary.merchant_concern && <p>{session.handoff_summary.merchant_concern}</p>}{session.handoff_summary.retention_topics_discussed.length > 0 && <><p className="field-label">DISCUSSED SO FAR</p><p>{[...new Set(session.handoff_summary.retention_topics_discussed)].map(label).join(' · ')}</p></>}{session.handoff_summary.details_and_checks_reported.length > 0 && <details><summary>Merchant’s reported details</summary><ul>{session.handoff_summary.details_and_checks_reported.map((detail, i) => <li key={i}>{detail}</li>)}</ul></details>}<p className="small-text">{session.handoff_summary.next_action}</p></div></div>}
            </aside>
          </div>
          <div className="bottom-note"><ShieldCheck size={14}/><span>Fictional accounts and operations.</span><span className="bottom-note-right">LiveKit + Gemini</span></div>
        </>}
        {view === 'outcomes' && <div className="panel outcomes-panel"><div className="panel-header"><h2>Conversations<span className="count-badge">{outcomes?.sessions.length || 0}</span></h2><button className="text-button" onClick={() => {void refreshHistory().catch(e => setError(e.message));}}><RotateCcw size={14}/>Refresh</button></div>{!outcomes?.sessions.length ? <div className="empty-table"><Activity size={30}/><h3>No calls yet.</h3><p>Your first conversation will appear here.</p><Link className="button primary" href="/">Open call console</Link></div> : <div className="table-scroll"><table><thead><tr><th>MERCHANT</th><th>REASON</th><th>OUTCOME</th><th>STARTED</th><th/></tr></thead><tbody>{outcomes.sessions.map(s => <tr key={s.id}><td><strong>{s.merchant.display_name}</strong></td><td>{label(s.reason)}</td><td><Pill tone={outcomeTone(s.outcome)}>{s.outcome ? label(s.outcome) : 'In progress'}</Pill></td><td>{new Date(s.started_at).toLocaleString()}</td><td><button className="icon-button" aria-label={`Download ${s.id}`} onClick={() => {void exportSession(s.id);}}><ArrowDownToLine size={16}/></button></td></tr>)}</tbody></table></div>}</div>}
      </div>
    </main>
  </div>;
}
