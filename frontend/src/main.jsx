import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';

const icons = import.meta.glob('./assets/icons/*.svg', { eager: true, query: '?url', import: 'default' });
const icon = (name) => icons[`./assets/icons/${name}.svg`];
const api = async (path, options = {}) => {
  const response = await fetch(`/api${path}`, { headers: { 'Content-Type': 'application/json' }, ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Please check your input (${response.status})`);
  return data;
};
const initials = (name = '') => name.split(' ').map(x => x[0]).slice(0, 2).join('').toUpperCase();
const date = (value) => value ? new Date(value).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : 'Not updated';
const count = (contact) => (contact.email_count || 0) + (contact.meeting_count || 0) + (contact.insight_count || 0);
const sections = [
  ['Role & relationships', 'role_scope_and_relationships'], ['Goals & priorities', 'goals_and_priorities'],
  ['Concerns & risks', 'concerns_risks_pain_points'], ['Working style', 'communication_preferences'],
  ['Relationship details', 'notable_personal_details'], ['Open questions', 'open_questions_and_gaps'],
];
const sectionIcons = ['briefcase', 'target', 'shield-alert', 'messages-square', 'user-round', 'circle-help'];

function App() {
  const [contacts, setContacts] = useState([]);
  const [users, setUsers] = useState([]);
  const [viewer, setViewer] = useState('');
  const [selected, setSelected] = useState(null);
  const selectionRef = useRef({ id: null, user: '' });
  const requestRef = useRef(0);
  const [page, setPage] = useState('Contacts');
  const [tab, setTab] = useState('Profile');
  const [profile, setProfile] = useState(null);
  const [notes, setNotes] = useState([]);
  const [teamNotes, setTeamNotes] = useState([]);
  const [events, setEvents] = useState([]);
  const [search, setSearch] = useState('');
  const [modal, setModal] = useState(null);
  const [gmailConnected, setGmailConnected] = useState(false);
  const [person, setPerson] = useState({ name: '', email: '', company: '', title: '' });
  const [noteText, setNoteText] = useState('');
  const [noteKind, setNoteKind] = useState('NOTE');
  const [privateNote, setPrivateNote] = useState(false);
  const [activeNote, setActiveNote] = useState(null);
  const [evidence, setEvidence] = useState(null);
  const [evidencePosition, setEvidencePosition] = useState({});
  const [busy, setBusy] = useState(false);
  const [refreshingId, setRefreshingId] = useState(null);
  const [refreshSeconds, setRefreshSeconds] = useState(0);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [sourceData, setSourceData] = useState(null);
  const [sourceError, setSourceError] = useState('');
  const [sourceAttempt, setSourceAttempt] = useState(0);

  const loadBase = async () => {
    const [c, u, e] = await Promise.all([api(`/contacts?viewer_user_id=${encodeURIComponent(viewer)}`), api('/users'), api('/events')]);
    setContacts(c); setUsers(u); setEvents(e);
    if (u.length) setViewer(existing => existing || u[0].id);
  };
  const loadSelected = async (id = selected, user = viewer) => {
    if (!id) return;
    const request = ++requestRef.current;
    const query = user ? `?viewer_user_id=${encodeURIComponent(user)}` : '';
    const [p, n] = await Promise.all([api(`/contacts/${id}/profile${query}`), api(`/contacts/${id}/insights${query}`)]);
    if (request === requestRef.current && selectionRef.current.id === id && selectionRef.current.user === user) { setProfile(p); setNotes(n); }
  };
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const result = params.get('gmail');
    if (result) {
      if (result === 'connected') { setViewer(params.get('user') || ''); setNotice('Gmail connected.'); }
      else setError(result === 'mismatch' ? 'The Google account does not match the selected user email.' : 'Gmail connection was cancelled.');
      window.history.replaceState({}, '', window.location.pathname);
    }
  }, []);
  useEffect(() => { setGmailConnected(false); if (viewer) api(`/gmail/status/${encodeURIComponent(viewer)}`).then(r => { setGmailConnected(r.connected); if (r.connected && !r.meet_sync_enabled) setNotice('Reconnect Gmail to enable automatic Google Meet transcript sync.'); }).catch(e => setError(e.message)); }, [viewer]);
  useEffect(() => { loadBase().catch(e => setError(e.message)); }, [viewer]);
  useEffect(() => { selectionRef.current = { id: selected, user: viewer }; requestRef.current++; setProfile(null); setNotes([]); loadSelected().catch(e => setError(e.message)); }, [selected, viewer]);
  useEffect(() => { if (page !== 'Team notes' || !contacts.length) return; Promise.all(contacts.map(c => api(`/contacts/${c.id}/insights?viewer_user_id=${encodeURIComponent(viewer)}`).then(items => items.map(item => ({ ...item, contact: c }))))).then(groups => setTeamNotes(groups.flat().sort((a,b) => b.updated_at.localeCompare(a.updated_at)))).catch(e => setError(e.message)); }, [page, contacts, viewer]);
  useEffect(() => {
    let active = true;
    setSourceData(null); setSourceError('');
    if (evidence) api(`/sources/${encodeURIComponent(evidence.source_type)}/${encodeURIComponent(evidence.source_id)}?viewer_user_id=${encodeURIComponent(viewer)}`, { signal: AbortSignal.timeout(15000) })
      .then(data => { if (active) setSourceData(data); })
      .catch(e => { if (active) setSourceError(e.message); });
    return () => { active = false; };
  }, [evidence, viewer, sourceAttempt]);

  const current = contacts.find(c => c.id === selected);
  const filtered = contacts.filter(c => `${c.name} ${c.company}`.toLowerCase().includes(search.toLowerCase()));
  const citations = Object.values(profile?.citations || {});
  const uniqueSources = useMemo(() => [...new Map(citations.map(c => [`${c.source_type}:${c.source_id}`, c])).values()].reverse(), [profile]);
  const allNotes = notes;
  const status = (c) => c?.status === 'error' ? 'Update failed' : c?.status === 'processing' ? 'Updating' : c?.active_version ? (count(c) < 2 ? 'Limited history' : 'Up to date') : 'Needs profile';
  const navigate = (name, id = null) => { selectionRef.current = { id, user: viewer }; requestRef.current++; setProfile(null); setNotes([]); setPage(name); setSelected(id); setTab('Profile'); setEvidence(null); setError(''); setNotice(''); };
  const run = async (task, success) => { setBusy(true); setError(''); try { await task(); await loadBase(); await loadSelected(); setNotice(success); setModal(null); } catch (e) { setError(e.message); } finally { setBusy(false); } };
  const refresh = async () => {
    if (!current || busy) return;
    const id = current.id;
    const startingVersion = current.active_version || 0;
    setBusy(true); setRefreshingId(id); setError(''); setNotice(''); setRefreshSeconds(0);
    try {
      await api(`/contacts/${id}/refresh?background=true`, { method: 'POST' });
      let processingSeen = false;
      for (let attempt = 0; attempt < 90; attempt++) {
        await new Promise(resolve => setTimeout(resolve, 2000));
        setRefreshSeconds((attempt + 1) * 2);
        const next = await api(`/contacts/${id}/profile?viewer_user_id=${encodeURIComponent(viewer)}`);
        if (selectionRef.current.id === id && selectionRef.current.user === viewer) setProfile(next);
        if (next.status === 'processing') processingSeen = true;
        if (next.status === 'error' && (processingSeen || attempt >= 2)) throw new Error(next.last_error || 'Profile update failed.');
        if ((processingSeen || next.active_version > startingVersion) && next.status === 'idle') {
          await loadBase(); if (selectionRef.current.id === id && selectionRef.current.user === viewer) await loadSelected(id, viewer);
          setNotice(`${current.name}'s profile is up to date.`);
          return;
        }
      }
      throw new Error('The profile is still updating after three minutes. Check the backend terminal for the Gemini error, then try again.');
    } catch (e) { setError(e.message); }
    finally { setBusy(false); setRefreshingId(null); await loadBase().catch(() => {}); }
  };
  const connectGmail = async () => {
    setBusy(true); setError('');
    try { const data = await api(`/gmail/connect/${encodeURIComponent(viewer)}`, { method: 'POST' }); window.location.assign(data.authorization_url); }
    catch (e) { setError(e.message); setBusy(false); }
  };
  const disconnectGmail = async () => {
    setBusy(true); setError('');
    try { await api(`/gmail/connection/${encodeURIComponent(viewer)}`, { method: 'DELETE' }); setGmailConnected(false); setNotice('Gmail disconnected locally. Imported emails remain in the app.'); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const syncGmail = async () => {
    if (!current || !viewer || busy) return;
    const id = current.id, user = viewer, version = current.active_version || 0;
    setBusy(true); setError(''); setNotice('');
    try {
      const result = await api(`/gmail/contacts/${encodeURIComponent(id)}/sync`, { method: 'POST', body: JSON.stringify({user_id: user}) });
      await loadBase();
      if (result.refresh_queued) { setNotice(`Processed ${result.processed} emails. Updating the profile in the background.`); watchNoteRefresh(id, user, version, 'Gmail sync'); }
      else setNotice(`No usable emails found. ${result.skipped} messages skipped.`);
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const addPerson = async (event) => {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const isUser = modal === 'add-user';
      const created = await api(isUser ? '/users' : '/contacts', { method: 'POST', body: JSON.stringify(person) });
      await loadBase(); setModal(null); setPerson({ name: '', email: '', company: '', title: '' });
      if (isUser) { setViewer(created.id); setNotice('User added. Connect Gmail to sync conversations.'); }
      else { navigate('Contacts', created.id); setNotice('Contact added.'); }
    } catch (e) { setError(typeof e.message === 'string' ? e.message : 'Please check the entered details.'); } finally { setBusy(false); }
  };
  const openNote = (kind = 'NOTE', note = null) => { setError(''); setNoteKind(kind); setActiveNote(note); setNoteText(note?.text || ''); setPrivateNote(!!note?.is_private); setModal('note'); };
  const watchNoteRefresh = async (id, user, version, action = 'Note saved') => {
    try {
      let processingSeen = false;
      for (let attempt = 0; attempt < 150; attempt++) {
        await new Promise(resolve => setTimeout(resolve, 2000));
        const next = await api(`/contacts/${encodeURIComponent(id)}/profile?viewer_user_id=${encodeURIComponent(user)}`);
        if (next.status === 'processing') processingSeen = true;
        if (next.status === 'error' && (processingSeen || attempt >= 2)) throw new Error(next.last_error || 'Profile update failed.');
        if (next.status === 'idle' && (processingSeen || next.active_version > version)) {
          await loadBase();
          if (selectionRef.current.id === id && selectionRef.current.user === user) {
            await loadSelected(id, user);
            setNotice(next.last_error ? `${action}; profile updated with a warning: ${next.last_error}` : `${action} and profile updated.`);
          }
          return;
        }
      }
      throw new Error('The profile update is taking longer than expected.');
    } catch (e) {
      if (selectionRef.current.id === id && selectionRef.current.user === user) setError(`${action}, but the profile update did not complete: ${e.message}`);
      await loadBase().catch(() => {});
    }
  };
  const saveNote = async () => {
    if (!noteText.trim() || !current || !viewer || busy) return;
    const id = current.id, user = viewer, version = current.active_version || 0;
    const path = activeNote ? `/insights/${activeNote.id}` : `/contacts/${current.id}/insights`;
    const payload = { text: noteText.trim(), kind: noteKind, is_private: privateNote, refresh_now: false, ...(activeNote ? {} : { user_id: viewer }) };
    setBusy(true); setError('');
    try {
      await api(path, { method: activeNote ? 'PATCH' : 'POST', body: JSON.stringify(payload) });
      setModal(null); setNotice('Note saved. Updating the profile in the background.');
      watchNoteRefresh(id, user, version);
      await Promise.all([loadBase(), loadSelected(id, user)]).catch(() => {});
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  };
  const deleteNote = () => activeNote && run(() => api(`/insights/${activeNote.id}`, { method: 'DELETE' }), 'Note deleted.');
  const applyEvent = (event) => {
    if (!event) return;
    run(() => api(`/events/${encodeURIComponent(event.id)}/apply`, { method: 'POST' }), 'Update applied.');
  };
  const evidenceTrigger = useRef(null);
  const openEvidence = (claim, event) => {
    if (evidence && evidenceTrigger.current === event.currentTarget) {
      setEvidence(null);
      evidenceTrigger.current = null;
      return;
    }
    evidenceTrigger.current = event.currentTarget;
    const rect = event.currentTarget.getBoundingClientRect();
    const width = Math.min(340, window.innerWidth - 20);
    setEvidencePosition({ left: Math.max(10, Math.min(rect.left, window.innerWidth - width - 10)) + window.scrollX, top: rect.bottom + window.scrollY + 8 });
    setEvidence(claim);
  };
  const sourceType = (c) => c.source_type === 'email' ? 'Email' : c.source_type === 'transcript' ? 'Meeting transcript' : 'Teammate note';
  const sourceTitle = (c) => c.restricted ? 'Private source' : c.claim_text || sourceType(c);

  return <div className="app">
    <aside className="sidebar">
      <div className="brand"><div className="brandmark"><img src={icon('brand-sheet')} /></div><div>Contact Profile<br/>Agent</div></div>
      <nav className="mainnav">
        {['Contacts', 'Activity', 'Team notes'].map((item, i) => <button key={item} className={`navitem ${page === item ? 'active' : ''}`} onClick={() => navigate(item)}><img src={icon(['users-nav','activity','notebook'][i])}/>{item}</button>)}
      </nav>
      <div className="side-label">CONTACTS</div>
      <div className="contactnav">{contacts.map(c => <button key={c.id} className={`contactlink ${selected === c.id ? 'active' : ''}`} onClick={() => navigate('Contacts', c.id)}><span className="mini-avatar">{initials(c.name)}</span><span>{c.name}</span></button>)}</div>
      <div className="sidebar-bottom"><span className="mini-avatar user-avatar">{initials(users.find(u => u.id === viewer)?.name || 'User')}</span><div><strong>{users.find(u => u.id === viewer)?.name || 'Sales team'}</strong><small>Sales team</small></div></div>
    </aside>
    <main className="main">
      <header className="topbar"><div className="crumb"><button onClick={() => navigate(page)}>{page}</button>{current && <><span>›</span><strong>{current.name}</strong></>}</div><div className="top-actions"><button className="button secondary" onClick={() => { setError(''); setPerson({ name: '', email: '', company: '', title: '' }); setModal('add-user'); }}>+ Add user</button><button className="button secondary" onClick={() => { setError(''); setPerson({ name: '', email: '', company: '', title: '' }); setModal('add-contact'); }}>+ Add contact</button><select aria-label="Viewing as teammate" value={viewer} onChange={e => { selectionRef.current = { id: selected, user: e.target.value }; requestRef.current++; setProfile(null); setNotes([]); setViewer(e.target.value); }}>{users.map(u => <option key={u.id} value={u.id}>Viewing as {u.name}</option>)}</select>{gmailConnected ? <button className="button secondary" disabled={busy} onClick={disconnectGmail}>Disconnect Gmail</button> : <button className="button secondary" disabled={busy || !viewer} onClick={connectGmail}>Connect Gmail</button>}<button className="button secondary" onClick={() => setModal('simulate')}>Simulate update</button><button className="button primary" onClick={() => current ? openNote() : setModal('choose-contact')}>+ Add note</button></div></header>
      <div className="content">
        {error && <div className="banner danger">{error}<button onClick={() => setError('')}>×</button></div>}
        {notice && <div className="banner success">{notice}<button onClick={() => setNotice('')}>×</button></div>}
        {page === 'Contacts' && !current && <><div className="page-head"><h1>Contacts</h1><p>Review a contact’s priorities and the conversations behind them.</p></div><section className="card"><div className="card-head"><h2>All contacts <span className="count">{filtered.length}</span></h2><input className="search" placeholder="Search by name or company" value={search} onChange={e => setSearch(e.target.value)}/></div><div className="table-wrap"><table><thead><tr><th>Contact</th><th>Company</th><th>Sources</th><th>Profile status</th><th>Last updated</th><th></th></tr></thead><tbody>{filtered.map(c => <tr key={c.id} onClick={() => navigate('Contacts', c.id)}><td><div className="person"><span className="avatar">{initials(c.name)}</span><span><strong>{c.name}</strong><small>{c.title}</small></span></div></td><td>{c.company}</td><td>{count(c)}</td><td><span className={`status ${c.status === 'error' ? 'failed' : c.active_version ? 'good' : 'muted'}`}>{status(c)}</span></td><td>{date(c.updated_at)}</td><td>›</td></tr>)}</tbody></table>{!filtered.length && <p className="empty">No contacts found.</p>}</div></section><section className="card recent"><div className="card-head"><h2>Recent activity</h2><button className="link" onClick={() => navigate('Activity')}>View all activity →</button></div><div className="rows">{events.slice(0, 3).map(e => <button className="activity-row" key={e.id} onClick={() => navigate('Contacts', e.contact_id)}><span className="row-icon">✦</span><span><strong>{e.description}</strong><small>{contacts.find(c => c.id === e.contact_id)?.name} · {e.event_type.replaceAll('_',' ').toLowerCase()}</small></span><span className="row-right">{e.applied ? 'Applied' : 'Upcoming'} ›</span></button>)}</div></section></>}
        {page === 'Contacts' && current && <><div className="profile-head"><span className="hero-avatar">{initials(current.name)}</span><div className="identity"><div className="name-line"><h1>{current.name}</h1><span className={`status ${current.status === 'error' ? 'failed' : current.active_version ? 'good' : 'muted'}`}>{status(current)}</span></div><p>{current.title} <span className="dot">·</span> {current.company}</p><a href={`mailto:${current.email}`}>{current.email}</a></div><div className="identity-meta"><span>Updated {date(current.updated_at)}</span><span>{count(current)} sources</span><button className="button secondary" onClick={syncGmail} disabled={busy || !gmailConnected} title={gmailConnected ? "" : "Connect Gmail first"}>Sync Gmail</button><button className="link" onClick={refresh} disabled={busy}>{refreshingId === current.id ? 'Updating…' : 'Refresh profile'}</button></div></div>
          {refreshingId === current.id && <div className="banner info">Updating {current.name}'s profile from source conversations… {refreshSeconds}s elapsed. You can still read the saved profile.</div>}
          {current.status === 'error' && <div className="banner danger">The update failed. Your last saved profile is still available. <button className="link" onClick={refresh}>Retry update</button></div>}
          <div className="tabs">{['Profile','Activity','Sources'].map(t => <button key={t} className={tab === t ? 'selected' : ''} onClick={() => { setTab(t); setEvidence(null); }}>{t}</button>)}</div>
          {tab === 'Profile' && <div className="profile-grid"><div className="sections"><section className="profile-section"><div className="section-title"><h2><img className="section-icon" src={icon('sparkles')}/>Overview</h2></div><p>{profile?.profile?.overview_summary || 'No profile has been generated yet. Refresh this contact to summarize the available conversations.'}</p></section>{sections.map(([title,key],index) => <section className="profile-section" key={key}><div className="section-title"><h2><img className="section-icon" src={icon(sectionIcons[index])}/>{title}</h2></div>{profile?.profile?.[key]?.length ? profile.profile[key].map((item,i) => <div className="bullet" key={i}><span>{item.statement}</span>{item.citation_claim_ids?.map(id => profile.citations?.[id] && <button className="source-pill" key={id} onClick={e => openEvidence(profile.citations[id], e)}>{sourceType(profile.citations[id])} ↗</button>)}</div>) : <p className="quiet">No details confirmed yet.</p>}</section>)}</div></div>}
          {tab === 'Activity' && <section className="card"><div className="card-head"><h2>Contact activity</h2><span className="quiet">Newest first</span></div><div className="rows">{uniqueSources.length ? uniqueSources.map((c,i) => <button className="activity-row" key={i} onClick={e => openEvidence(c, e)}><span className="row-icon">{c.source_type === 'email' ? '✉' : c.source_type === 'transcript' ? '▤' : '✎'}</span><span><strong>{sourceTitle(c)}</strong><small>{sourceType(c)} · {c.speaker_label || current.name}</small></span><span className="row-right">{date(c.source_timestamp)} ›</span></button>) : <p className="empty">Refresh the profile to see activity.</p>}</div></section>}
          {tab === 'Sources' && <section className="card"><div className="card-head"><div><h2>Source library <span className="count">{uniqueSources.length} unique sources</span></h2><p className="quiet">{['email','transcript','insight'].map(t => `${uniqueSources.filter(c => c.source_type === t).length} ${t === 'insight' ? 'notes' : t === 'transcript' ? 'transcripts' : 'emails'}`).join('   ')}</p></div></div><div className="rows">{uniqueSources.length ? uniqueSources.map((c,i) => <button className="activity-row" key={i} onClick={e => openEvidence(c, e)}><span className="row-icon">{c.source_type === 'email' ? '✉' : c.source_type === 'transcript' ? '▤' : '✎'}</span><span><strong>{sourceTitle(c)}</strong><small>{sourceType(c)} · {c.speaker_label || current.name}</small></span><span className="row-right">{date(c.source_timestamp)} ›</span></button>) : <p className="empty">No sources available yet.</p>}</div></section>}
          {evidence && <div className="evidence-overlay" style={evidencePosition}><EvidencePanel data={sourceData} error={sourceError} retry={() => setSourceAttempt(n => n + 1)} claim={evidence} close={() => setEvidence(null)} /></div>}
        </>}
        {page === 'Activity' && <><div className="page-head"><h1>Activity</h1><p>Recent conversations and notes across all contacts.</p></div><section className="card"><div className="card-head"><h2>Recent activity</h2><span className="quiet">Newest first</span></div><div className="rows">{events.map(e => <button key={e.id} className="activity-row" onClick={() => navigate('Contacts', e.contact_id)}><span className="row-icon">✦</span><span><strong>{e.description}</strong><small>{contacts.find(c => c.id === e.contact_id)?.name} · {e.event_type.replaceAll('_', ' ').toLowerCase()}</small></span><span className="row-right">{e.applied ? 'Applied' : 'Upcoming'} ›</span></button>)}</div></section></>}
        {page === 'Team notes' && <><div className="page-head"><h1>Team notes</h1><p>Review notes and corrections shared by your sales team.</p></div><section className="card"><div className="card-head"><h2>Notes & corrections</h2><span className="quiet">Newest first</span></div>{teamNotes.length ? teamNotes.map(n => <div className="note-row" key={n.id}><div><span className="source-pill">{n.kind === 'FEEDBACK' ? 'Correction' : 'Team note'}</span><p>{n.text}</p><small>{n.author_name} · {date(n.updated_at)} · {n.contact.name}</small><div><button className="link" onClick={() => navigate('Contacts', n.contact.id)}>View {n.contact.name.split(' ')[0]}'s profile →</button></div></div>{n.user_id === viewer && <div className="note-actions"><button onClick={() => { navigate('Contacts', n.contact.id); openNote(n.kind,n); }}>Edit</button><button onClick={() => { navigate('Contacts', n.contact.id); setActiveNote(n); setModal('delete'); }}>Delete</button></div>}</div>) : <p className="empty">No notes yet.</p>}</section></>}
        {current && page === 'Contacts' && notes.length > 0 && <section className="card notes-card"><div className="card-head"><h2>Team notes</h2><button className="link" onClick={() => openNote()}>+ Add note</button></div>{allNotes.map(n => <div className="note-row" key={n.id}><div><span className="source-pill">{n.kind === 'FEEDBACK' ? 'Correction' : 'Team note'}</span><p>{n.text}</p><small>{n.author_name} · {date(n.updated_at)}{n.is_private ? ' · Private' : ''}</small></div>{n.user_id === viewer && <div className="note-actions"><button onClick={() => openNote(n.kind,n)}>Edit</button><button onClick={() => { setActiveNote(n); setModal('delete'); }}>Delete</button></div>}</div>)}</section>}
      </div>
    </main>
    {modal && <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget && !busy) setModal(null); }}><div className="modal"><button className="close" disabled={busy} onClick={() => setModal(null)}>×</button>{error && <div className="banner danger" role="alert">{error}</div>}
      {(modal === 'add-user' || modal === 'add-contact') && <form onSubmit={addPerson}><h2>{modal === 'add-user' ? 'Add user' : 'Add contact'}</h2><p className="quiet">{modal === 'add-user' ? 'Create a local user, then connect the matching Gmail account.' : 'Add someone whose conversations you want to profile. Syncing imports their emails and may send them to your configured AI provider.'}</p>{[['name', 'Name'], ['email', 'Email'], ...(modal === 'add-contact' ? [['company', 'Company (optional)'], ['title', 'Role (optional)']] : [])].map(([key, label]) => <div key={key}><label className="field-label" htmlFor={`person-${key}`}>{label}</label><input id={`person-${key}`} className="search" type={key === 'email' ? 'email' : 'text'} required={key === 'name' || key === 'email'} value={person[key]} onChange={e => setPerson({ ...person, [key]: e.target.value })}/></div>)}<div className="modal-foot"><span></span><div><button type="button" className="button secondary" onClick={() => setModal(null)}>Cancel</button><button className="button primary" disabled={busy}>{busy ? 'Saving…' : 'Add'}</button></div></div></form>}
      {modal === 'choose-contact' && <><h2>Choose a contact</h2><p className="quiet">Select a contact before adding a note.</p>{contacts.map(c => <button className="choice" key={c.id} onClick={() => { navigate('Contacts',c.id); openNote(); }}><span className="avatar">{initials(c.name)}</span>{c.name}<span>›</span></button>)}</>}
      {modal === 'simulate' && <><h2>Simulate update</h2><p className="quiet">Apply one staged CRM event and update its contact profile.</p><div className="event-list">{events.filter(e => !e.applied && (!current || e.contact_id === current.id)).map(e => <button className="choice" key={e.id} disabled={busy} onClick={() => applyEvent(e)}><span className="row-icon">✦</span><span><strong>{e.event_type.replaceAll('_',' ')}</strong><small>{e.description}</small></span><span>›</span></button>)}{!events.some(e => !e.applied && (!current || e.contact_id === current.id)) && <p className="empty">No staged events remain for this contact.</p>}</div></>}
      {modal === 'note' && <><h2>{activeNote ? 'Edit note' : noteKind === 'FEEDBACK' ? 'Add correction' : 'Add note'}</h2><div className="modal-contact"><span className="avatar">{initials(current?.name)}</span><span><strong>{current?.name}</strong><small>{current?.company}</small></span></div><div className="segmented"><button className={noteKind === 'NOTE' ? 'selected' : ''} onClick={() => setNoteKind('NOTE')}>Note</button><button className={noteKind === 'FEEDBACK' ? 'selected' : ''} onClick={() => setNoteKind('FEEDBACK')}>Correction</button></div><label className="field-label" htmlFor="note-text">{noteKind === 'FEEDBACK' ? 'Corrected information' : 'Note'}</label><textarea id="note-text" value={noteText} onChange={e => setNoteText(e.target.value)} placeholder="Write what the team should know…" rows="5"/><label className="check"><input type="checkbox" checked={privateNote} onChange={e => setPrivateNote(e.target.checked)}/> Private note</label><div className="modal-foot"><span>{users.find(u => u.id === viewer)?.name} · {privateNote ? 'Only visible to you' : 'Visible to the sales team'}</span><div><button className="button secondary" onClick={() => setModal(null)}>Cancel</button><button className="button primary" disabled={busy || !noteText.trim()} onClick={saveNote}>{busy ? 'Saving…' : activeNote ? 'Save changes' : noteKind === 'FEEDBACK' ? 'Save correction' : 'Save note'}</button></div></div></>}
      {modal === 'delete' && <><h2>Delete this note?</h2><div className="modal-contact"><span className="avatar">{initials(current?.name)}</span><span><strong>{current?.name}</strong><small>{current?.company}</small></span></div><p>{activeNote?.text}</p><p className="quiet">This will remove the note and any profile details supported only by it. You can’t undo this action.</p><div className="modal-foot"><span></span><div><button className="button secondary" onClick={() => setModal(null)}>Cancel</button><button className="button destructive" disabled={busy} onClick={deleteNote}>Delete note</button></div></div></>}
    </div></div>}
  </div>;
}

function EvidencePanel({ data, error, retry, claim, close }) {
  return <aside className="evidence"><div className="evidence-head"><h2>Source evidence</h2><button onClick={close}>×</button></div><div className="evidence-body"><span className="source-pill">{claim.source_type === 'email' ? 'Email' : claim.source_type === 'transcript' ? 'Meeting transcript' : 'Teammate note'}</span><h3>{data?.title || (claim.restricted ? 'Private source' : claim.claim_text)}</h3><p className="quiet">{data?.subtitle || date(claim.source_timestamp)}</p>{data ? <><div className="quote">{data.content || 'No source content available.'}</div><h4>{data.restricted ? 'Access' : 'How this was used'}</h4><p>{data.restricted ? 'This source is only visible to its owner.' : claim.claim_text}</p></> : error ? <div role="alert"><p>Unable to load source: {error}</p><button className="link" onClick={retry}>Try again</button></div> : <p className="quiet">Loading source…</p>}</div><button className="button secondary back" onClick={close}>← Back</button></aside>;
}

createRoot(document.getElementById('root')).render(<App />);
