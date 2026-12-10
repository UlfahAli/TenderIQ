import React, { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Compass, ArrowRight } from 'lucide-react'
import './style.css'
import './self-service.css'

const base = '/api/self-service'
const credentialNames = { cyber_essentials_plus: 'Cyber Essentials Plus', waste_carrier_licence: 'Waste carrier licence' }
const statuses = {
  unknown: 'Company compliance not established',
  company_reported_current: 'Current in your records · verify the evidence',
  company_reported_failure: 'Your records indicate this requirement is unmet',
  potentially_remediable: 'May be resolved before the buyer’s required stage',
}
const complianceReasons = {
  expired: 'The recorded credential has expired.',
  renewal_pending: 'Renewal is pending. Validity has not been confirmed.',
  expires_before_required_date: 'The recorded credential expires before the required date.',
  required_date_unknown: 'The date by which the credential must be valid is unconfirmed.',
}
const decisions = { bid: 'Bid', dont_bid: 'Don’t bid', check_first: 'Check this first' }
const coverage = { preliminary: 'Preliminary notice match', partial: 'Partial document assessment',
  document_assessment: 'Document assessment' }
const storedToken = () => sessionStorage.getItem('tenderiq-self-service') || ''
const format = value => value ? new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/London',
}).format(new Date(value)) + ' UK time' : 'Unconfirmed'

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
  return response.json()
}

function Company({ value, onSave }) {
  const [keywords, setKeywords] = useState(value.keywords.join(', '))
  const [credentials, setCredentials] = useState(value.credentials)
  return <details className="panel form-panel" id="company">
    <summary><strong>Company</strong> · edit matching preferences or evidence</summary>
    <form onSubmit={event => {
      event.preventDefault()
      onSave({ keywords: keywords.split(/[\s,]+/).filter(Boolean), credentials })
    }}>
      <label>What do you supply? <input value={keywords} onChange={event => setKeywords(event.target.value)} /></label>
      <small>Use up to 12 keywords, such as cloud, hosting or software.</small>
      {Object.entries(credentialNames).map(([key, name]) => <div className="form-grid" key={key}>
        <label>{name}<select value={credentials[key]?.status || ''} onChange={event => {
          const next = { ...credentials }
          if (event.target.value) next[key] = { status: event.target.value, expires_on: null }
          else delete next[key]
          setCredentials(next)
        }}>
          <option value="">No evidence recorded</option><option value="held">Held</option><option value="not_held">Not held</option><option value="renewal_pending">Renewal pending</option>
        </select></label>
        {credentials[key]?.status === 'held' && <label>{name} expiry
          <input type="date" required value={credentials[key].expires_on || ''} onChange={event => setCredentials({
            ...credentials, [key]: { status: 'held', expires_on: event.target.value },
          })} /></label>}
      </div>)}
      <button className="button primary">Save company details</button>
    </form>
  </details>
}

function PackInput({ label, onFiles }) {
  return <label className="pack-input">{label}<input type="file" multiple accept=".pdf,.docx,.xlsx"
    onChange={event => {
      const files = [...event.currentTarget.files]
      event.currentTarget.value = ''
      if (files.length) onFiles(files)
    }} /></label>
}

function Assessment({ opportunity, goToCompany, upload, retry }) {
  const result = opportunity.assessment
  const risks = result.findings.filter(item => ['risk', 'ambiguity', 'conflict'].includes(item.kind))
  return <section className="panel form-panel" aria-label="Assessment">
    <div className="case-meta"><span className="tag">{coverage[result.coverage]}</span>
      {opportunity.synthetic && <span className="tag">Synthetic example</span>}</div>
    <h2 className="decision-heading">{decisions[result.decision]}</h2>
    <p>{result.reason}</p>
    {opportunity.matched.length > 0 && <p>Matched your company keywords · {opportunity.matched.join(', ')}</p>}
    {opportunity.scope && <details><summary>Contract scope</summary><p>{opportunity.scope}</p></details>}
    {opportunity.value?.currency && opportunity.value?.amount != null &&
      <p>Published value · {opportunity.value.currency} {Number(opportunity.value.amount).toLocaleString('en-GB')}</p>}
    {opportunity.published_requirements?.length > 0 && <details><summary>Requirements stated in the notice</summary>
      <ul>{opportunity.published_requirements.map((text, index) => <li key={index}>{text}</li>)}</ul>
    </details>}
    <PackInput label="Add tender pack" onFiles={files => upload(opportunity.id, files)} />
    {opportunity.pack && <details open={opportunity.pack.status !== 'completed'}>
      <summary>Pack v{opportunity.pack.version} · {opportunity.pack.status}</summary>
      {opportunity.pack.error && <p className="notice">{opportunity.pack.error}</p>}
      {['failed', 'disabled'].includes(opportunity.pack.status) && <button className="text-button"
        onClick={() => retry(opportunity.id)}>Retry analysis</button>}
      <ul>{opportunity.pack.documents.map(item => <li key={item.filename}>
        {item.filename} · v{item.version}{item.extraction_issue && ' · ' + item.extraction_issue}</li>)}</ul>
    </details>}
    <dl className="facts">
      <div><dt>Submission deadline</dt><dd>{format(result.deadline)}</dd></div>
      <div><dt>Next action</dt><dd>{result.next_action}</dd></div>
    </dl>
    {result.deadline_source === 'buyer_addendum' && <p>Deadline comes from an explicit buyer addendum. Check the cited wording.</p>}
    {result.deadline_options.length > 1 && !result.deadline && <p>Conflicting dates · {result.deadline_options.map(format).join(' or ')}</p>}
    {result.mandatory.length > 0 && <>
      <h3>Mandatory checks</h3>
      <ul className="findings-list">{result.mandatory.map((item, index) => <li key={index}>
        <strong>{item.statement}</strong><p>{statuses[item.company_status]}</p>
        {complianceReasons[item.compliance_reason] && <p>{complianceReasons[item.compliance_reason]}</p>}
        {item.guidance?.map(link => <a key={link.url} className="text-button" href={link.url} target="_blank" rel="noreferrer">
          Official guidance · {link.label} ↗</a>)}
      </li>)}</ul>
      {result.unknown_count > 0 && <button className="text-button" onClick={goToCompany}>Update company evidence</button>}
    </>}
    {result.limitations.length > 0 && <><h3>Missing information and limits</h3>
      <ul>{result.limitations.map(item => <li key={item}>{item}</li>)}</ul></>}
    {risks.length > 0 && <details><summary>Risks and uncertainties</summary>
      <ul>{risks.map((item, index) => <li key={index}>{item.statement}</li>)}</ul></details>}
    {opportunity.portal_url && <a className="text-button" href={opportunity.portal_url} target="_blank" rel="noreferrer">Open buyer portal ↗</a>}
    {opportunity.source_url && <a className="text-button" href={opportunity.source_url} target="_blank" rel="noreferrer">Open official notice ↗</a>}
    {result.findings.length > 0 && <details><summary>Source evidence</summary>
      <ul className="findings-list">{result.findings.map((item, index) => <li key={index}>
        <strong>{item.statement}</strong>
        {item.citations.map((citation, at) => <blockquote key={at}>{citation.excerpt}
          <cite>{citation.filename} · v{citation.document_version} · {citation.location}</cite>
        </blockquote>)}
      </li>)}</ul></details>}
    <small>{result.interpretation}</small>
  </section>
}

function App() {
  const [token, setToken] = useState(storedToken)
  const [demo, setDemo] = useState(false)
  const [demoResources, setDemoResources] = useState(null)
  const [workspace, setWorkspace] = useState(null)
  const [selected, setSelected] = useState(null)
  const [detail, setDetail] = useState(null)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')

  function setSession(value) {
    if (value) sessionStorage.setItem('tenderiq-self-service', value)
    else sessionStorage.removeItem('tenderiq-self-service')
    setToken(value)
    setWorkspace(null)
    setSelected(null)
    setDetail(null)
  }

  function handle(error) {
    setError(error.message)
    if (error.status === 401) setSession('')
  }

  async function refresh() {
    const data = await call('/workspace', token)
    setWorkspace(data)
    return data
  }

  useEffect(() => { call('/demo').then(data => {
    setDemo(data.enabled)
    setDemoResources(data)
  }).catch(handle) }, [])
  useEffect(() => {
    if (!token) return
    let cancelled = false
    async function poll() {
      try {
        const data = await call('/workspace', token)
        if (!cancelled) setWorkspace(data)
      } catch (error) { if (!cancelled) handle(error) }
    }
    poll()
    const timer = setInterval(poll, 5_000)
    return () => { cancelled = true; clearInterval(timer) }
  }, [token])
  useEffect(() => {
    if (!token || !selected || !workspace) return
    let cancelled = false
    call('/opportunities/' + encodeURIComponent(selected), token)
      .then(data => { if (!cancelled) setDetail(data) })
      .catch(error => { if (!cancelled) handle(error) })
    return () => { cancelled = true }
  }, [selected, workspace, token])

  function open(id) {
    if (selected !== id) setDetail(null)
    setSelected(id)
    setError('')
  }

  async function update(task, message) {
    setError('')
    try { await task(); setStatus(message) }
    catch (error) { handle(error) }
  }

  async function upload(key, files) {
    setError('')
    setStatus('Uploading tender pack…')
    try {
      const body = new FormData()
      files.forEach(file => body.append('files', file))
      const path = key ? '/opportunities/' + encodeURIComponent(key) + '/pack' : '/tender-packs'
      const uploaded = await call(path, token, { method: 'POST', body })
      open(uploaded.id)
      await refresh()
      setStatus(uploaded.duplicates.length ? 'Duplicate files skipped: ' + uploaded.duplicates.join(', ')
        : 'Tender pack saved. Analysis queued.')
    } catch (error) { setStatus(''); handle(error) }
  }

  return <main className="self-service">
    <header className="section-heading"><div className="brand"><span className="brand-icon"><Compass size={20} /></span>Tender<span>IQ</span></div>
      {token && <button className="text-button" onClick={() => setSession('')}>Sign out</button>}</header>
    <h1>Bid assistant</h1>
    {error && <p className="notice error" role="alert">{error}</p>}
    {status && <p className="notice" role="status">{status}</p>}
    {demoResources?.packs?.length > 0 && <details className="panel form-panel">
      <summary><strong>Synthetic test packs</strong></summary>
      <p>Download a pack, unzip it and select its PDF files together. Use the answer key to check the results.</p>
      <ul>{demoResources.packs.map(({ filename, label }) => <li key={filename}>
        <a className="text-button" href={base + '/demo/downloads/' + filename}>{label} · ZIP</a>
      </li>)}</ul>
      {demoResources.answer_key && <a className="text-button" href={base + '/demo/downloads/expected-answers.md'}>
        Download expected answers
      </a>}
    </details>}
    {!token && <section className="panel form-panel">
      {demo && <button className="button primary" onClick={() => update(async () =>
        setSession((await call('/demo-session', '', { method: 'POST' })).token), '')}>Open synthetic demo</button>}
      {!demo && <form onSubmit={event => {
        event.preventDefault()
        setSession(new FormData(event.currentTarget).get('token'))
      }}><label>Access token<input name="token" type="password" required /></label>
        <button className="button primary">Sign in</button></form>}
    </section>}
    {token && workspace && <>
      <section className="panel form-panel" aria-labelledby="assistant">
        <h2 id="assistant">Assistant</h2>
        {workspace.notifications.length === 0 && <p>No material changes to your matched opportunities.</p>}
        <ul className="findings-list">{workspace.notifications.map(item => <li key={item.opportunity + item.release_id}>
          <strong>{item.message}</strong>
          <p>{item.next_action}</p>
          <button className="text-button" onClick={() => update(async () => {
            open(item.opportunity)
            await call('/notifications/' + encodeURIComponent(item.opportunity) + '/' +
              encodeURIComponent(item.release_id) + '/read', token, { method: 'POST' })
            await refresh()
          }, '')}>Open update <ArrowRight size={16} /></button>
        </li>)}</ul>
      </section>
      <div className="tender-split">
        <section className="panel form-panel" aria-labelledby="discover">
          <h2 id="discover">Discover</h2>
          <PackInput label="Upload a tender you found elsewhere" onFiles={files => upload(null, files)} />
          {!workspace.discover.length && <p>No current notices match your company keywords.</p>}
          <ul className="findings-list">{workspace.discover.map(notice => <li key={notice.id}>
            <button className="text-button" aria-pressed={selected === notice.id} onClick={() => open(notice.id)}>
              {notice.title}
            </button>
            <p>Matched {notice.matched.join(', ')}</p>
            <small>{notice.synthetic ? 'Synthetic tender pack' : 'Find a Tender · published notice'}</small>
          </li>)}</ul>
        </section>
        {detail && <Assessment opportunity={detail} upload={upload} retry={key => update(async () => {
          await call('/opportunities/' + encodeURIComponent(key) + '/pack/retry', token, { method: 'POST' })
          await refresh()
        }, 'Analysis queued again.')} goToCompany={() => {
          const company = document.getElementById('company')
          company.open = true
          company.querySelector('input').focus()
        }} />}
      </div>
      <Company key={workspace.company.version} value={workspace.company} onSave={data => update(async () => {
        await call('/company', token, { method: 'PUT', body: data })
        await refresh()
      }, 'Company details saved. Your matches have been updated.')} />
      {demo && <button className="button secondary" onClick={() => update(async () => {
        await call('/demo-amendment', token, { method: 'POST' })
        await refresh()
      }, 'Synthetic buyer amendment imported. Check Assistant.')}>Simulate buyer amendment</button>}
    </>}
  </main>
}

createRoot(document.getElementById('root')).render(<App />)
