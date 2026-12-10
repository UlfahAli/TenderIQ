import React from 'react'

export const blankCitation = () => ({ document_id: '', location: '', excerpt: '' })

export function EvidenceFields({ references, onChange, documents, sources, legend = 'Supporting evidence',
  minimum = 1, maximum = 8, evidence = [] }) {
  const current = documents.filter(doc => !documents.some(other =>
    other.filename === doc.filename && other.version > doc.version))
  const contains = (id, version) => current.some(doc => doc.id === id && (!version || doc.version === version))
  const identity = item => JSON.stringify([item.document_id, item.document_version, item.location, item.excerpt])
  const available = [...new Map(evidence.filter(ref => contains(ref.document_id, ref.document_version))
    .map(ref => [identity(ref), ref])).values()].filter(ref => !references.some(item => identity(item) === identity(ref)))
  function update(index, patch) {
    onChange(references.map((item, at) => at === index ? { ...item, ...patch } : item))
  }
  return <fieldset className="finding">
    <legend>{legend}</legend>
    {available.length > 0 && (references.length < maximum || references.some(item => !item.document_id)) &&
      <label>Reuse validated evidence<select value="" onChange={event => {
        const choice = available[Number(event.target.value)]
        if (!choice || event.target.value === '') return
        const { filename, ...reference } = choice
        const blankIndex = references.findIndex(item => !item.document_id)
        if (blankIndex === -1) onChange([...references, reference])
        else onChange(references.map((item, index) => index === blankIndex ? reference : item))
      }}>
        <option value="">Choose a previously checked quotation</option>
        {available.map((ref, index) => <option key={identity(ref)} value={index}>
          {current.find(doc => doc.id === ref.document_id)?.filename} · {ref.location} · {ref.excerpt.slice(0, 130)}
        </option>)}
      </select></label>}
    {references.map((reference, index) => <div className="detail-stack" key={index}>
      <div className="form-grid">
        <label>Evidence document {index + 1}
          <select required value={contains(reference.document_id, reference.document_version) ? reference.document_id : ''}
            onChange={event => {
              const doc = current.find(item => item.id === event.target.value)
              update(index, { ...blankCitation(), document_id: doc?.id || '', document_version: doc?.version })
            }}>
            <option value="">Select a current document</option>
            {current.map(doc => <option key={doc.id} value={doc.id}>{doc.filename} · v{doc.version}</option>)}
          </select>
        </label>
        <label>Evidence location {index + 1}
          <select required value={reference.location}
            onChange={event => update(index, { location: event.target.value, excerpt: '' })}>
            <option value="">Select a location</option>
            {Object.keys(sources[reference.document_id]?.locations || {})
              .map(location => <option key={location}>{location}</option>)}
          </select>
        </label>
      </div>
      {sources[reference.document_id]?.locations?.[reference.location] &&
        <details className="source-location"><summary>Read source text</summary>
          <pre>{sources[reference.document_id].locations[reference.location]}</pre>
        </details>}
      <label>Evidence excerpt {index + 1}
        <textarea required maxLength={4000} value={reference.excerpt}
          onChange={event => update(index, { excerpt: event.target.value })} />
      </label>
      {references.length > minimum &&
        <button type="button" className="text-button" onClick={() => onChange(references.filter((_, at) => at !== index))}>
          Remove citation {index + 1}
        </button>}
    </div>)}
    {references.length < maximum &&
      <button type="button" className="button secondary" onClick={() => onChange([...references, blankCitation()])}>Add citation</button>}
  </fieldset>
}
