import React, { useEffect, useState } from 'react'
import { titleCase } from './api'
import { CriteriaOverview } from './assessment-tools'
import { FindingReview, GapReview } from './analysis-review'

const requestStates = ['submitted', 'analysing', 'analysis_failed', 'returned_for_correction', 'first_review']

function active(run) {
  return run.status === 'queued' || run.status === 'running'
}

const categories = {
  requirements: ['mandatory_requirement', 'desirable_requirement', 'compliance_requirement', 'disqualification_condition'],
  deadlines: ['submission_deadline', 'key_date', 'conflict'],
  evaluation: ['evaluation_criterion'],
  risks: ['risk', 'ambiguity', 'missing_referenced_document', 'conflict', 'disqualification_condition'],
  clarifications: ['clarification_question'],
}
const priorityKinds = new Set(['conflict', 'missing_referenced_document', 'disqualification_condition', 'risk'])
const accepted = item => ['accept', 'edit'].includes(item.review?.action)

function gapSource(gap, documents) {
  const filename = gap.filename || documents.find(doc => doc.document_id === gap.document_id)?.filename
  if (!filename) return gap.source_location
  return [filename, `v${gap.document_version}`, gap.source_location].filter(Boolean).join(' · ')
}

function gapTitle(gap, findings) {
  const finding = findings[gap.finding_index]?.finding
  if (finding?.kind === 'missing_referenced_document') return 'Find ' + (finding.referenced_document || 'the missing document')
  if (finding?.kind === 'conflict') return 'Confirm which conflicting statement governs'
  if (finding) return 'Verify the source quotation'
  return ({
    extraction_issue: 'Check the extraction warning',
    no_readable_text: 'Obtain readable source text',
    location_too_large: 'Review the oversized source section',
    source_budget: 'Review material outside the source limit',
  })[gap.reason] || titleCase(gap.reason)
}

function DraftResult({ run, user, documents, sources, mutate, onImport, editable, canImport, importBlocked }) {
  const [category, setCategory] = useState('all')
  const [selection, setSelection] = useState([])
  const result = run.result
  const canReview = editable && !run.outdated && ['completed', 'partial'].includes(run.status)
  const analyst = user.role === 'analyst'
  const importable = result?.findings.filter(item => accepted(item) && selection.includes(item.candidate_id)) || []
  const evidence = (result?.findings || []).flatMap(item => accepted(item)
    ? [item.review.finding.citation, ...item.review.finding.supporting_citations]
    : item.evidence_checks.filter(check => check.status === 'excerpt_matched').map(check => check.reference))
    .filter(Boolean)
  const criteria = (result?.findings || []).filter(item => item.finding.kind === 'evaluation_criterion' && item.review?.action !== 'reject')
    .map(item => item.review?.finding || { statement: item.finding.statement, evaluation_weight: item.finding.weight_percent })
  const notes = (result?.gaps || []).filter(gap => gap.verdict?.action === 'verify')
    .map(gap => gap.proposal.report_note).filter(Boolean)
  const priority = result?.findings.filter(item => priorityKinds.has(item.finding.kind)) || []
  const visible = result?.findings.map((item, index) => ({ item, index }))
    .filter(({ item }) => category === 'all' || categories[category].includes(item.finding.kind))
    .sort((a, b) => Number(priorityKinds.has(b.item.finding.kind)) - Number(priorityKinds.has(a.item.finding.kind))) || []
  return <section aria-label="Analysis run details" className="detail-stack">
    <h3>Run details</h3>
    <p role="status">{titleCase(run.status)} · Attempt {run.attempts} of {run.max_attempts}</p>
    {run.outdated && <p className="notice error">Outdated document versions. Inspect this historical result or request a fresh analysis.</p>}
    {run.error && <p className="notice error" role="alert">{run.error}</p>}
    <ul className="document-list">{run.documents.map(doc => <li key={doc.document_id}>{doc.filename} · v{doc.version}</li>)}</ul>
    {result && <>
      <dl className="facts">
        <div><dt>Findings</dt><dd>{result.findings.length} total · {result.findings.filter(accepted).length} accepted or corrected</dd></div>
        <div><dt>Coverage gaps</dt><dd>{result.gaps.length} total · {result.gaps.filter(gap =>
          (gap.severity !== 'non_critical' || (gap.proposal && gap.proposal.severity !== 'non_critical'))
          && gap.verdict?.action !== 'verify').length} critical or unclassified awaiting verification</dd></div>
        <div><dt>Review progress</dt><dd>{result.findings.filter(item => item.review).length} findings with an analyst decision</dd></div>
      </dl>
      {priority.length > 0 && <p className="notice">{priority.length} priority findings include risks, conflicts, missing documents or disqualification conditions.</p>}
      <h3>Document coverage</h3>
      <p>{result.gaps.length ? 'Gaps or uncertainties need review.' : 'No source preparation gaps were recorded.'}</p>
      <ul className="document-list">{result.manifest.map(doc => <li key={doc.document_id}>
        {doc.filename} · {doc.prepared_locations} of {doc.extracted_locations} extracted locations prepared
      </li>)}</ul>
      {result.gaps.length > 0 && <>
        <h3>Coverage gaps and questions for review</h3>
        <ul className="findings-list">{result.gaps.map((gap, index) => <li key={index}>
          <strong>{titleCase(gap.verdict?.action === 'verify' ? gap.proposal.severity : gap.severity)} · {gapTitle(gap, result.findings)}</strong>
          {result.findings[gap.finding_index] && <p>{result.findings[gap.finding_index].finding.statement}</p>}
          <p><strong>{gap.filename || (gap.document_id ? gapSource(gap, run.documents) : 'Tender pack')}</strong> · {gap.detail}{gap.omitted_locations > 0 ? ` (${gap.omitted_locations} omitted)` : ''}</p>
          <small>{gapSource(gap, run.documents)}</small>
          <p>{gap.verdict?.action === 'verify' ? 'Independent check complete.'
            : gap.proposal && !gap.verdict ? 'Independent approver · Verify the proposed resolution.'
            : 'Analyst · Check what this gap could change about eligibility, timing, pricing or the bid decision.'}</p>
          <p>{gap.verdict ? titleCase(gap.verdict.action === 'verify' ? 'independently verified' : 'rejected')
            : gap.proposal ? 'Awaiting independent verification' : 'Unresolved'}</p>
          {gap.proposal && <details className="source-location" open={user.role === 'approver' && !gap.verdict}>
            <summary>Investigation and proposed resolution</summary>
            <p>Proposed severity: {titleCase(gap.proposal.severity)}</p>
            <p>{gap.proposal.classification_rationale}</p><p>{gap.proposal.investigation}</p><p>{gap.proposal.resolution}</p>
            {gap.proposal.report_note && <p>Customer-facing note: {gap.proposal.report_note}</p>}
            {gap.proposal.evidence.map((ref, at) => <blockquote key={at}>{ref.excerpt}
              <cite>{ref.filename} · v{ref.document_version} · {ref.location}</cite></blockquote>)}
            {gap.verdict && <p>{gap.verdict.actor} · {gap.verdict.reason}</p>}
          </details>}
          {canReview && <GapReview {...{ gap, user, documents, sources, evidence }}
            submit={(step, body) => mutate(`gaps/${index}/${step}`, body)} />}
        </li>)}</ul>
      </>}
      <CriteriaOverview criteria={criteria} />
      <h3>Findings and analyst decisions</h3>
      {!canImport && analyst && <p className="notice">{importBlocked}</p>}
      <div className="button-row left">
        <label>Filter findings<select value={category} onChange={event => setCategory(event.target.value)}>
          <option value="all">All findings</option>
          {Object.keys(categories).map(value => <option key={value} value={value}>{titleCase(value)}</option>)}
        </select></label>
        {canReview && analyst && <button className="button primary" disabled={!canImport || !importable.length}
          onClick={() => onImport({ runId: run.id, items: importable, notes })}>Use reviewed findings in assessment</button>}
      </div>
      {!visible.length && <p>No draft findings match this view.</p>}
      <ul className="findings-list">{visible.map(({ item: draft, index }) => <li key={draft.candidate_id}><details open={draft.review?.action !== "reject"}><summary>
        {draft.review?.action === "reject" ? "Rejected finding" : "Finding details"}</summary>
        <strong>{titleCase(draft.finding.kind)} · {titleCase(draft.finding.certainty)}</strong>
        <p><strong>Original simulated suggestion:</strong> {draft.finding.statement}</p>
        {draft.finding.tender_date && <p>Date wording: {draft.finding.tender_date.original}</p>}
        {draft.finding.weight_percent != null && <p>Weight: {draft.finding.weight_percent}%</p>}
        {draft.finding.referenced_document && <p>Referenced document: {draft.finding.referenced_document}</p>}
        <p>{draft.all_excerpts_match ? 'Source quotations matched. This check does not verify the interpretation.' : 'One or more citations could not be supported.'}</p>
        <details className="source-location"><summary>Supporting citations · {draft.evidence_checks.length}</summary>
          {draft.evidence_checks.map(({ reference, status }, at) => {
            const file = run.documents.find(doc => doc.document_id === reference.document_id &&
              doc.version === reference.document_version)
            return <blockquote key={at}>
              {reference.excerpt}
              <cite>{file?.filename || 'Unrecognised source'} · v{reference.document_version} · {reference.location} · {titleCase(status)}</cite>
            </blockquote>
          })}
        </details>
        {draft.review && <p>Analyst decision: {titleCase(draft.review.action)} · {draft.review.reason}</p>}
        {draft.review?.action === 'edit' && <p><strong>Corrected finding:</strong> {draft.review.finding.statement}</p>}
        {canReview && analyst && <>
          {accepted(draft) && <label><input type="checkbox" checked={selection.includes(draft.candidate_id)}
            onChange={event => setSelection(event.target.checked ? [...selection, draft.candidate_id]
              : selection.filter(id => id !== draft.candidate_id))} /> Include in assessment</label>}
          <FindingReview key={draft.review?.id || 'new'} item={draft} {...{ documents, sources, evidence }}
            submit={body => mutate(`findings/${index}/review`, body)} />
        </>}
      </details></li>)}</ul>
    </>}
  </section>
}

export function AnalysisRuns({ base, call, caseItem, documents, user, onImport, canImport, importBlocked }) {
  const [sources, setSources] = useState({})
  const [selected, setSelected] = useState([])
  const [runs, setRuns] = useState([])
  const [runId, setRunId] = useState(null)
  const [detail, setDetail] = useState(null)
  const [refresh, setRefresh] = useState(0)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const [loadError, setLoadError] = useState('')
  const path = base + '/analysis-runs'
  const editable = !['released', 'archived'].includes(caseItem.state)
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

  useEffect(() => {
    if (user.role !== 'analyst' || !editable) return
    let mounted = true
    Promise.all(latest.map(async doc => [doc.id, await call(base + '/documents/' + doc.id)]))
      .then(pairs => { if (mounted) setSources(Object.fromEntries(pairs)) })
      .catch(failure => { if (mounted) setError(failure.message) })
    return () => { mounted = false }
  }, [base, documents, user.role, editable])

  async function mutate(suffix, body) {
    setError('')
    try {
      await call(path + '/' + detail.id + '/' + suffix, { method: 'POST', body })
      setRefresh(value => value + 1)
    } catch (failure) {
      setError(failure.message)
    }
  }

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
    {detail && <DraftResult key={detail.id} run={detail}
      {...{ user, documents, sources, mutate, onImport, editable, canImport, importBlocked }} />}
  </section>
}
