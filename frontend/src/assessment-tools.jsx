import React, { useState } from 'react'
import { titleCase } from './api'

export const decisions = { bid: 'Bid', dont_bid: "Don't bid", check_first: 'Check this first' }

export const awaitingCustomer = 'The customer must respond to the information request and resubmit the tender.'

export function canSaveAssessment(state, assisted, needsRevision) {
  return ['analysing', 'first_review', 'returned_for_correction'].includes(state)
    || (assisted && ['submitted', 'analysis_failed'].includes(state))
    || (needsRevision && ['second_review', 'approved'].includes(state))
}

export function canRevise(assessment) {
  return Boolean(assessment && (assessment.profile_outdated || assessment.analysis_outdated || !assessment.conclusion?.confirmed))
}

export function CriteriaOverview({ criteria }) {
  if (!criteria.length) return null
  return <section className="detail-stack"><h3>Tender evaluation criteria</h3>
    <table className="criteria-table"><thead><tr><th scope="col">Criterion</th><th scope="col">Weight</th></tr></thead>
      <tbody>{criteria.map((item, index) => <tr key={index}><td>{item.statement}</td>
        <td>{item.evaluation_weight == null ? 'Not stated' : item.evaluation_weight + '%'}</td></tr>)}</tbody></table>
  </section>
}

export function ReviewTimer({ base, call, role }) {
  const activities = role === 'approver' ? ['independent_review'] : [
    'triage', 'evidence_verification', 'finding_review', 'gap_investigation', 'assessment_preparation', 'rework',
  ]
  const [activity, setActivity] = useState(activities[0])
  const [start, setStart] = useState(null)
  const [message, setMessage] = useState('')
  const [saving, setSaving] = useState(false)
  const [totals, setTotals] = useState(null)

  async function stop() {
    setSaving(true)
    const seconds = Math.max(1, Math.round((performance.now() - start) / 1000))
    try {
      if (seconds > 14400) throw new Error('This session exceeded four hours. Discard it and start a new timer.')
      await call(base + '/review-time', { method: 'POST', body: { activity, seconds } })
      setStart(null)
      setMessage('Review effort recorded.')
      setTotals(null)
    } catch (error) { setMessage(error.message) }
    finally { setSaving(false) }
  }

  return <details className="panel form-panel"><summary>Review effort</summary>
    <p>Start when you begin work. Stop before taking a break or waiting for another person. Switching cases discards an unsaved timer.</p>
    <div className="button-row left">
      <label>Activity<select value={activity} disabled={start !== null} onChange={event => setActivity(event.target.value)}>
        {activities.map(item => <option key={item} value={item}>{titleCase(item)}</option>)}
      </select></label>
      {start === null
        ? <button className="button secondary" onClick={() => { setMessage('Timer running'); setStart(performance.now()) }}>Start timer</button>
        : <><button className="button secondary" disabled={saving} onClick={stop}>Stop and record</button>
          <button className="text-button" disabled={saving} onClick={() => { setStart(null); setMessage('Timer discarded') }}>Discard timer</button></>}
      <button className="text-button" onClick={async () => {
        try { setTotals(await call(base + '/review-time')) }
        catch (error) { setMessage(error.message) }
      }}>View recorded effort</button>
    </div>
    {message && <p role="status">{message}</p>}
    {totals && <ul>{totals.map(item => <li key={item.actor + item.activity}>
      {item.actor} · {titleCase(item.activity)} · {(item.seconds / 60).toFixed(1)} min</li>)}
      {!totals.length && <li>No effort recorded.</li>}</ul>}
  </details>
}
