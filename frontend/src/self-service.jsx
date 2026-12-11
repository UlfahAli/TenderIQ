import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Bell, Building2, Compass, FlaskConical, FolderOpen, LogOut } from 'lucide-react'
import { Assessment, Assistant, Company, Demo, Discover, SavedTenders, Welcome, tenderLink } from './self-service-views'
import './style.css'
import './self-service.css'

const base = '/api/self-service'
const sessionKey = 'tenderiq-self-service'
const navigation = [
  ['discover', 'Discover', Compass], ['tenders', 'My Tenders', FolderOpen],
  ['assistant', 'Assistant', Bell], ['company', 'Company', Building2],
]

function pageRoute() {
  const [path, query] = window.location.hash.replace(/^#\/?/, '').split('?')
  const [page, encoded] = path.split('/')
  const params = new URLSearchParams(query)
  const back = params.get('from')
  if (page === 'tender' && encoded) {
    try { return { page, id: decodeURIComponent(encoded), section: params.get('section') } } catch {}
  }
  return { page: navigation.some(([key]) => key === page) || page === 'demo' ? page : 'discover', back }
}

async function call(path, token, options = {}) {
  const headers = { ...(token ? { Authorization: 'Bearer ' + token } : {}),
    ...(options.body && !(options.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}) }
  const response = await fetch(base + path, { ...options, headers,
    body: options.body instanceof FormData ? options.body : JSON.stringify(options.body) })
  if (!response.ok) {
    const result = await response.json().catch(() => ({}))
    throw Object.assign(new Error(Array.isArray(result.detail)
      ? result.detail.map(item => item.msg).join('. ') : result.detail || 'Unable to complete the request.'), { status: response.status })
  }
  return options.download ? response.blob() : response.json()
}

function App() {
  const [route, setRoute] = useState(pageRoute)
  const [token, setToken] = useState(() => sessionStorage.getItem(sessionKey) || '')
  const [resources, setResources] = useState(null)
  const [workspace, setWorkspace] = useState(null)
  const [detail, setDetail] = useState(null)
  const [savedDetails, setSavedDetails] = useState({})
  const [detailsState, setDetailsState] = useState('loading')
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')
  const [uploading, setUploading] = useState(false)
  const main = useRef(null)

  function setSession(value) {
    if (value) sessionStorage.setItem(sessionKey, value)
    else sessionStorage.removeItem(sessionKey)
    setToken(value)
    setWorkspace(null)
    setDetail(null)
    setSavedDetails({})
    setError('')
    setStatus('')
    if (!value) window.location.hash = '#/discover'
  }

  function handle(failure) {
    if (failure.status === 401) setSession('')
    setError(failure.status === 401 ? 'Your session ended. Open the workspace again to continue.' : failure.message)
  }

  async function refresh() {
    const data = await call('/workspace', token)
    setWorkspace(data)
  }

  useEffect(() => {
    function navigate() {
      setRoute(pageRoute())
      setError('')
      setStatus('')
    }
    window.addEventListener('hashchange', navigate)
    return () => window.removeEventListener('hashchange', navigate)
  }, [])
  useEffect(() => {
    window.scrollTo(0, 0)
    main.current?.focus({ preventScroll: true })
  }, [route.page, route.id])
  useEffect(() => {
    if (route.section && detail?.id === route.id) {
      const target = document.getElementById(route.section)
      target?.focus({ preventScroll: true })
      target?.scrollIntoView()
    }
  }, [route.id, route.section, detail?.id])
  useEffect(() => { call('/demo').then(setResources).catch(handle) }, [])
  useEffect(() => {
    if (!token) return
    let cancelled = false
    async function poll() {
      try {
        const data = await call('/workspace', token)
        if (!cancelled) setWorkspace(data)
      } catch (failure) { if (!cancelled) handle(failure) }
    }
    poll()
    const timer = setInterval(poll, 5000)
    return () => { cancelled = true; clearInterval(timer) }
  }, [token])
  useEffect(() => {
    if (!token || !route.id || !workspace) return
    let cancelled = false
    call('/opportunities/' + encodeURIComponent(route.id), token)
      .then(data => { if (!cancelled) setDetail(data) })
      .catch(failure => { if (!cancelled) handle(failure) })
    return () => { cancelled = true }
  }, [token, route.id, workspace])

  const tenderIds = (workspace?.tenders || []).filter(item => !item.synthetic)
    .map(item => [item.id, item.pack_status, item.pack_version, item.notice_release])
  const tenderSignature = JSON.stringify(tenderIds)
  const profileVersion = workspace?.company.version
  useEffect(() => {
    if (!token || !['tenders', 'assistant'].includes(route.page)) return
    let cancelled = false
    setDetailsState('loading')
    const ids = JSON.parse(tenderSignature).map(([id]) => id)
    async function load() {
      const received = {}
      for (let index = 0; index < ids.length && !cancelled; index += 5) {
        await Promise.all(ids.slice(index, index + 5).map(async id => {
          try { received[id] = await call('/opportunities/' + encodeURIComponent(id), token) } catch {}
        }))
        if (!cancelled) setSavedDetails({ ...received })
      }
      if (!cancelled) {
        setSavedDetails(received)
        setDetailsState(Object.keys(received).length === ids.length ? 'ready' : 'incomplete')
      }
    }
    load()
    return () => { cancelled = true }
  }, [token, route.page, tenderSignature, profileVersion])

  async function update(task, message) {
    setError('')
    try { await task(); setStatus(message) }
    catch (failure) { handle(failure) }
  }

  async function upload(key, files) {
    setError('')
    setStatus('Uploading tender pack…')
    setUploading(true)
    try {
      const body = new FormData()
      files.forEach(file => body.append('files', file))
      const path = key ? '/opportunities/' + encodeURIComponent(key) + '/pack' : '/tender-packs'
      const uploaded = await call(path, token, { method: 'POST', body })
      window.location.hash = tenderLink(uploaded.id)
      await refresh()
      setStatus(uploaded.duplicates.length ? 'Duplicate files skipped: ' + uploaded.duplicates.join(', ')
        : 'Tender pack saved. Assessment will start automatically.')
    } catch (failure) { setStatus(''); handle(failure) }
    finally { setUploading(false) }
  }

  const errorNotice = error && <p className="ss-feedback ss-feedback-error" role="alert">{error}</p>
  if (!token) return <>{errorNotice}
    <Welcome demo={resources?.enabled} start={() => update(async () =>
      setSession((await call('/demo-session', '', { method: 'POST' })).token), '')} signIn={setSession} /></>

  const activePage = route.page === 'tender'
    ? (detail?.id === route.id && detail.synthetic ? 'demo' : detail?.id === route.id && detail.pack ? 'tenders' : 'discover')
    : route.page
  const alerts = workspace?.notifications || []
  const unread = alerts.filter(item => !item.synthetic && !item.read_at).length
  const tenders = workspace?.tenders || []
  let view
  if (!workspace) view = !error && <p role="status" className="ss-muted">Loading your workspace…</p>
  else if (route.page === 'tender') view = detail?.id === route.id
    ? <Assessment opportunity={detail} companyLink={'#/company?from=' + encodeURIComponent(detail.id)}
        upload={upload} busy={uploading} rename={async title => {
          try {
            const result = await call('/opportunities/' + encodeURIComponent(detail.id) + '/title', token, { method: 'PATCH', body: { title } })
            setDetail(current => current?.id === result.id ? { ...current, title: result.title } : current)
            await refresh()
            setStatus('Tender name saved.')
            return true
          } catch (failure) { handle(failure); return false }
        }} confirmIdentity={(key, version) => update(async () => {
          await call('/opportunities/' + encodeURIComponent(key) + '/pack/' + version + '/confirm', token, { method: 'POST' })
          await refresh()
        }, 'Document identity confirmed. Assessment queued.')}
        separatePack={(key, version) => update(async () => {
          const result = await call('/opportunities/' + encodeURIComponent(key) + '/pack/' + version + '/separate', token, { method: 'POST' })
          window.location.hash = tenderLink(result.id)
          await refresh()
        }, 'A separate assessment was created.')}
        retry={key => update(async () => {
          await call('/opportunities/' + encodeURIComponent(key) + '/pack/retry', token, { method: 'POST' })
          await refresh()
        }, 'Assessment queued again.')} />
    : error ? <a className="ss-button ss-secondary" href="#/discover">Back to Discover</a>
      : <p role="status" className="ss-muted">Opening assessment…</p>
  else if (route.page === 'tenders') view = <SavedTenders tenders={tenders} details={savedDetails} upload={upload} busy={uploading} />
  else if (route.page === 'assistant') view = <Assistant detailsState={detailsState} notifications={alerts} tenders={tenders} details={savedDetails}
    markRead={item => call('/notifications/' + encodeURIComponent(item.opportunity) + '/' +
      encodeURIComponent(item.release_id) + '/read', token, { method: 'POST' }).then(refresh).catch(handle)} />
  else if (route.page === 'company') view = <Company key={workspace.company.version} value={workspace.company} returnTo={route.back}
    onSave={data => update(async () => {
      await call('/company', token, { method: 'PUT', body: data })
      await refresh()
    }, 'Company details saved. Your matches have been updated.')} />
  else if (route.page === 'demo' && resources?.enabled) view = <Demo resources={resources} download={filename => update(async () => {
    const blob = await call('/demo/downloads/' + encodeURIComponent(filename), token, { download: true })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }, 'Download started.')} amendment={() => update(async () => {
    await call('/demo-amendment', token, { method: 'POST' })
    await refresh()
  }, 'Synthetic buyer amendment imported. Open Assistant to view the simulated update.')} />
  else view = <Discover notices={workspace.discover} upload={upload} busy={uploading} />

  return <div className="ss-shell">
    <a className="ss-skip" href="#ss-content" onClick={event => { event.preventDefault(); main.current?.focus() }}>Skip to content</a>
    <aside className="ss-sidebar">
      <a href="#/discover" className="ss-brand" aria-label="TenderIQ home"><span className="ss-brand-icon"><Compass size={21} aria-hidden /></span><strong>Tender<span>IQ</span></strong></a>
      <nav aria-label="Workspace" className="ss-nav">
        {navigation.map(([key, label, Icon]) => <a key={key} href={'#/' + key} aria-label={label} aria-current={activePage === key ? 'page' : undefined}>
          <Icon size={19} aria-hidden /><span>{label}</span>
          {key === 'assistant' && unread > 0 && <span className="ss-nav-count" aria-label={`${unread} unread`}>{unread}</span>}
        </a>)}
      </nav>
      <div className="ss-sidebar-footer">
        {resources?.enabled && <a href="#/demo" aria-current={activePage === 'demo' ? 'page' : undefined}><FlaskConical size={18} aria-hidden /> Demo journey</a>}
        <button onClick={() => setSession('')}><LogOut size={18} aria-hidden /> Sign out</button>
      </div>
    </aside>
    <main className="ss-main" id="ss-content" ref={main} tabIndex={-1}>
      {errorNotice}
      {status && <p className="ss-feedback" role="status">{status}</p>}
      {view}
    </main>
  </div>
}

createRoot(document.getElementById('root')).render(<App />)
