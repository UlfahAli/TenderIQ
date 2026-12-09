import React, { useEffect, useState } from 'react'
import {
  ArrowDownToLine, ArrowLeft, ArrowRight, CalendarDays, ChevronRight, ClipboardCheck,
  FileText, Plus, Send, ShieldCheck, Trash2, UploadCloud,
} from 'lucide-react'
import { downloadBlob, formatDate, readableState, roles, titleCase } from './api'
import { AnalysisRuns } from './analysis'

const profileFields = {
  capabilities: 'Capabilities', experience: 'Relevant experience', certifications: 'Certifications',
  delivery_capacity: 'Delivery capacity', financial_suitability: 'Financial suitability',
  commercial_objectives: 'Commercial objectives',
}
const categories = ['experience', 'delivery_capacity', 'financial_suitability', 'strategic_alignment', 'commercial_attractiveness']
const staffRoles = ['relationship_manager', 'analyst', 'approver']
const isStaffReviewer = role => ['analyst', 'approver'].includes(role)

function ErrorNotice({ message }) {
  return message && <p className="notice error" role="alert">{message}</p>
}

export function CompanyProfile({ call }) {
  const [values, setValues] = useState({})
  const [confirmed, setConfirmed] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(true)
  useEffect(() => {
    call('/profile').then(data => { setValues(data.profile); setConfirmed(data.confirmed_at) })
      .catch(error => { if (error.status !== 404) setError(error.message) }).finally(() => setBusy(false))
  }, [])
  async function save(event) {
    event.preventDefault()
    setBusy(true); setError('')
    try {
      const data = await call('/profile', { method: 'PUT', body: values })
      setConfirmed(data.confirmed_at)
    } catch (error) { setError(error.message) }
    finally { setBusy(false) }
  }
  return <>
    <div className="page-heading"><div><h1>Company profile</h1><p>Confirm the information used for Business assessments.</p></div></div>
    <section className="panel form-panel">
      {confirmed && <p className="notice success"><ShieldCheck size={18} /> Confirmed {formatDate(confirmed)}</p>}
      <form onSubmit={save}>
        <div className="form-grid">{Object.entries(profileFields).map(([key, label]) =>
          <label key={key}>{label}<textarea rows={3} required maxLength={4000} value={values[key] || ''} onChange={event => setValues({ ...values, [key]: event.target.value })} /></label>)}</div>
        <ErrorNotice message={error} /><button className="button primary" disabled={busy}><ShieldCheck size={18} /> Confirm profile</button>
      </form>
    </section>
  </>
}

function Documents({ documents, caseItem, user, busy, run, base, source, setSource, call }) {
  const [files, setFiles] = useState([])
  const [fileKey, setFileKey] = useState(0)
  const canUpload = user.role === 'customer' && ['draft', 'awaiting_information'].includes(caseItem.state)
  const canInspect = isStaffReviewer(user.role)
  const canDispose = user.role === 'analyst' && ['analysing', 'first_review', 'returned_for_correction'].includes(caseItem.state)
  function upload(event) {
    event.preventDefault()
    run(async () => {
      for (const file of files) {
        const form = new FormData()
        form.set('file', file)
        await call(base + '/documents', { method: 'POST', body: form })
        setFiles(items => items.filter(item => item !== file))
      }
      setFileKey(key => key + 1)
    }, 'Documents uploaded')
  }
  return <div className="detail-stack">
    <section className="panel form-panel">
      <h2>Tender documents</h2>
      <p className="muted">PDF, DOCX and XLSX files for this case.</p>
      {documents.length ? <ul className="document-list">{documents.map(document =>
        <li key={document.id}><span className="file-icon"><FileText size={18} /></span><div><strong>{document.filename}</strong>
          <small>Version {document.version}{document.issue ? ' · Manual review required' : ''}</small></div>
          {canInspect && <button className="button secondary compact" disabled={busy} onClick={() => run(async () =>
            setSource(await call(base + '/documents/' + document.id)))}>View source <ChevronRight size={16} /></button>}</li>)}</ul> :
        <p className="inline-empty">No documents uploaded yet.</p>}
      {canUpload && <form className="upload-form" onSubmit={upload}>
        <label className="upload-box"><UploadCloud size={24} /><strong>Select tender files</strong><small>Up to 10 MiB per file</small>
          <input key={fileKey} aria-label="Tender files" type="file" multiple accept=".pdf,.docx,.xlsx" onChange={event => setFiles([...event.target.files])} /></label>
        <button className="button secondary" disabled={busy || !files.length}><UploadCloud size={17} /> Upload {files.length || ''}{files.length === 1 ? ' file' : ' files'}</button>
      </form>}
    </section>
    {source && <section className="panel form-panel">
      <div className="section-heading"><h2>{source.filename}</h2><button className="text-button" onClick={() => setSource(null)}>Close source</button></div>
      {source.issue && <p className="notice">{source.issue}</p>}
      {source.disposition && <p className="notice success">{source.disposition}</p>}
      {source.issue && canDispose && <form onSubmit={event => {
        event.preventDefault()
        const reason = new FormData(event.currentTarget).get('reason')
        run(async () => {
          await call(base + '/documents/' + source.id + '/disposition', { method: 'PUT', body: { reason } })
          setSource(await call(base + '/documents/' + source.id))
        }, 'Document handling recorded')
      }}>
        <label>Manual handling<textarea required maxLength={4000} name="reason" defaultValue={source.disposition || ''} /></label>
        <button className="button secondary" disabled={busy}>Save handling</button>
      </form>}
      {Object.entries(source.locations).map(([location, text]) => <details className="source-location" key={location}><summary>{location}</summary><pre>{text}</pre></details>)}
    </section>}
  </div>
}

const blankFinding = () => ({
  kind: 'overview', classification: 'fact', statement: '', explanation: '', citation: null,
  mandatory: false, critical: false, resolution: '', eligibility: 'unknown', eligibility_rationale: '',
})

function FindingEditor({ finding, index, update, remove, documents, sources, business }) {
  const citation = finding.citation || {}
  const locations = Object.keys(sources[citation.document_id]?.locations || {})
  return <fieldset className="finding">
    <legend>Finding {index + 1}</legend>
    <div className="section-heading"><strong>Finding details</strong><button type="button" className="icon-button" disabled={!remove} aria-label={`Remove finding ${index + 1}`} onClick={remove}><Trash2 size={17} /></button></div>
    <div className="form-grid">
      <label>Type<select value={finding.kind} onChange={event => update({ kind: event.target.value, mandatory: false, eligibility: 'unknown' })}>
        {['overview', 'deadline', 'requirement', 'evaluation', 'risk', 'clarification'].map(value => <option key={value} value={value}>{titleCase(value)}</option>)}</select></label>
      <label>Classification<select value={finding.classification} onChange={event => update({ classification: event.target.value })}>
        {['fact', 'interpretation', 'assumption', 'missing_evidence'].map(value => <option key={value} value={value}>{titleCase(value)}</option>)}</select></label>
    </div>
    <label>Statement<textarea required maxLength={4000} value={finding.statement} onChange={event => update({ statement: event.target.value })} /></label>
    <label>Explanation<textarea required maxLength={4000} value={finding.explanation} onChange={event => update({ explanation: event.target.value })} /></label>
    <div className="form-grid">
      <label>Source document<select required={finding.classification === 'fact'} value={citation.document_id || ''} onChange={event => update({
        citation: event.target.value ? { document_id: event.target.value, location: '', excerpt: '' } : null,
      })}><option value="">Select a document</option>
        {documents.map(document => <option key={document.id} value={document.id}>{document.filename} · v{document.version}</option>)}</select></label>
      {citation.document_id && <label>Source location<select required value={citation.location} onChange={event => update({ citation: { ...citation, location: event.target.value, excerpt: '' } })}>
        <option value="">Select a location</option>{locations.map(location => <option key={location}>{location}</option>)}</select></label>}
    </div>
    {citation.location && <div className="excerpt-box"><pre>{sources[citation.document_id]?.locations[citation.location]}</pre>
      <button type="button" className="text-button" disabled={(sources[citation.document_id]?.locations[citation.location]?.length || 0) > 4000}
        onClick={() => update({ citation: { ...citation, excerpt: sources[citation.document_id].locations[citation.location] } })}>Use source text</button></div>}
    {citation.document_id && <label>Supporting excerpt<textarea required maxLength={4000} value={citation.excerpt} onChange={event => update({ citation: { ...citation, excerpt: event.target.value } })} /></label>}
    <div className="check-row">
      {finding.kind === 'requirement' && <label><input type="checkbox" checked={finding.mandatory} onChange={event => update({ mandatory: event.target.checked, eligibility: 'unknown' })} /> Mandatory requirement</label>}
      <label><input type="checkbox" checked={finding.critical} onChange={event => update({ critical: event.target.checked })} /> Critical finding</label>
    </div>
    {finding.critical && <label>Resolution or disclosure<textarea required maxLength={4000} value={finding.resolution} onChange={event => update({ resolution: event.target.value })} /></label>}
    {business && finding.mandatory && <>
      <label>Eligibility status<select value={finding.eligibility} onChange={event => update({ eligibility: event.target.value })}>
        {['unknown', 'verified_met', 'verified_failed', 'clarification'].map(value => <option key={value} value={value}>{titleCase(value)}</option>)}</select></label>
      {finding.eligibility !== 'unknown' && <label>Eligibility rationale<textarea required maxLength={4000} value={finding.eligibility_rationale} onChange={event => update({ eligibility_rationale: event.target.value })} /></label>}
    </>}
  </fieldset>
}

function ScoreEditor({ scores, setScores, findings }) {
  const update = (index, patch) => setScores(scores.map((score, at) => at === index ? { ...score, ...patch } : score))
  return <div className="detail-stack">
    <label className="check"><input type="checkbox" checked={Boolean(scores.length)} onChange={event => setScores(event.target.checked ?
      categories.map(category => ({ category, weight: '', score: '', rationale: '', finding_indices: [] })) : [])} /> Include strategic scoring</label>
    {scores.length > 0 && <p className="muted">Enter weights totalling 100%. Leave scores blank where evidence is incomplete.</p>}
    {scores.map((score, index) => <fieldset className="finding" key={score.category}>
      <legend>{titleCase(score.category)}</legend>
      <div className="form-grid">
        <label>Weight (%)<input type="number" min="0" max="100" required value={score.weight} onChange={event => update(index, { weight: event.target.value })} /></label>
        <label>Score (0–100)<input type="number" min="0" max="100" value={score.score} onChange={event => update(index, { score: event.target.value })} /></label>
      </div>
      <label>Rationale<textarea required maxLength={4000} value={score.rationale} onChange={event => update(index, { rationale: event.target.value })} /></label>
      <div className="check-row">{findings.map((finding, at) => finding.citation && !finding.mandatory &&
        <label key={at}><input type="checkbox" checked={score.finding_indices.includes(at)} onChange={event => update(index, {
          finding_indices: event.target.checked ? [...score.finding_indices, at] : score.finding_indices.filter(value => value !== at),
        })} /> Finding {at + 1}</label>)}</div>
    </fieldset>)}
  </div>
}

function AssessmentEditor({ existing, caseItem, documents, call, base, run, busy, close }) {
  const [summary, setSummary] = useState(existing?.summary || '')
  const [findings, setFindings] = useState(existing?.findings.map(item => ({
    ...blankFinding(),
    ...Object.fromEntries(Object.keys(blankFinding()).map(key => [key, item[key] ?? blankFinding()[key]])),
    citation: item.citation && { document_id: item.citation.document_id, location: item.citation.location, excerpt: item.citation.excerpt },
    ...(existing.profile_outdated ? { eligibility: 'unknown', eligibility_rationale: '' } : {}),
  })) || [blankFinding()])
  const [scores, setScores] = useState(existing?.scores.map(item => ({
    category: item.category, weight: item.weight,
    score: existing.profile_outdated ? '' : (item.score ?? ''),
    rationale: existing.profile_outdated ? '' : item.rationale,
    finding_indices: item.finding_ids.map(id => existing.findings.findIndex(finding => finding.id === id)).filter(index => index >= 0),
  })) || [])
  const [sources, setSources] = useState({})
  const [profile, setProfile] = useState(undefined)
  const isBusiness = caseItem.tier === 'business'
  const [error, setError] = useState('')
  useEffect(() => {
    Promise.all(documents.map(async document => [document.id, await call(base + '/documents/' + document.id)]))
      .then(pairs => setSources(Object.fromEntries(pairs))).catch(error => setError(error.message))
    if (isBusiness) call(base + '/confirmed-profile').then(setProfile).catch(error => {
      if (error.status === 404) setProfile(null)
      else setError(error.message)
    })
  }, [])
  function removeFinding(index) {
    setFindings(findings.filter((_, at) => at !== index))
    setScores(scores.map(score => ({ ...score, finding_indices: score.finding_indices.filter(at => at !== index)
      .map(at => at > index ? at - 1 : at) })))
  }
  function save(event) {
    event.preventDefault()
    run(async () => {
      await call(base + '/assessments', { method: 'POST', body: {
        summary,
        ...(isBusiness ? { profile_version: profile?.profile_version ?? null } : {}),
        findings: findings.map(item => ({
          ...item, resolution: item.critical ? item.resolution || null : null,
          eligibility_rationale: item.eligibility === 'unknown' ? null : item.eligibility_rationale || null,
        })),
        scores: scores.map(item => ({ ...item, weight: Number(item.weight), score: item.score === '' ? null : Number(item.score) })),
      } })
      close()
    }, 'Assessment version saved')
  }
  return <section className="panel form-panel"><div className="section-heading"><h2>{existing ? 'Edit assessment' : 'New assessment'}</h2>
    <button className="text-button" onClick={close}>Cancel edit</button></div>
    <ErrorNotice message={error} />
    {caseItem.tier === 'business' && (profile ? <details className="source-location"><summary>Confirmed company profile · {formatDate(profile.confirmed_at)}</summary>
      <dl className="facts">{Object.entries(profile.profile).map(([key, value]) => <div key={key}><dt>{profileFields[key]}</dt><dd>{value}</dd></div>)}</dl>
    </details> : <p className="notice">Eligibility conclusions and strategic scores require a confirmed company profile.</p>)}
    <form onSubmit={save}>
      <label>Executive summary<textarea rows={4} maxLength={4000} required value={summary} onChange={event => setSummary(event.target.value)} /></label>
      {findings.map((finding, index) => <FindingEditor key={index} finding={finding} index={index} documents={documents} sources={sources}
        business={caseItem.tier === 'business'} remove={findings.length > 1 ? () => removeFinding(index) : undefined}
        update={patch => setFindings(findings.map((item, at) => at === index ? { ...item, ...patch } : item))} />)}
      <button type="button" className="button secondary" disabled={findings.length >= 150} onClick={() => setFindings([...findings, blankFinding()])}><Plus size={17} /> Add finding</button>
      {caseItem.tier === 'business' && <ScoreEditor scores={scores} setScores={setScores} findings={findings} />}
      <button className="button primary" disabled={busy || (isBusiness && profile === undefined)}>Save assessment <ArrowRight size={16} /></button>
    </form>
  </section>
}

function Review({ assessment, caseItem, user, documents, call, base, run, busy }) {
  const [editing, setEditing] = useState(false)
  const [returning, setReturning] = useState(false)
  const canEdit = user.role === 'analyst' && (
    ['analysing', 'first_review', 'returned_for_correction'].includes(caseItem.state)
    || (assessment?.profile_outdated && ['second_review', 'approved'].includes(caseItem.state))
  )
  const canFirst = user.role === 'analyst' && caseItem.state === 'first_review'
  const canSecond = user.role === 'approver' && caseItem.state === 'second_review'
  const route = base + '/assessments/' + caseItem.version
  if (editing) return <AssessmentEditor existing={assessment} caseItem={caseItem} documents={documents} call={call} base={base} run={run} busy={busy} close={() => setEditing(false)} />
  return <section className="panel form-panel">
    <div className="section-heading"><div><h2>Assessment {assessment && <span className="tag">Version {assessment.version}</span>}</h2></div>
      {canEdit && <button className="button secondary" onClick={() => setEditing(true)}>{assessment ? 'Edit assessment' : 'Create assessment'}</button>}</div>
    {!assessment ? <p className="inline-empty">An assessment will appear here when the analyst saves it.</p> : <>
      {assessment.profile_outdated && <p className="notice">Review the current company profile and save a new assessment before approval or release.</p>}
      {assessment.return_reason && <p className="notice">Returned for correction · {assessment.return_reason}</p>}
      <p className="assessment-summary">{assessment.summary}</p>
      {caseItem.tier === 'business' && <dl className="facts"><div><dt>Eligibility</dt><dd>{titleCase(assessment.eligibility)}</dd></div>
        <div><dt>Strategic suitability</dt><dd>{assessment.strategic_score === null ? 'Incomplete' : assessment.strategic_score + '/100'}</dd></div></dl>}
      <ul className="findings-list">{assessment.findings.map(finding => <li key={finding.id}>
        <div className="tag-row"><span className="tag">{titleCase(finding.kind)}</span><span className="tag">{titleCase(finding.classification)}</span>
          {finding.mandatory && <span className="tag">Mandatory</span>}{finding.critical && <span className="tag">Critical</span>}</div>
        <strong>{finding.statement}</strong><p>{finding.explanation}</p>
        {finding.citation && <blockquote>{finding.citation.excerpt}<cite>{finding.citation.filename} · v{finding.citation.document_version} · {finding.citation.location}</cite></blockquote>}
        {finding.resolution && <p><strong>Resolution</strong> {finding.resolution}</p>}
        {finding.mandatory && caseItem.tier === 'business' && <p><strong>Eligibility</strong> {titleCase(finding.eligibility)} {finding.eligibility_rationale}</p>}
      </li>)}</ul>
      {assessment.scores.length > 0 && <div className="findings-list"><h3>Scoring rationale</h3>{assessment.scores.map(score =>
        <div key={score.category}><strong>{titleCase(score.category)} · {score.weight}% weight · {score.score ?? 'Incomplete'}</strong><p>{score.rationale}</p></div>)}</div>}
      {assessment.document_dispositions.length > 0 && <div className="findings-list"><h3>Document handling</h3>{assessment.document_dispositions.map(item =>
        <div key={item.filename + item.version}><strong>{item.filename} · v{item.version}</strong><p>{item.issue}. {item.disposition || 'Handling required.'}</p></div>)}</div>}
      <div className="button-row left">
        {canFirst && <button className="button primary" disabled={busy} onClick={() => run(() => call(route + '/first-approval', { method: 'POST' }), 'Sent for independent review')}><ClipboardCheck size={17} /> Approve first review</button>}
        {canSecond && <><button className="button secondary" disabled={busy} onClick={() => setReturning(!returning)}>Return for correction</button>
          <button className="button primary" disabled={busy} onClick={() => run(() => call(route + '/second-approval', { method: 'POST' }), 'Independent approval recorded')}><ShieldCheck size={17} /> Approve assessment</button></>}
      </div>
      {canSecond && returning && <form onSubmit={event => {
        event.preventDefault()
        const reason = new FormData(event.currentTarget).get('reason')
        run(() => call(route + '/return', { method: 'POST', body: { reason } }), 'Assessment returned')
      }}>
        <label>Reason for return<textarea name="reason" required maxLength={4000} /></label>
        <button className="button secondary" disabled={busy}>Send back to analyst</button>
      </form>}
    </>}
  </section>
}

function Operations({ user, caseItem, base, call, run, busy, audit }) {
  const [staff, setStaff] = useState([])
  const [error, setError] = useState('')
  useEffect(() => {
    if (user.role === 'administrator') call('/staff').then(setStaff).catch(error => setError(error.message))
  }, [])
  const canAssign = ['draft', 'submitted', 'awaiting_information', 'analysis_failed', 'analysing', 'returned_for_correction'].includes(caseItem.state)
  return <div className="detail-stack">
    {user.role === 'administrator' && <section className="panel form-panel"><h2>Case assignment</h2><ErrorNotice message={error} />
      <form key={staff.length + ':' + staffRoles.map(role => caseItem[role]).join(':')} onSubmit={event => {
        event.preventDefault()
        const data = Object.fromEntries(new FormData(event.currentTarget))
        run(() => call(base + '/assignment', { method: 'PUT', body: { ...data, due_date: data.due_date || null } }), 'Assignment saved')
      }}>
        <div className="form-grid">{staffRoles.map(role => <label key={role}>{roles[role]}<select name={role} defaultValue={caseItem[role] || ''} required disabled={!canAssign}>
          <option value="">Choose staff member</option>{staff.filter(member => member.role === role).map(member =>
            <option key={member.id} value={member.id}>{member.name}</option>)}</select></label>)}
          <label>Expected delivery<input type="date" name="due_date" defaultValue={caseItem.due_date || ''} disabled={!canAssign} /></label></div>
        {canAssign && <button className="button primary" disabled={busy || !staff.length}>Save assignment</button>}
      </form></section>}
    {user.role === 'administrator' && <section className="panel form-panel"><h2>Audit timeline</h2>
      {audit.length ? <ul className="timeline">{audit.map((event, index) => <li key={index}><strong>{titleCase(event.event)}</strong><span>{event.actor} · {formatDate(event.created_at)}{event.version ? ` · v${event.version}` : ''}</span></li>)}</ul> : <p className="muted">No audit events yet.</p>}</section>}
  </div>
}

export function CaseDetail({ id, initialTab, user, call, back, refresh }) {
  const base = '/cases/' + id
  const [tab, setTab] = useState(initialTab)
  const [data, setData] = useState(null)
  const [source, setSource] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [message, setMessage] = useState('')
  const canMessage = ['customer', 'relationship_manager'].includes(user.role)
  const canReview = isStaffReviewer(user.role)

  async function load() {
    const [caseItem, documents, reports] = await Promise.all([
      call(base), call(base + '/documents'), call(base + '/reports'),
    ])
    const [messages, assessment, audit] = await Promise.all([
      canMessage ? call(base + '/messages') : [],
      canReview && caseItem.version ? call(base + '/assessments/' + caseItem.version) : null,
      user.role === 'administrator' ? call(base + '/audit') : [],
    ])
    setData({ caseItem, documents, reports, messages, assessment, audit })
  }

  useEffect(() => { load().catch(error => setError(error.message)) }, [id])
  async function run(work, success) {
    setBusy(true); setError(''); setNotice('')
    try {
      await work()
      if (success) setNotice(success)
    } catch (error) { setError(error.message) }
    try { await load(); await refresh() }
    catch (error) { setError(previous => previous || error.message) }
    finally { setBusy(false) }
  }

  if (!data) return <><button className="text-button back" onClick={back}><ArrowLeft size={17} /> Tender cases</button>
    {error ? <ErrorNotice message={error} /> : <p role="status">Loading tender…</p>}</>
  const { caseItem, documents, reports, messages, assessment, audit } = data
  const actions = []
  const action = (name, label, success) => [label, () => run(() => call(base + '/actions/' + name, { method: 'POST' }), success)]
  if (user.role === 'customer' && documents.length && ['draft', 'awaiting_information'].includes(caseItem.state)) actions.push(action('submit', 'Submit tender', 'Tender submitted'))
  if (user.role === 'analyst' && ['submitted', 'analysis_failed'].includes(caseItem.state)) actions.push(action('start-analysis', caseItem.state === 'analysis_failed' ? 'Retry analysis' : 'Start analysis', 'Analysis started'))
  if (user.role === 'analyst' && caseItem.state === 'analysing') actions.push(action('fail-analysis', 'Mark analysis failed', 'Analysis marked failed'))
  if (user.role === 'relationship_manager' && ['submitted', 'returned_for_correction'].includes(caseItem.state)) actions.push(action('request-information', 'Request information', 'Case is awaiting information. Send your request in Messages.'))
  if (user.role === 'relationship_manager' && caseItem.state === 'approved') actions.push(['Release report', () => run(() =>
    call(base + '/assessments/' + caseItem.version + '/release', { method: 'POST' }), 'Report released')])
  if (user.role === 'administrator' && caseItem.state === 'released') actions.push(action('archive', 'Archive case', 'Case archived'))
  const tabs = [['documents', 'Documents'], ...(canReview ? [['assessment', 'Assessment'], ['draft-analysis', 'Analysis runs']] : []),
    ...(canMessage ? [['messages', 'Messages']] : []), ['reports', 'Reports'],
    ...(user.role === 'administrator' ? [['operations', 'Assignment & audit']] : [])]
  return <>
    <button className="text-button back" onClick={back}><ArrowLeft size={17} /> Tender cases</button>
    <div className="page-heading detail-heading"><div><h1>{caseItem.title}</h1><div className="case-meta"><span className="tag">{titleCase(caseItem.tier)}</span>
      <span className="tag state-tag">{readableState(caseItem.state)}</span><span><CalendarDays size={16} /> {formatDate(caseItem.due_date)}</span></div></div>
      <div className="button-row">{actions.map(([label, perform]) => <button key={label} className={`button ${label === 'Mark analysis failed' ? 'secondary' : 'primary'}`} onClick={perform} disabled={busy}>{label}</button>)}</div></div>
    <div className="tabs" aria-label="Tender sections">{tabs.map(([key, label]) => <button key={key} className={key === tab ? 'active' : ''} aria-pressed={key === tab} onClick={() => { setTab(key); setNotice('') }}>{label}</button>)}</div>
    <ErrorNotice message={error} />{notice && <p className="notice success" role="status">{notice}</p>}
    {tab === 'documents' && <Documents {...{ documents, caseItem, user, busy, run, base, source, setSource, call }} />}
    {tab === 'assessment' && canReview && <Review {...{ assessment, caseItem, user, documents, call, base, run, busy }} />}
    {tab === 'draft-analysis' && canReview && <AnalysisRuns {...{ base, call, caseItem, documents, user }} />}
    {tab === 'reports' && <section className="panel form-panel"><h2>Released reports</h2>
      {reports.length ? <ul className="document-list">{reports.map(report => <li key={report.version}><span className="file-icon"><FileText size={19} /></span><div><strong>Assessment report · v{report.version}</strong><small>Released {formatDate(report.released_at)}</small></div>
        <button className="button secondary" disabled={busy} onClick={() => run(async () => {
          const blob = await call(base + '/reports/' + report.version + '/pdf', { download: true })
          downloadBlob(blob, `bidgenuis-${id}-v${report.version}.pdf`)
        })}><ArrowDownToLine size={17} /> Download PDF</button></li>)}</ul> : <p className="inline-empty">A report will appear once it has been approved and released.</p>}</section>}
    {tab === 'messages' && canMessage && <section className="panel form-panel"><h2>Messages</h2>
      {messages.length ? <div className="thread">{messages.map(item => <article key={item.id} className={item.author_role === user.role ? 'mine' : ''}>
        <div><strong>{item.author_name}</strong><small>{formatDate(item.created_at)}</small></div><p>{item.body}</p></article>)}</div> : <p className="inline-empty">No messages yet.</p>}
      {caseItem.state !== 'archived' && <form onSubmit={event => { event.preventDefault(); run(async () => {
        await call(base + '/messages', { method: 'POST', body: { body: message } }); setMessage('')
      }, 'Message sent') }}>
        <label>Write a message<textarea required maxLength={4000} value={message} onChange={event => setMessage(event.target.value)} /></label>
        <button className="button primary" disabled={busy}><Send size={16} /> Send message</button></form>}
    </section>}
    {tab === 'operations' && user.role === 'administrator' && <Operations {...{ user, caseItem, base, call, run, busy, audit }} />}
  </>
}
