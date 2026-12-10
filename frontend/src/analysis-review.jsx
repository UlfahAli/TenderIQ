import React, { useState } from 'react'
import { titleCase } from './api'
import { EvidenceFields, blankCitation } from './review-evidence'

const kindMap = {
  mandatory_requirement: 'requirement', desirable_requirement: 'requirement', compliance_requirement: 'requirement',
  submission_deadline: 'deadline', key_date: 'deadline', evaluation_criterion: 'evaluation',
  clarification_question: 'clarification',
}

export function FindingReview({ item, submit, documents, sources, evidence }) {
  const previous = item.review?.finding
  const [action, setAction] = useState('accept')
  const [kind, setKind] = useState(previous?.kind || kindMap[item.finding.kind] || 'risk')
  const [classification, setClassification] = useState(previous?.classification ||
    (item.finding.certainty === 'stated' && item.finding.kind !== 'conflict' ? 'fact' : 'interpretation'))
  const [statement, setStatement] = useState(previous?.statement || item.finding.statement)
  const [weight, setWeight] = useState(previous?.evaluation_weight ?? item.finding.weight_percent ?? '')
  const [explanation, setExplanation] = useState(previous?.explanation || '')
  const [mandatory, setMandatory] = useState(previous?.mandatory ?? (item.finding.kind === 'mandatory_requirement'))
  const [references, setReferences] = useState(previous
    ? [previous.citation, ...previous.supporting_citations]
    : item.evidence_checks.map(check => check.reference))

  function save(event) {
    event.preventDefault()
    const reason = new FormData(event.currentTarget).get('reason')
    const finding = action === 'edit'
      ? { kind, classification, statement, explanation, mandatory: kind === 'requirement' && mandatory,
          evaluation_weight: kind === "evaluation" && weight !== "" ? Number(weight) : null,
          citation: references[0], supporting_citations: references.slice(1) }
      : undefined
    submit({ action, reason, finding })
  }

  return <details className="source-location">
    <summary>Review suggestion</summary>
    <form onSubmit={save}>
      <label>Finding decision<select value={action} onChange={event => setAction(event.target.value)}>
        <option value="accept">Accept</option><option value="edit">Correct</option>
        <option value="reject">Reject</option><option value="investigate">Investigate</option>
      </select></label>
      {action === 'edit' && <>
        <details className="source-location"><summary>Finding metadata</summary><label>Finding category<select value={kind} onChange={event => setKind(event.target.value)}>
          {['requirement', 'deadline', 'evaluation', 'risk', 'clarification', 'overview'].map(value =>
            <option key={value} value={value}>{titleCase(value)}</option>)}
        </select></label>
        <label>Classification<select value={classification} onChange={event => setClassification(event.target.value)}>
          {['fact', 'interpretation', 'assumption', 'missing_evidence'].map(value =>
            <option key={value} value={value}>{titleCase(value)}</option>)}
        </select></label>
        {kind === 'requirement' && <label><input type="checkbox" checked={mandatory}
          onChange={event => setMandatory(event.target.checked)} /> Mandatory requirement</label>}
        </details>
        <label>Corrected finding<textarea required maxLength={4000} value={statement}
          onChange={event => setStatement(event.target.value)} /></label>
        <label>Report explanation<textarea required maxLength={4000} value={explanation}
          onChange={event => setExplanation(event.target.value)} /></label>
        {kind === 'evaluation' && <label>Evaluation weight (%)<input type="number" min="0" max="100" step="any"
          value={weight} onChange={event => setWeight(event.target.value)} /></label>}
        <EvidenceFields {...{ references, documents, sources, evidence }} onChange={setReferences} />
      </>}
      <label>Internal review reason<textarea name="reason" required maxLength={4000} /></label>
      <button className="button secondary" disabled={action === 'accept' && !item.all_excerpts_match}>Save finding decision</button>
    </form>
  </details>
}

export function GapReview({ gap, user, submit, documents, sources, evidence }) {
  const [references, setReferences] = useState(() => gap.proposal
    ? gap.proposal.evidence.map(({ filename, ...reference }) => reference) : [blankCitation()])
  const [action, setAction] = useState('verify')
  if (user.role === 'approver') {
    if (!gap.proposal || gap.verdict) return null
    return <form onSubmit={event => {
      event.preventDefault()
      submit('verdict', { proposal_id: gap.proposal.id, action, reason: new FormData(event.currentTarget).get('reason') })
    }}>
      <label>Independent decision<select value={action} onChange={event => setAction(event.target.value)}>
        <option value="verify">Verify resolution</option><option value="reject">Reject resolution</option>
      </select></label>
      <label>Reviewer reason<textarea name="reason" required maxLength={4000} /></label>
      <button className="button secondary">Save independent decision</button>
    </form>
  }
  return <details className="source-location"><summary>Investigate gap</summary>
    <form onSubmit={event => {
      event.preventDefault()
      const form = Object.fromEntries(new FormData(event.currentTarget))
      submit('proposal', { ...form, evidence: references, report_note: form.report_note || null })
    }}>
      <label>Proposed severity<select name="severity" defaultValue={gap.proposal?.severity || gap.severity}>
        <option value="critical">Critical</option><option value="non_critical">Non-critical</option>
        <option value="unclassified">Unclassified</option>
      </select></label>
      <label>Classification rationale<textarea name="classification_rationale" defaultValue={gap.proposal?.classification_rationale || ""} required maxLength={4000} /></label>
      <label>Investigation<textarea name="investigation" defaultValue={gap.proposal?.investigation || ""} required maxLength={4000} /></label>
      <label>Proposed resolution<textarea name="resolution" defaultValue={gap.proposal?.resolution || ""} required maxLength={4000} /></label>
      <label>Customer-facing uncertainty note (optional)<textarea name="report_note" defaultValue={gap.proposal?.report_note || ""} maxLength={4000} /></label>
      <EvidenceFields {...{ references, documents, sources, evidence }} onChange={setReferences} />
      <button className="button secondary">Propose resolution</button>
    </form>
  </details>
}
