import { paidPlans } from './plans'
import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ArrowRight, ArrowUpRight, BriefcaseBusiness, CalendarDays,
  ChevronDown, ChevronRight, CircleHelp, Compass,
  Clock3, FileCheck2, FileText, LayoutDashboard, LogOut, MessageSquare, Plus, Search,
  ShieldCheck, X,
} from 'lucide-react'
import { api, formatDate, getDemoConfig, getDemoSession, readableState, roles, titleCase } from './api'
import { CaseDetail, CompanyProfile } from './workspace'
import Home from './index'
import './style.css'

const initialSession = sessionStorage.getItem('bidgenuis-token') || ''
const initials = name => name.split(' ').slice(0, 2).map(part => part[0]).join('').toUpperCase()
const isReady = item => ['released', 'archived'].includes(item.state)

function Brand() {
  return <div className="brand"><span className="brand-icon"><Compass size={20} strokeWidth={2.4} /></span>Tender<span>IQ</span></div>
}

function Badge({ state }) {
  const tone = isReady({ state }) ? 'green' : state === 'draft' ? 'neutral' :
    ['analysis_failed', 'returned_for_correction'].includes(state) ? 'red' : 'amber'
  return <span className={`badge ${tone}`}><i />{readableState(state)}</span>
}

function Shell({ user, demo, onRole, onSignOut, page, navigate, children }) {
  const [roleMenu, setRoleMenu] = useState(false)
  const [mobileMenu, setMobileMenu] = useState(false)
  const nav = [
    ['overview', 'Overview', LayoutDashboard],
    ['tenders', 'Tender cases', BriefcaseBusiness],
    ['reports', 'Reports', FileCheck2],
    ...(user.role === 'customer' ? [['profile', 'Company profile', ShieldCheck]] : []),
  ]
  const jump = target => { navigate(target); setMobileMenu(false) }
  return <div className="shell">
    <aside className={`sidebar ${mobileMenu ? 'expanded' : ''}`}>
      <a className="brand-button" href="/"><Brand /></a>
      <div className="workspace-label"><span>WORKSPACE</span><button className="menu-mobile" onClick={() => setMobileMenu(!mobileMenu)} aria-label="Toggle navigation" aria-expanded={mobileMenu}><ChevronDown size={18} /></button></div>
      <nav aria-label="Workspace">{nav.map(([id, label, Icon]) =>
        <button key={id} className={(id === page || (id === 'tenders' && page === 'case')) ? 'selected' : ''} onClick={() => jump(id)}>
          <Icon size={19} /><span>{label}</span>
        </button>)}</nav>
      <div className="sidebar-bottom">
        <a className="help" href={(import.meta.env.VITE_API_BASE_URL || '') + '/docs'} target="_blank" rel="noreferrer"><CircleHelp size={18} /> API documentation <ArrowUpRight size={14} /></a>
        <div className="account"><span className="avatar">{initials(user.name)}</span><div><strong>{user.name}</strong><small>{roles[user.role]}</small></div><button className="icon-button" aria-label="Sign out" title="Sign out" onClick={onSignOut}><LogOut size={17} /></button></div>
      </div>
    </aside>
    <main className="main">
      <header className="topbar">
        <div className="breadcrumb"><span>Workspace</span><ChevronRight size={14} /><strong>{page === 'case' ? 'Tender details' : nav.find(([id]) => id === page)?.[1]}</strong></div>
        {demo && <div className="demo-wrap">
          <button className="demo-button" aria-expanded={roleMenu} onClick={() => setRoleMenu(!roleMenu)}><span /> Demo workspace <ChevronDown size={14} /></button>
          {roleMenu && <div className="role-menu"><strong>View as</strong>{Object.entries(roles).map(([role, label]) =>
            <button key={role} onClick={() => { setRoleMenu(false); onRole(role) }}>{label}{role === user.role && <span>Current</span>}</button>)}</div>}
        </div>}
      </header>
      <div className="content">{children}</div>
    </main>
  </div>
}

function CaseTable({ cases, open, action = 'Open tender' }) {
  return cases.length ? <div className="table-scroll"><table>
    <thead><tr><th>Tender</th><th>Plan</th><th>Status</th><th>Expected delivery</th><th><span className="sr-only">Open tender</span></th></tr></thead>
    <tbody>{cases.map(item => <tr key={item.id}>
      <td><button className="row-title" onClick={() => open(item.id)}><span className="file-icon"><FileText size={18} /></span><span><strong>{item.title}</strong><small>Added {formatDate(item.created_at)}</small></span></button></td>
      <td>{titleCase(item.tier)}</td><td><Badge state={item.state} /></td><td>{formatDate(item.due_date)}</td>
      <td><button className="icon-button row-arrow" aria-label={`${action}: ${item.title}`} onClick={() => open(item.id)}><ChevronRight size={19} /></button></td>
    </tr>)}</tbody>
  </table></div> : <div className="empty"><FileText size={27} /><strong>No matching tenders</strong><p>New cases will appear here as they’re added.</p></div>
}

function Overview({ user, cases, open, navigate, create }) {
  const ready = cases.filter(isReady)
  const active = cases.filter(item => item.state !== 'draft' && !isReady(item))
  const activeContact = cases.find(item => item.relationship_manager)
  const next = cases.filter(item => item.due_date && !isReady(item)).sort((a, b) => a.due_date.localeCompare(b.due_date))[0]
  const customer = user.role === 'customer'
  return <>
    <section className="hero">
      <div className="hero-orbit orbit-one" /><div className="hero-orbit orbit-two" /><div className="hero-orbit orbit-three" />
      <div className="hero-content">
        <div className="hero-label"><span /> {customer ? 'TENDER WORKSPACE' : 'OPERATIONS WORKSPACE'}</div>
        <h1>Welcome, {user.name.split(' ')[0]}.</h1>
        <p>{customer ? 'Submit a tender, track its assessment, and get the evidence you need to decide whether to bid.' :
          'Manage tender cases, review evidence, and track reports through to delivery.'}</p>
        <button className="button primary" onClick={customer ? create : () => navigate('tenders')}>
          {customer ? <Plus size={19} /> : <BriefcaseBusiness size={18} />}{customer ? 'New tender case' : 'View assigned cases'}<ArrowRight size={17} />
        </button>
      </div>
      <div className="hero-decoration" aria-hidden="true"><div className="hero-dial"><Compass size={55} strokeWidth={1.3} /></div><span className="hero-dot" /></div>
    </section>
    <div className="stats">
      {[
        ['Tender cases', cases.length, BriefcaseBusiness, 'mint', 'tenders'],
        ['Assessments in progress', active.length, Clock3, 'gold', 'tenders'],
        ['Reports ready', ready.length, FileCheck2, 'lime', 'reports'],
      ].map(([label, value, Icon, color, target]) => <button className="stat panel" key={label} onClick={() => navigate(target)}>
        <span className={`stat-icon ${color}`}><Icon size={21} /></span><span><strong>{value}</strong><small>{label}</small></span><ArrowUpRight className="stat-arrow" size={16} />
      </button>)}
    </div>
    <div className="overview-grid">
      <section className="panel recent">
        <div className="panel-head"><div><h2>Recent tenders</h2><p>Follow the progress of your latest cases.</p></div><button className="text-button" onClick={() => navigate('tenders')}>View all <ArrowRight size={15} /></button></div>
        <CaseTable cases={cases.slice(0, 5)} open={open} />
      </section>
      <aside className="overview-side">
        {customer && <section className="panel contact">
          <div className="contact-title"><MessageSquare size={18} /><h2>Your support</h2></div>
          {activeContact?.relationship_manager_name ? <div className="contact-person"><span className="avatar">{initials(activeContact.relationship_manager_name)}</span><div><strong>{activeContact.relationship_manager_name}</strong><small>Relationship manager</small></div></div> :
            <p>{activeContact ? 'Open your tender to reach your assigned contact.' : 'Your relationship manager will appear once a case is assigned.'}</p>}
          {activeContact && <button className="button secondary" onClick={() => open(activeContact.id, 'messages')}><MessageSquare size={16} /> Message your contact</button>}
        </section>}
        <section className="panel next">
          <div className="contact-title"><CalendarDays size={18} /><h2>Next delivery</h2></div>
          {next ? <><strong>{formatDate(next.due_date)}</strong><button className="text-button" onClick={() => open(next.id)}>{next.title} <ChevronRight size={16} /></button></> :
            <p>Expected delivery dates appear here once scheduled.</p>}
        </section>
      </aside>
    </div>
  </>
}

function Tenders({ cases, open, create, user, reports }) {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('all')
  const filtered = cases.filter(item => (!reports || isReady(item)) &&
    (filter === 'all' || (filter === 'active' ? !isReady(item) && item.state !== 'draft' :
      filter === 'ready' ? isReady(item) : item.state === filter)) &&
    `${item.title} ${item.tier}`.toLowerCase().includes(query.toLowerCase()))
  return <>
    <div className="page-heading"><div><h1>{reports ? 'Reports' : 'Tender cases'}</h1><p>{reports ? 'Find approved reports and download your evidence packs.' : 'Open a case to view documents, updates and next steps.'}</p></div>
    {!reports && user.role === 'customer' && <button className="button primary" onClick={create}><Plus size={19} /> New tender case</button>}</div>
    <section className="panel">
      <div className="toolbar"><label className="search"><Search size={17} /><input aria-label="Search tenders" placeholder="Search tenders…" value={query} onChange={event => setQuery(event.target.value)} /></label>
        {!reports && <select aria-label="Filter cases by status" value={filter} onChange={event => setFilter(event.target.value)}>
          <option value="all">All statuses</option><option value="active">In progress</option><option value="draft">Draft</option><option value="ready">Report ready</option>
        </select>}</div>
      <CaseTable cases={filtered} open={id => open(id, reports ? 'reports' : undefined)} />
    </section>
  </>
}

function CreateCase({ close, save, error, busy }) {
  const dialog = useRef(null)
  useEffect(() => { dialog.current.showModal() }, [])
  return <dialog ref={dialog} onCancel={close} className="dialog">
    <div className="dialog-heading"><div><h2>New tender case</h2><p>Create a case, then upload the tender pack.</p></div><button className="icon-button" aria-label="Close" onClick={close}><X size={21} /></button></div>
    <form onSubmit={event => { event.preventDefault(); save(Object.fromEntries(new FormData(event.currentTarget))) }}>
      <label>Tender title<input required name="title" maxLength={200} placeholder="e.g. Digital Services Framework" /></label>
      <label>Assessment plan<select name="tier"><option value="free">Free · Tender overview</option>{paidPlans.map(plan => <option key={plan.id} value={plan.id}>{plan.name} · {plan.price}</option>)}</select></label>
      <details><summary>What should I upload?</summary><p>Start with the invitation to tender, evaluation criteria, schedules and buyer addenda. Business cases also use your reusable confirmed company profile.</p></details>
      {error && <p className="notice error" role="alert">{error}</p>}
      <div className="button-row"><button type="button" className="button secondary" onClick={close}>Cancel</button><button className="button primary" disabled={busy}>{busy ? 'Creating…' : 'Create case'} <ArrowRight size={17} /></button></div>
    </form>
  </dialog>
}

function Login({ onLogin, demo, onRole, error, busy }) {
  return <div className="login-screen"><div className="login-card panel"><a href="/" aria-label="TenderIQ home"><Brand /></a><h1>Open your workspace</h1><p>Enter the access token issued by your workspace administrator.</p>
    <form onSubmit={event => { event.preventDefault(); onLogin(new FormData(event.currentTarget).get('token').trim()) }}>
      <label>Access token<input name="token" type="password" autoComplete="off" required /></label>
      {error && <p className="notice error" role="alert">{error}</p>}
      <button className="button primary" disabled={busy}>Continue <ArrowRight size={17} /></button>
      {demo && <button type="button" className="button secondary" disabled={busy} onClick={() => onRole('customer')}>Open demo workspace</button>}
    </form></div></div>
}

function App() {
  const [token, setToken] = useState(initialSession)
  const [user, setUser] = useState(null)
  const [demo, setDemo] = useState(false)
  const [loading, setLoading] = useState(true)
  const [loginError, setLoginError] = useState('')
  const [cases, setCases] = useState([])
  const [loadError, setLoadError] = useState('')
  const [view, setView] = useState({ page: 'overview' })
  const [create, setCreate] = useState(false)
  const [createError, setCreateError] = useState('')
  const [creating, setCreating] = useState(false)
  const call = (path, options = {}) => api(path, { ...options, token })

  async function signIn(value) {
    const [identity, items] = await Promise.all([api('/me', { token: value }), api('/cases', { token: value })])
    sessionStorage.setItem('bidgenuis-token', value)
    if (location.pathname === '/auth') history.replaceState(null, '', '/dashboard')
    setToken(value); setUser(identity); setCases(items); setView({ page: 'overview' }); setLoadError('')
  }

  async function authenticate(loadToken) {
    setLoginError(''); setLoading(true)
    try { await signIn(await loadToken()) }
    catch (error) { setLoginError(error.message); return error.status }
    finally { setLoading(false) }
  }

  const switchRole = role => authenticate(async () => (await getDemoSession(role)).token)

  useEffect(() => {
    async function init() {
      const config = await getDemoConfig().catch(() => ({ enabled: false }))
      setDemo(config.enabled)
      if (location.pathname === '/auth') {
        setLoading(false)
      } else if (initialSession) {
        const status = await authenticate(() => initialSession)
        if (status === 401) {
          sessionStorage.removeItem('bidgenuis-token')
          if (config.enabled) await switchRole('customer')
        }
      } else if (config.enabled) {
        await switchRole('customer')
      } else {
        setLoading(false)
      }
    }
    init()
  }, [])

  async function reloadCases() {
    try { setCases(await call('/cases')); setLoadError('') }
    catch (error) { setLoadError(error.message) }
  }

  async function createCase(body) {
    setCreating(true); setCreateError('')
    try {
      const item = await call('/cases', { method: 'POST', body })
      setCreate(false)
      open(item.id)
      await reloadCases()
    } catch (error) { setCreateError(error.message) }
    finally { setCreating(false) }
  }

  const navigate = page => { setView({ page }); reloadCases() }
  const open = (id, tab = 'documents') => setView({ page: 'case', id, tab })
  const showCreate = () => { setCreateError(''); setCreate(true) }
  const signOut = () => {
    sessionStorage.removeItem('bidgenuis-token')
    location.assign('/auth')
  }

  if (loading) return <div className="loading" role="status"><Brand /><p>Opening workspace…</p></div>
  if (!user) return <Login onLogin={value => authenticate(() => value)} onRole={switchRole} demo={demo} error={loginError} busy={loading} />

  return <Shell user={user} demo={demo} page={view.page} navigate={navigate} onRole={switchRole} onSignOut={signOut}>
    {(loadError || loginError) && <p className="notice error" role="alert">{loadError || loginError}</p>}
    {view.page === 'overview' && <Overview user={user} cases={cases} open={open} navigate={navigate} create={showCreate} />}
    {['tenders', 'reports'].includes(view.page) && <Tenders key={view.page} user={user} cases={cases} open={open} create={showCreate} reports={view.page === 'reports'} />}
    {view.page === 'case' && <CaseDetail key={view.id} id={view.id} initialTab={view.tab} user={user} call={call} back={() => navigate('tenders')} refresh={reloadCases} />}
    {view.page === 'profile' && <CompanyProfile call={call} />}
    {create && <CreateCase close={() => setCreate(false)} save={createCase} busy={creating} error={createError} />}
  </Shell>
}

createRoot(document.getElementById('root')).render(location.pathname === '/' ? <Home /> : <App />)
