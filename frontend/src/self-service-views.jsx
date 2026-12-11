import React, { useState } from 'react'
import { ArrowDownToLine, ArrowLeft, ArrowRight, ArrowUpRight, Bell, Building2, CalendarDays, CheckCircle2,
  ClipboardList, Compass, FileText, FolderOpen, FlaskConical, UploadCloud } from 'lucide-react'

export const exampleTender = 'synthetic-westmere'
export const tenderLink = id => '#/tender/' + encodeURIComponent(id)
const credentials = { cyber_essentials_plus: 'Cyber Essentials Plus', waste_carrier_licence: 'Waste carrier licence' }
const decisions = { bid: 'Bid', dont_bid: 'Don’t bid', check_first: 'Check this first' }
const coverage = { preliminary: 'Preliminary notice match', partial: 'Partial document assessment', document_assessment: 'Document assessment' }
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
const customerChecks = {
  'Find a Tender does not establish whether its notice includes the entire buyer document pack.': 'The published notice may omit some buyer documents.',
  'No readable tender pack is available from the notice.': 'The buyer’s tender pack still needs to be added.',
  'Structured extraction is unavailable for this opportunity.': 'There is no document-backed assessment yet.',
  'No mandatory checks were extracted. Confirm the pack before bidding.': 'Confirm that you have the complete pack before bidding.',
}
const states = { identity_pending: 'Identity confirmation required', identity_mismatch: 'Different opportunity', identity_separated: 'Assessed separately', identity_unverified: 'Documents need verification', queued: 'Queued', running: 'Assessing', completed: 'Assessment available', failed: 'Needs attention', disabled: 'Analysis unavailable' }
const deadline = value => value ? new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/London',
}).format(new Date(value)) + ' UK time' : 'Unconfirmed'
const readableUpdate = message => message.replace(/\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})/g, deadline)
const titleDate = value => value && new Intl.DateTimeFormat('en-GB', {
  day: 'numeric', month: 'short', timeZone: 'Europe/London',
}).format(new Date(value))

function contractValue(value) {
  if (!value?.currency || value.amount == null || !Number.isFinite(Number(value.amount))) return 'Not published'
  try {
    return new Intl.NumberFormat('en-GB', { style: 'currency', currency: value.currency, maximumFractionDigits: 2 }).format(value.amount)
  } catch {
    return 'Not published'
  }
}

export function PageHeading({ title, children, action }) {
  return <header className="ss-page-heading">
    <div><h1>{title}</h1><p>{children}</p></div>{action}
  </header>
}

export function PackInput({ label, onFiles, busy, compact = false }) {
  return <label className={`ss-upload ${compact ? 'ss-upload-compact' : ''} ${busy ? 'ss-upload-disabled' : ''}`}>
    <UploadCloud size={compact ? 17 : 22} aria-hidden />
    <span><strong>{label}</strong>{!compact && <small>PDF, DOCX or XLSX · select up to 8 files together</small>}</span>
    <input type="file" multiple accept=".pdf,.docx,.xlsx" aria-label={label} disabled={busy}
      onChange={event => {
        const files = [...event.currentTarget.files]
        event.currentTarget.value = ''
        if (files.length) onFiles(files)
      }} />
  </label>
}

function Empty({ icon: Icon, title, children, action }) {
  return <div className="ss-empty ss-card"><div className="ss-icon-tile"><Icon size={23} aria-hidden /></div>
    <h2>{title}</h2><p>{children}</p>{action}</div>
}

export function Discover({ notices, upload, busy }) {
  const real = notices.filter(item => item.source_url && !item.synthetic)
  return <>
    <section className="ss-discover-hero">
      <div><h1>Discover opportunities</h1>
        <p>Find public tenders that match what your company does. Open a notice to check the deadline, requirements and what to do next.</p></div>
      <div className="ss-discover-upload"><h2>Already have a tender?</h2>
        <p>Upload the documents to start an assessment.</p>
        <PackInput label="Upload a tender you found elsewhere" onFiles={files => upload(null, files)} busy={busy} />
      </div>
    </section>
    <section aria-labelledby="discover">
      <div className="ss-section-heading"><div><h2 id="discover">Matched public notices</h2>
        <p>Matches use your company keywords. Eligibility is assessed separately.</p></div>
        <span className="ss-count">{real.length} {real.length === 1 ? 'match' : 'matches'}</span></div>
      {real.length === 0 ? <Empty icon={Compass} title="No current keyword matches"
        action={<a className="ss-button ss-secondary" href="#/company">Update company preferences</a>}>
        Add the services your company provides to improve your matches, or upload a tender you already have.
      </Empty> : <ul className="ss-list ss-opportunities">
        {real.map(item => <li key={item.id} className="ss-card ss-opportunity">
          <div className="ss-opportunity-content">
            <p className="ss-buyer"><Building2 size={16} aria-hidden /> Contracting authority: {item.buyer || 'Not published'}</p>
            <h3><a href={tenderLink(item.id)}><span className="ss-eyebrow">Tender title</span><br />{item.title}</a></h3>
            <p className="ss-scope">{item.scope || 'Scope not published in this notice.'}</p>
            <div className="ss-match"><span>Matched on</span> {item.matched.map(word => <span className="ss-chip" key={word}>{word}</span>)}</div>
          </div>
          <div className="ss-opportunity-meta">
            <dl><div><dt>Published deadline</dt><dd><CalendarDays size={15} aria-hidden /> {deadline(item.deadline)}</dd></div>
              <div><dt>Published contract value</dt><dd>{contractValue(item.value)}</dd></div></dl>
            <a className="ss-button ss-secondary" aria-label={`View opportunity: ${item.title}`} href={tenderLink(item.id)}>
              View opportunity <ArrowRight size={16} aria-hidden /></a>
          </div>
        </li>)}
      </ul>}
    </section>
  </>
}

function TenderName({ title, suggestion, rename }) {
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(title)
  const [saving, setSaving] = useState(false)
  if (!editing) return <button className="ss-button ss-secondary" onClick={() => {
    setName(suggestion && title === 'Uploaded tender' ? suggestion : title)
    setEditing(true)
  }}>Rename tender</button>
  return <form className="ss-stack" onSubmit={async event => {
    event.preventDefault()
    setSaving(true)
    if (await rename(name.trim())) setEditing(false)
    setSaving(false)
  }}>
    <label className="ss-field">Tender name<input value={name} onChange={event => setName(event.target.value)} maxLength={160} required /></label>
    {suggestion && suggestion !== name && <button type="button" className="ss-button ss-secondary"
      onClick={() => setName(suggestion)}>Use document title: {suggestion}</button>}
    <div className="ss-actions">
      <button className="ss-button ss-primary" disabled={saving || !name.trim()}>Save name</button>
      <button type="button" className="ss-button ss-secondary" disabled={saving} onClick={() => setEditing(false)}>Cancel</button>
    </div>
  </form>
}

export function Assessment({ opportunity, companyLink, rename, upload, retry, confirmIdentity, separatePack, busy }) {
  const result = opportunity.assessment
  const risks = result.findings.filter(item => ['risk', 'ambiguity', 'conflict', 'missing_referenced_document'].includes(item.kind))
  const back = opportunity.synthetic ? ['#/demo', 'Demo journey'] : opportunity.pack ? ['#/tenders', 'My Tenders'] : ['#/discover', 'Discover']
  const pack = opportunity.pack
  const pending = ['queued', 'running'].includes(pack?.status)
  const needsIdentity = ['identity_pending', 'identity_mismatch', 'identity_unverified'].includes(pack?.status)
  const failed = ['failed', 'disabled'].includes(pack?.status)
  const preliminary = result.coverage === 'preliminary'
  return <section className="ss-assessment" aria-label="Assessment">
    <a href={back[0]} className="ss-breadcrumb"><ArrowLeft size={16} aria-hidden /> {back[1]}</a>
    <header className="ss-page-heading">
      <div><p className="ss-buyer"><Building2 size={16} aria-hidden /> {opportunity.buyer || (opportunity.synthetic ? 'Westmere Council · fictional buyer' : opportunity.source_url ? 'Buyer not published' : 'Uploaded tender')}</p>
        <h1>{opportunity.title}</h1>
        {!opportunity.synthetic && !opportunity.source_url && <TenderName key={opportunity.id}
          title={opportunity.title} suggestion={opportunity.suggested_title} rename={rename} />}</div>
      <span className="ss-chip">{opportunity.synthetic ? 'Synthetic example' : opportunity.source_url ? 'Find a Tender' : 'Uploaded pack'}</span>
    </header>
    {needsIdentity && <section className="ss-card ss-body" aria-label="Document identity" id="document-identity" tabIndex={-1}>
      <h2>{states[pack.status]}</h2>
      <p>{result.reason}</p>
      {pack.identity && <ul className="ss-check-list">{pack.documents.map(doc => {
        const identity = pack.identity.documents[doc.document_id]
        return <li key={doc.document_id}><strong>{doc.filename}</strong> · {identity.outcome}
          {identity.evidence.length > 0 && <p>{identity.evidence.join(' · ')}</p>}
          {identity.conflicts.map(reason => <p key={reason}>{reason}</p>)}
          {!identity.evidence.length && !identity.conflicts.length && <p>No tender identifier found.</p>}
        </li>
      })}</ul>}
      {pack.status === 'identity_pending' && <button className="ss-button ss-secondary" disabled={busy}
        onClick={() => confirmIdentity(opportunity.id, pack.version)}>Confirm these documents belong to this tender</button>}
      {pack.status === 'identity_mismatch' && <button className="ss-button ss-secondary" disabled={busy}
        onClick={() => separatePack(opportunity.id, pack.version)}>Assess documents separately</button>}
    </section>}
    <section className={`ss-card ss-recommendation ss-recommendation-${result.decision}`} aria-labelledby="recommendation" id="assessment-deadline" tabIndex={-1}>
      <div>
        <span className="ss-eyebrow">{pending || failed ? 'Uploaded tender pack' : coverage[result.coverage]}</span>
        <h2 id="recommendation">{pending ? 'Assessment in progress' : failed ? 'Assessment needs attention' : decisions[result.decision]}</h2>
        <p>{pending ? 'Your documents are saved. The assessment will appear here when it’s complete.'
          : failed ? 'Check the document status below for the processing issue.' : result.reason}</p>
        {preliminary && !pending && !failed && <p>Check the buyer’s documents before relying on this preliminary assessment.</p>}
      </div>
      <dl className="ss-recommendation-meta">
        {opportunity.source_url && <div><dt>Published procurement deadline</dt><dd>{deadline(result.published_deadline)}</dd></div>}
        {result.verified_revised_deadline && <div><dt>Verified revised deadline</dt><dd>{deadline(result.verified_revised_deadline)}</dd></div>}
        {(opportunity.source_url || result.deadline_conflict) && result.document_deadlines.length > 0 &&
          <div><dt>Document-stated deadline{result.document_deadlines.length > 1 ? 's' : ''}</dt>
            <dd>{result.document_deadlines.map(deadline).join(' or ')}</dd></div>}
        {!opportunity.source_url && <div><dt>Submission deadline</dt><dd>{deadline(result.deadline)}</dd></div>}
        {result.deadline_source === 'buyer_addendum' && !opportunity.source_url && <p>Deadline comes from an explicit buyer addendum. Check the cited wording.</p>}
        {result.deadline_conflict && <p>Unresolved deadline discrepancy. Confirm with the buyer.</p>}
      </dl>
    </section>
    <div className="ss-assessment-grid">
      <div className="ss-stack">
        <section className="ss-card ss-body" aria-labelledby="mandatory-checks" id="eligibility" tabIndex={-1}>
          <h2 id="mandatory-checks">Mandatory requirements</h2>
          {result.mandatory.length > 0 ? <ul className="ss-list ss-requirements">{result.mandatory.map((item, index) => <li key={index}>
            <h3>{item.statement}</h3>
            <p className={`ss-eligibility ss-eligibility-${item.company_status}`}>{statuses[item.company_status]}</p>
            {(item.required_stage || complianceReasons[item.compliance_reason]) && <p className="ss-muted">
              {item.required_stage && <>Required at {item.required_stage}. </>}{complianceReasons[item.compliance_reason]}</p>}
            {item.guidance?.map(link => <a className="ss-inline-link" key={link.url} href={link.url} target="_blank" rel="noreferrer">
              Official guidance for {link.label} <ArrowUpRight size={14} aria-hidden /></a>)}
          </li>)}</ul> : opportunity.published_requirements?.length > 0
            ? <><p>Requirements published in the notice. Check the full pack for mandatory conditions.</p>
              <ul>{opportunity.published_requirements.map((text, index) => <li key={index}>{text}</li>)}</ul></>
            : <p>{pending ? 'Requirements will appear after your documents have been assessed.' : failed ? 'Review the document issue before relying on eligibility checks.' : preliminary ? 'Add the full tender pack to identify mandatory requirements.' : 'No mandatory requirements were identified in the available documents.'}</p>}
          <a className="ss-inline-link" href={companyLink}>Update company evidence <ArrowRight size={15} aria-hidden /></a>
        </section>
        {!pending && !failed && (result.limitations.length > 0 || risks.length > 0) && <section className="ss-card ss-body" id="assessment-checks" tabIndex={-1}><h2>Outstanding checks</h2>
          <ul className="ss-check-list">{result.limitations.map(item => <li key={item}>{customerChecks[item] || item}</li>)}
            {risks.map((item, index) => <li key={index}>{item.statement}</li>)}</ul>
        </section>}
        {(opportunity.scope || opportunity.source_url || opportunity.portal_url) && <details className="ss-card ss-disclosure">
          <summary>Contract scope and official notice</summary>
          {opportunity.scope && <p>{opportunity.scope}</p>}
          <div className="ss-actions">
            {opportunity.source_url && <a className="ss-inline-link" href={opportunity.source_url} target="_blank" rel="noreferrer">Open official notice <ArrowUpRight size={15} aria-hidden /></a>}
            {opportunity.portal_url && <a className="ss-inline-link" href={opportunity.portal_url} target="_blank" rel="noreferrer">Open buyer portal <ArrowUpRight size={15} aria-hidden /></a>}
          </div>
        </details>}
        {result.findings.length > 0 && <details className="ss-card ss-disclosure"><summary>Source evidence</summary>
          <ul className="ss-list ss-evidence">{result.findings.map((item, index) => <li key={index}>
            <strong>{item.statement}</strong>
            {item.citations.map((citation, at) => <blockquote key={at}>{citation.excerpt}
              <cite>{citation.filename} · v{citation.document_version} · {citation.location}</cite>
            </blockquote>)}
          </li>)}</ul>
        </details>}
      </div>
      <aside className="ss-stack">
        <section className="ss-card ss-body ss-next">
          <div className="ss-icon-tile"><ArrowRight size={21} aria-hidden /></div>
          <h2>Next action</h2><p>{pending ? 'You can keep browsing. Assistant will show an update when the assessment finishes.'
            : failed ? 'Open the pack status and retry analysis or replace unreadable files.' : result.next_action}</p>
          {opportunity.portal_url && <a className="ss-inline-link" href={opportunity.portal_url} target="_blank" rel="noreferrer">Open buyer portal <ArrowUpRight size={15} aria-hidden /></a>}
        </section>
        <section className="ss-card ss-body" id="tender-documents" tabIndex={-1}><h2>Tender documents</h2>
          <p>Add the buyer’s tender pack to assess its requirements. Some buyer portals require supplier registration before you can download the files.</p>
          <PackInput label="Add tender pack" onFiles={files => upload(opportunity.id, files)} busy={busy} />
          {pack && <details className="ss-pack" open={pack.status !== 'completed'}>
            <summary>Pack v{pack.version} · {pack.status}</summary>
            {pack.error && <p role="status">{pack.error}</p>}
            {['failed', 'disabled'].includes(pack.status) && <button className="ss-button ss-secondary" onClick={() => retry(opportunity.id)}>Retry analysis</button>}
            <ul>{pack.documents.map(item => <li key={item.filename}>
              {item.filename} · v{item.version}{item.extraction_issue && ' · ' + item.extraction_issue}</li>)}</ul>
          </details>}
        </section>
        <p className="ss-note">{result.interpretation}</p>
      </aside>
    </div>
  </section>
}

export function SavedTenders({ tenders, details, upload, busy }) {
  const entries = tenders.filter(item => !item.synthetic)
  return <><PageHeading title="My Tenders" action={<PackInput label="Upload a tender" compact onFiles={files => upload(null, files)} busy={busy} />}>
    Reopen tender packs you’ve uploaded and see what needs your attention.
  </PageHeading>
    {entries.length === 0 ? <Empty icon={FolderOpen} title="No uploaded tenders yet"
      action={<a className="ss-button ss-secondary" href="#/discover">Browse opportunities</a>}>
      Upload a tender pack from Discover or from an opportunity’s assessment.
    </Empty> : <ul className="ss-list ss-stack">{entries.map(item => {
      const result = details[item.id]?.assessment
      const action = result?.next_action || ({
        queued: 'Your documents are in the assessment queue.',
        running: 'TenderIQ is checking the tender documents.',
        failed: 'Open the assessment to see the upload or processing issue.',
        disabled: 'Open the assessment to see why analysis is unavailable.',
      })[item.pack_status] || 'Open the assessment to review its next action.'
      return <li key={item.id} className="ss-card ss-summary-card">
        <div><p className="ss-muted">{item.buyer || 'Tender pack'}</p><h2><a href={tenderLink(item.id)}>{item.title}</a></h2>
          <p>{action}</p></div>
        <div className="ss-stack"><span className="ss-chip">{states[item.pack_status] || 'Assessment pending'}</span>
          <small>{deadline(result ? result.deadline : item.deadline)}</small>
          <a className="ss-inline-link" href={tenderLink(item.id)}>Open assessment <ArrowRight size={16} aria-hidden /></a></div>
      </li>
    })}</ul>}
  </>
}

function UpdateList({ alerts, markRead }) {
  return <ul className="ss-list ss-stack">{alerts.map(item => <li className="ss-card ss-update" key={item.opportunity + item.release_id}>
    <div className="ss-icon-tile"><Bell size={19} aria-hidden /></div>
    <div><div className="ss-update-meta">{item.read_at ? 'Update' : 'New update'}{item.created_at && ' · ' + titleDate(item.created_at)}
      {item.synthetic && <span className="ss-chip">Simulated</span>}</div>
      <h3>{item.title || 'Tender update'}</h3><p><strong>{readableUpdate(item.message)}</strong></p><p>{item.next_action}</p>
      <a className="ss-inline-link" href={tenderLink(item.opportunity)} onClick={() => markRead(item)}>Open update <ArrowRight size={16} aria-hidden /></a>
    </div></li>)}</ul>
}

function outstandingActions(tender) {
  if (!tender?.pack) return []
  const { pack, assessment } = tender
  const action = (label, problem, section) => ({ label, problem, section, tender })
  if (['identity_pending', 'identity_mismatch', 'identity_unverified'].includes(pack.status)) {
    return [action('Review document identity', assessment.next_action, 'document-identity')]
  }
  if (['failed', 'disabled'].includes(pack.status)) {
    return [action('Review tender documents', pack.error || 'The pack could not be assessed. Review the processing status.', 'tender-documents')]
  }
  if (pack.status !== 'completed') return []

  const checks = []
  if (assessment.deadline_conflict) {
    checks.push(action('Compare submission deadlines',
      'The sources give different dates: ' + assessment.deadline_options.map(deadline).join(' or ') + '. Confirm the governing deadline with the buyer.',
      'assessment-deadline'))
  } else if (!assessment.deadline) {
    checks.push(action('Check submission deadline', 'No submission deadline could be confirmed. Check the source documents or ask the buyer.', 'assessment-deadline'))
  }
  const missing = assessment.findings.filter(item => ['missing_referenced_document', 'ambiguity', 'conflict'].includes(item.kind))
    .map(item => item.statement)
  const coverage = assessment.limitations.filter(item => !/^(Conflicting submission deadlines|No confirmed submission deadline)/.test(item))
  const gaps = [...new Set([...missing, ...coverage.map(item => customerChecks[item] || item)])]
  if (gaps.length) checks.push(action('Review missing or unclear information', gaps.join(' '), 'assessment-checks'))

  const eligibility = assessment.mandatory.filter(item => item.company_status !== 'company_reported_current')
  if (eligibility.length) checks.push(action('Review eligibility requirements',
    eligibility.map(item => item.statement + ' ' + (complianceReasons[item.compliance_reason] || statuses[item.company_status])).join(' '), 'eligibility'))
  return checks
}

export function Assistant({ detailsState, notifications, tenders, details, markRead }) {
  const real = notifications.filter(item => !item.synthetic)
  const demo = notifications.filter(item => item.synthetic)
  const pending = tenders.filter(item => !item.synthetic).flatMap(item => outstandingActions(details[item.id]))
  return <><PageHeading title="Assistant">Stay on top of published deadline changes, buyer amendments and checks that could affect your bid.</PageHeading>
    <div className="ss-assistant-grid">
      <section className="ss-stack"><h2>Notification history</h2><p>Updates are kept separately from the checks that still need action.</p>
        {real.length ? <UpdateList alerts={real} markRead={markRead} /> :
          <Empty icon={Bell} title="You’re up to date">Buyer updates and completed assessments will appear here with a link to the tender and the next action.</Empty>}
      </section>
      <section className="ss-stack"><h2>Outstanding checks</h2>
        {detailsState === 'loading' ? <p role="status">Checking your tender assessments…</p>
          : pending.length ? <ul className="ss-list ss-stack">{pending.map(({ tender, section, problem, label }) =>
            <li className="ss-card ss-body" key={tender.id + section}>
              <h3>{tender.title}</h3><p>{problem}</p>
              <a className="ss-inline-link" href={tenderLink(tender.id) + '?section=' + section}>{label} <ArrowRight size={16} aria-hidden /></a>
            </li>)}</ul> : detailsState === 'ready' && <Empty icon={ClipboardList} title="No checks to review">Unresolved checks from your uploaded tenders will appear here.</Empty>}
        {detailsState === 'incomplete' && <p role="status">Some checks could not be loaded. Refresh this page to try again.</p>}
      </section>
    </div>
    {demo.length > 0 && <section className="ss-stack"><div className="ss-section-heading"><div><h2>Demonstration updates</h2><p>Events from the fictional Westmere opportunity.</p></div></div>
      <UpdateList alerts={demo} markRead={markRead} /></section>}
  </>
}

export function Company({ value, onSave, returnTo }) {
  const [keywords, setKeywords] = useState(value.keywords.join(', '))
  const [records, setRecords] = useState(value.credentials)
  return <>{returnTo && <a className="ss-breadcrumb" href={tenderLink(returnTo)}><ArrowLeft size={16} aria-hidden /> Back to assessment</a>}
    <PageHeading title="Company">Save what your business supplies and the credentials it holds. TenderIQ uses these details to match notices and assess requirements.</PageHeading>
    <form className="ss-company" onSubmit={event => {
      event.preventDefault()
      onSave({ keywords: keywords.split(/[\s,]+/).filter(Boolean), credentials: records })
    }}>
      <section className="ss-card ss-body"><div className="ss-icon-tile"><Building2 size={20} aria-hidden /></div>
        <h2>Services and tender preferences</h2>
        <label className="ss-field">What do you supply?
          <input value={keywords} onChange={event => setKeywords(event.target.value)} aria-describedby="keyword-help" />
        </label><p className="ss-note" id="keyword-help">Enter up to 12 matching terms, separated by commas, such as cloud, hosting or software.</p>
      </section>
      <section className="ss-card ss-body"><div className="ss-icon-tile"><CheckCircle2 size={20} aria-hidden /></div>
        <h2>Certifications and licences</h2><p>Record the credentials that apply to your business. Add an expiry date when you mark one as held.</p>
        {Object.entries(credentials).map(([key, name]) => <div className="ss-credential" key={key}>
          <label className="ss-field">{name}<select value={records[key]?.status || ''} onChange={event => {
            const next = { ...records }
            if (event.target.value) next[key] = { status: event.target.value, expires_on: null }
            else delete next[key]
            setRecords(next)
          }}>
            <option value="">No evidence recorded</option><option value="held">Held</option>
            <option value="not_held">Not held</option><option value="renewal_pending">Renewal pending</option>
          </select></label>
          {records[key]?.status === 'held' && <label className="ss-field">{name} expiry
            <input type="date" required value={records[key].expires_on || ''} onChange={event => setRecords({
              ...records, [key]: { status: 'held', expires_on: event.target.value },
            })} /></label>}
        </div>)}
      </section>
      <div className="ss-actions"><button className="ss-button ss-primary">Save company details</button>
        {returnTo && <a className="ss-button ss-secondary" href={tenderLink(returnTo)}>Back to assessment</a>}</div>
    </form>
  </>
}

export function Demo({ resources, amendment, download }) {
  return <>
    <PageHeading title="Demo journey">Explore a prepared tender and see how changing company evidence affects the recommendation. This area uses fictional data.</PageHeading>
    <section className="ss-card ss-body ss-demo-intro">
      <div className="ss-icon-tile"><FlaskConical size={22} aria-hidden /></div>
      <h2>Synthetic Westmere cloud hosting</h2>
      <p>The example workspace includes a fictional company profile. Review the tender, check its licence requirement, then see how a buyer update reaches the Assistant.</p>
      <ol className="ss-demo-steps">
        <li>Open the example and read the recommendation and cited requirements.</li>
        <li>Under Company, try setting the waste carrier licence to Not held, save and reopen the assessment.</li>
        <li>Simulate a buyer amendment here, then open the corresponding update in Assistant.</li>
      </ol>
      <div className="ss-actions">
        <a className="ss-button ss-primary" href={tenderLink(exampleTender)}>Open example assessment <ArrowRight size={16} aria-hidden /></a>
        <button className="ss-button ss-secondary" onClick={amendment}>Simulate buyer amendment</button>
        <a className="ss-inline-link" href="#/assistant">View Assistant</a>
      </div>
    </section>
    {resources?.packs?.length > 0 && <details className="ss-card ss-disclosure"><summary>Synthetic test packs</summary>
      <p>Download a pack, unzip it and select its files together when uploading.</p>
      <ul className="ss-list ss-downloads">{resources.packs.map(({ filename, label }) => <li key={filename}>
        <button type="button" className="ss-inline-link ss-download-button" onClick={() => download(filename)}><ArrowDownToLine size={16} aria-hidden /> {label} · ZIP</button>
      </li>)}</ul>
      {resources.answer_key && <button type="button" className="ss-inline-link ss-download-button" onClick={() => download('expected-answers.md')}>Download expected answers</button>}
    </details>}
  </>
}

export function Welcome({ demo, start, signIn }) {
  return <main className="ss-welcome"><div className="ss-welcome-card">
    <div className="ss-icon-tile"><Compass size={30} aria-hidden /></div>
    <strong className="ss-wordmark">Tender<span>IQ</span></strong>
    <h1>Find tenders worth pursuing</h1>
    <p>Discover public contracts, see what each buyer requires and know your next step before you spend time preparing a bid.</p>
    <ul className="ss-list">
      <li><Compass size={19} aria-hidden /> Find opportunities matched to your services.</li>
      <li><FileText size={19} aria-hidden /> Assess tender packs and check the evidence.</li>
      <li><Bell size={19} aria-hidden /> Track published changes and outstanding actions.</li>
    </ul>
    {demo ? <button className="ss-button ss-primary" onClick={start}>Open workspace <ArrowRight size={18} aria-hidden /></button> :
      <form className="ss-stack" onSubmit={event => { event.preventDefault(); signIn(new FormData(event.currentTarget).get('token')) }}>
        <label className="ss-field">Workspace access token<input name="token" type="password" required /></label>
        <button className="ss-button ss-primary">Sign in</button>
      </form>}
    {demo && <small>Private preview · genuine notices and a separate fictional demo journey.</small>}
  </div></main>
}
