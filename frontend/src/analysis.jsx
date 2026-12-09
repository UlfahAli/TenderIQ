import React, { useEffect, useState } from 'react'
import { titleCase } from './api'

const requestStates = ['submitted', 'analysing', 'analysis_failed', 'returned_for_correction', 'first_review']

function active(run) {
  return run.status === 'queued' || run.status === 'running'
}

function DraftResult({ run }) {
  const result = run.result
  return <section aria-label="Analysis run details" className="detail-stack">
    <h3>Run details</h3>
    <p role="status">{titleCase(run.status)} · Attempt {run.attempts} of {run.max_attempts}</p>
    {run.outdated && <p className="notice error">Outdated document versions. Inspect this historical result or request a fresh analysis.</p>}
    {run.error && <p className="notice error" role="alert">{run.error}</p>}
    <ul className="document-list">{run.documents.map(doc => <li key={doc.document_id}>{doc.filename} · v{doc.version}</li>)}</ul>
    {result && <>
      <h3>Document coverage</h3>
      <p>{result.gaps.length ? 'Gaps or uncertainties need review.' : 'No source preparation gaps were recorded.'}</p>
      <ul className="document-list">{result.manifest.map(doc => <li key={doc.document_id}>
        {doc.filename} · {doc.prepared_locations} of {doc.extracted_locations} extracted locations prepared
      </li>)}</ul>
      {result.gaps.length > 0 && <>
        <h3>Coverage gaps and questions for review</h3>
        <ul className="findings-list">{result.gaps.map((gap, index) => <li key={index}>
          <strong>{titleCase(gap.severity)} · {titleCase(gap.reason)}</strong>
          <p>{gap.detail}{gap.omitted_locations > 0 ? ` (${gap.omitted_locations} omitted)` : ''}</p>
          {gap.filename && <small>{gap.filename} · v{gap.document_version}{gap.source_location ? ` · ${gap.source_location}` : ''}</small>}
        </li>)}</ul>
      </>}
      <h3>Unreviewed draft findings</h3>
      {!result.findings.length && <p>No draft findings are available for this run.</p>}
      <ul className="findings-list">{result.findings.map((draft, index) => <li key={index}>
        <strong>{titleCase(draft.finding.kind)} · {titleCase(draft.finding.certainty)}</strong>
        <p>{draft.finding.statement}</p>
        {draft.finding.tender_date && <p>Date wording: {draft.finding.tender_date.original}</p>}
        {draft.finding.weight_percent != null && <p>Weight: {draft.finding.weight_percent}%</p>}
        {draft.finding.referenced_document && <p>Referenced document: {draft.finding.referenced_document}</p>}
        <p>{draft.all_excerpts_match ? 'Excerpts matched. Interpretation unreviewed.' : 'One or more citations could not be supported.'}</p>
        {draft.evidence_checks.map(({ reference, status }, at) => {
          const file = run.documents.find(doc => doc.document_id === reference.document_id &&
            doc.version === reference.document_version)
          return <blockquote key={at}>
            {reference.excerpt}
            <cite>{file?.filename || 'Unrecognised source'} · v{reference.document_version} · {reference.location} · {titleCase(status)}</cite>
          </blockquote>
        })}
      </li>)}</ul>
    </>}
  </section>
}

export function AnalysisRuns({ base, call, caseItem, documents, user }) {
  const [selected, setSelected] = useState([])
  const [runs, setRuns] = useState([])
  const [runId, setRunId] = useState(null)
  const [detail, setDetail] = useState(null)
  const [refresh, setRefresh] = useState(0)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const [loadError, setLoadError] = useState('')
  const path = base + '/analysis-runs'
  const canRequest = user.role === 'analyst' && requestStates.includes(caseItem.state)
  const latest = documents.filter(doc => !documents.some(other => other.filename === doc.filename && other.version > doc.version))
  const selectedIds = latest.filter(doc => selected.includes(doc.id)).map(doc => doc.id)

  useEffect(() => {
    let mounted = true
    let timer
    async function poll() {
      let shouldPoll = false
      try {
        const list = await call(path)
        if (!mounted) return
        setRuns(list)
        shouldPoll = list.some(active)
        const id = runId || list[0]?.id
        if (id) {
          const current = await call(path + '/' + id)
          if (!mounted) return
          setDetail(current)
          shouldPoll ||= active(current)
        } else setDetail(null)
        setLoadError('')
      } catch (failure) {
        if (mounted) setLoadError(failure.message)
      } finally {
        if (mounted && shouldPoll) timer = setTimeout(poll, 1000)
      }
    }
    poll()
    return () => { mounted = false; clearTimeout(timer) }
  }, [path, runId, refresh])

  async function request(event) {
    event.preventDefault()
    setWorking(true)
    setError('')
    try {
      const run = await call(path, { method: 'POST', body: { document_ids: selectedIds } })
      setDetail(run)
      setRunId(run.id)
      setRefresh(value => value + 1)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setWorking(false)
    }
  }

  return <section className="panel form-panel">
    <h2>Tender analysis</h2>
    <p>Simulated provider. All findings are unreviewed drafts for staff use.</p>
    {canRequest && <form onSubmit={request}>
      <fieldset className="finding"><legend>Select current tender documents</legend>
        {latest.length === 0 && <p>No documents are available to analyse.</p>}
        <div className="check-row">{latest.map(doc => <label key={doc.id}>
          <input type="checkbox" checked={selectedIds.includes(doc.id)}
            onChange={event => setSelected(event.target.checked ? [...selected, doc.id] : selected.filter(id => id !== doc.id))} />
          {doc.filename} · v{doc.version}{doc.issue ? ' · Extraction warning' : ''}
        </label>)}</div>
      </fieldset>
      <button className="button primary" disabled={working || !selectedIds.length}>Request analysis</button>
    </form>}
    {(error || loadError) && <p className="notice error" role="alert">{error || loadError}</p>}
    <div className="button-row left">
      <button className="button secondary" onClick={() => setRefresh(value => value + 1)}>Refresh runs</button>
    </div>
    {runs.length > 0 && <label>Analysis history<select value={runId || detail?.id || runs[0].id}
      onChange={event => { setDetail(null); setRunId(event.target.value) }}>
      {runs.map(run => <option key={run.id} value={run.id}>
        {new Date(run.created_at).toLocaleString()} · {titleCase(run.status)}{run.outdated ? ' · Outdated' : ''}
      </option>)}
    </select></label>}
    {detail && <DraftResult run={detail} />}
  </section>
}
