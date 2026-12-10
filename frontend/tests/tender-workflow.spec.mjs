import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

const referenceScript = fileURLToPath(new URL('../../tests/fixtures/documents.py', import.meta.url))
const tenderTitle = 'Synthetic Northbridge appointments service'
const finding = 'Suppliers must provide two examples of comparable public-sector work.'

function controls(page) {
  const button = name => page.getByRole('button', { name, exact: true })
  const heading = name => page.getByRole('heading', { name, exact: true })
  const nav = name => page.getByRole('navigation').getByRole('button', { name, exact: true })
  const caseTab = name => page.getByRole('main').getByRole('button', { name, exact: true })
  const status = message => expect(page.getByRole('status').filter({ hasText: message })).toBeVisible()
  return { button, heading, nav, caseTab, status }
}

async function openDemo(page) {
  await page.goto('/')
  await page.getByRole('link', { name: 'Open demo workspace', exact: true }).first().click()
  await expect(page).toHaveURL(/\/dashboard$/)
  await expect(controls(page).heading('Welcome, Alex.')).toBeVisible()
}

async function switchRoleAndOpenCase(page, role, title = tenderTitle) {
  const { button, heading, nav } = controls(page)
  await button('Demo workspace').click()
  await button(role).click()
  await expect(page.getByRole('heading', { name: /^Welcome,/ })).toBeVisible()
  await nav('Tender cases').click()
  await page.getByRole('button', { name: new RegExp('^' + title) }).click()
  await expect(heading(title)).toBeVisible()
}

async function confirmConclusion(page, firstVersion = false) {
  if (firstVersion) {
    await page.getByLabel('Reasons', { exact: true }).fill('The cited tender passage needs a buyer check.')
    await page.getByLabel('Limitations', { exact: true }).fill('Synthetic tender only.')
    await page.getByLabel('Next actions in priority order, one per line').fill('Confirm the requirement.')
    await page.getByRole('checkbox', { name: /Conclusion evidence/ }).first().check()
  }
  await page.getByRole('checkbox', { name: /I reviewed the brief/ }).check()
}

test('five demo roles take a new tender from submission to a downloaded PDF', async ({ page }) => {
  const { button, heading, nav, caseTab, status } = controls(page)
  const crashes = []
  page.on('pageerror', error => crashes.push(error.message))
  const tenderPdf = execFileSync('python', [referenceScript])
  let caseId

  await test.step('Customer confirms profile and submits a new tender', async () => {
    await openDemo(page)
    await nav('Company profile').click()
    for (const name of ['Capabilities', 'Relevant experience', 'Certifications', 'Delivery capacity',
      'Financial suitability', 'Commercial objectives']) {
      await page.getByRole('textbox', { name, exact: true }).fill('Synthetic supplier information.')
    }
    await button('Confirm profile').click()
    await expect(page.getByText(/Confirmed/)).toBeVisible()
    await nav('Overview').click()
    await button('New tender case').click()
    await page.getByLabel('Tender title').fill(tenderTitle)
    await page.getByLabel('Assessment plan').selectOption('professional')
    const created = page.waitForResponse(response =>
      new URL(response.url()).pathname === '/api/v1/cases' && response.request().method() === 'POST')
    await button('Create case').click()
    const response = await created
    expect(response.status()).toBe(201)
    caseId = (await response.json()).id
    await expect(heading(tenderTitle)).toBeVisible()
    await page.getByLabel('Tender files').setInputFiles({
      name: 'synthetic-tender.pdf', mimeType: 'application/pdf', buffer: tenderPdf,
    })
    await button('Upload 1 file').click()
    await expect(page.getByText('synthetic-tender.pdf', { exact: true })).toBeVisible()
    await button('Submit tender').click()
    await status('Tender submitted')
    await caseTab('Reports').click()
    await expect(page.getByText('A report will appear once it has been approved and released.')).toBeVisible()
  })

  await test.step('Administrator assigns three staff members', async () => {
    await switchRoleAndOpenCase(page, 'Administrator')
    await button('Assignment & audit').click()
    for (const [role, value] of [['Relationship manager', 'demo-manager'], ['Analyst', 'demo-analyst'],
      ['Approver', 'demo-approver']]) {
      await page.getByRole('combobox', { name: role, exact: true }).selectOption(value)
    }
    await button('Save assignment').click()
    await status('Assignment saved')
  })

  await test.step('Analyst cites a source and completes first review', async () => {
    await switchRoleAndOpenCase(page, 'Analyst')
    await button('Start analysis').click()
    await status('Analysis started')
    await button('Assessment').click()
    await button('Create assessment').click()
    await page.getByLabel('Executive summary').fill('Verify the requirements and confirm the conflicting deadlines.')
    await page.getByLabel('Statement', { exact: true }).fill(finding)
    await page.getByLabel('Explanation', { exact: true }).fill('Section 2.3 states the experience requirement.')
    await page.getByLabel('Source document').selectOption({ label: 'synthetic-tender.pdf · v1' })
    await page.getByLabel('Source location').selectOption('page:1')
    await page.getByLabel('Supporting excerpt').fill(finding)
    await confirmConclusion(page, true)
    await button('Save assessment').click()
    await status('Assessment version saved')
    await button('Approve first review').click()
    await status('Sent for independent review')
  })

  await test.step('Approver independently reviews the same assessment', async () => {
    await switchRoleAndOpenCase(page, 'Approver')
    await button('Assessment').click()
    await expect(page.getByText(finding, { exact: true }).first()).toBeVisible()
    await button('Approve assessment').click()
    await status('Independent approval recorded')
  })

  await test.step('Relationship manager releases the report and messages the customer', async () => {
    await switchRoleAndOpenCase(page, 'Relationship manager')
    await button('Release report').click()
    await status('Report released')
    await button('Messages').click()
    await page.getByLabel('Write a message').fill('Your synthetic tender assessment is ready.')
    await button('Send message').click()
    await status('Message sent')
  })

  await test.step('Customer downloads the PDF for this exact new case', async () => {
    await switchRoleAndOpenCase(page, 'Customer')
    await button('Messages').click()
    await expect(page.getByText('Your synthetic tender assessment is ready.', { exact: true })).toBeVisible()
    await caseTab('Reports').click()
    const downloading = page.waitForEvent('download')
    await button('Download PDF').click()
    const download = await downloading
    expect(download.suggestedFilename()).toBe(`tenderiq-${caseId}-v1.pdf`)
    expect((await readFile(await download.path())).subarray(0, 5).toString()).toBe('%PDF-')
  })

  expect(crashes).toEqual([])
})

test('landing navigation, mobile layout and token sign-in', async ({ page }) => {
  const { button, heading } = controls(page)
  await page.goto('/')
  await expect(heading('Make informed decisions about your next tender')).toBeVisible()
  await page.getByRole('link', { name: 'See how it works', exact: true }).click()
  await expect(page).toHaveURL(/#how$/)
  await openDemo(page)
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await button('Toggle navigation').click()
  await button('Sign out').click()
  await expect(heading('Open your workspace')).toBeVisible()
  await expect(page).toHaveURL(/\/auth$/)

  const session = await page.request.post('/demo-session/customer')
  expect(session.ok()).toBe(true)
  const { token } = await session.json()
  await page.getByLabel('Access token').fill(token)
  await button('Continue').click()
  await expect(heading('Welcome, Alex.')).toBeVisible()
  await expect(page).toHaveURL(/\/dashboard$/)
})

test('assigned analyst requests simulated analysis and inspects its unreviewed drafts', async ({ page }) => {
  const title = 'Synthetic tender for analysis runs'
  async function session(role) {
    const response = await page.request.post('/demo-session/' + role)
    expect(response.ok()).toBeTruthy()
    return { Authorization: 'Bearer ' + (await response.json()).token }
  }
  const customer = await session('customer')
  const admin = await session('administrator')
  const created = await page.request.post('/api/v1/cases', {
    headers: customer, data: { title, tier: 'professional' },
  })
  expect(created.status()).toBe(201)
  const base = '/api/v1/cases/' + (await created.json()).id
  const uploaded = await page.request.post(base + '/documents', {
    headers: customer,
    multipart: { file: {
      name: 'synthetic-tender.pdf', mimeType: 'application/pdf', buffer: execFileSync('python', [referenceScript]),
    } },
  })
  expect(uploaded.status()).toBe(201)
  expect((await page.request.post(base + '/actions/submit', { headers: customer })).ok()).toBeTruthy()
  expect((await page.request.put(base + '/assignment', {
    headers: admin, data: { relationship_manager: 'demo-manager', analyst: 'demo-analyst', approver: 'demo-approver' },
  })).ok()).toBeTruthy()

  await openDemo(page)
  const { button, heading, nav, caseTab } = controls(page)
  await button('Demo workspace').click()
  await button('Analyst').click()
  await expect(page.getByRole('heading', { name: /^Welcome,/ })).toBeVisible()
  await nav('Tender cases').click()
  await page.getByRole('button', { name: new RegExp('^' + title) }).click()
  await expect(heading(title)).toBeVisible()
  await caseTab('Analysis runs').click()
  await expect(page.getByText('Simulated provider. All findings are unreviewed drafts for staff use.')).toBeVisible()
  await page.getByRole('checkbox', { name: 'synthetic-tender.pdf · v1' }).check()
  const started = page.waitForResponse(response =>
    new URL(response.url()).pathname === base + '/analysis-runs' && response.request().method() === 'POST')
  await button('Request analysis').click()
  const response = await started
  expect(response.status()).toBe(202)
  const run = await response.json()
  expect(run.status).toBe('queued')
  const details = page.getByRole('region', { name: 'Analysis run details' })
  await expect(details.getByRole('status')).toContainText('Partial · Attempt 1 of 3', { timeout: 15000 })
  await expect(details.getByRole('heading', { name: 'Findings and analyst decisions' })).toBeVisible()
  await expect(details.getByText('Conflict · Uncertain')).toBeVisible()
  await expect(details.getByText(/The submission deadline is 12 March 2027 at 12:00 GMT\./)).not.toHaveCount(0)
  await expect(details.getByText(/The submission deadline is 15 March 2027 at 12:00 GMT\./)).not.toHaveCount(0)
  await expect(details.locator('cite').first()).toContainText('page:1 · Excerpt matched')
  expect((await page.request.get(base + '/analysis-runs/' + run.id, { headers: customer })).status()).toBe(403)
})

test('reviewed simulated findings and independently verified gaps reach the customer PDF', async ({ page }) => {
  const title = 'Northbridge synthetic Stage 3 tender'
  const { button, heading, caseTab, status } = controls(page)
  const switchRole = role => switchRoleAndOpenCase(page, role, title)
  const analysis = page.getByRole('region', { name: 'Analysis run details' })
  const gapList = () => analysis.getByRole('listitem').filter({
    has: page.getByText(/^(Unclassified|Critical) · (Confirm which conflicting statement governs|Find Appendix B)$/),
  })
  const report = page.getByRole('button', { name: 'Download PDF', exact: true })
  const excerpt = 'The submission deadline is 12 March 2027 at 12:00 GMT.'
  let caseId

  async function propose(gap) {
    await gap.getByText('Investigate gap', { exact: true }).click()
    await gap.getByLabel('Proposed severity').selectOption('critical')
    await gap.getByRole('textbox', { name: 'Classification rationale', exact: true }).fill('Material to the timetable and compliance checks.')
    await gap.getByRole('textbox', { name: 'Investigation', exact: true }).fill('Checked both passages in the synthetic tender.')
    await gap.getByRole('textbox', { name: 'Proposed resolution', exact: true }).fill('The uncertainty is documented for staff verification.')
    await gap.getByRole('textbox', { name: 'Customer-facing uncertainty note (optional)', exact: true }).fill('Confirm the governing deadline with the buyer.')
    if (await gap.getByRole('textbox', { name: 'Evidence excerpt 1', exact: true }).inputValue() !== excerpt) {
      const picker = gap.getByLabel('Reuse validated evidence')
      const label = await picker.locator('option').filter({ hasText: excerpt }).first().textContent()
      await picker.selectOption({ label: label.trim() })
    }
    await expect(gap.getByRole('textbox', { name: 'Evidence excerpt 1', exact: true })).toHaveValue(excerpt)
    await gap.getByRole('button', { name: 'Propose resolution' }).click()
    await expect(gap.getByText('Awaiting independent verification', { exact: true })).toBeVisible()
  }

  async function verify(gap) {
    await gap.getByLabel('Reviewer reason').fill('Independently checked the evidence and the stated uncertainty.')
    await gap.getByRole('button', { name: 'Save independent decision' }).click()
    await expect(gap.getByText('Independently verified', { exact: true })).toBeVisible()
  }

  await test.step('Customer uploads the synthetic tender and staff are assigned', async () => {
    await openDemo(page)
    await button('New tender case').click()
    await page.getByLabel('Tender title').fill(title)
    await page.getByLabel('Assessment plan').selectOption('professional')
    const created = page.waitForResponse(response =>
      new URL(response.url()).pathname === '/api/v1/cases' && response.request().method() === 'POST')
    await button('Create case').click()
    const response = await created
    expect(response.status()).toBe(201)
    caseId = (await response.json()).id
    await expect(heading(title)).toBeVisible()
    await page.getByLabel('Tender files').setInputFiles({
      name: 'stage-3-tender.pdf', mimeType: 'application/pdf', buffer: execFileSync('python', [referenceScript]),
    })
    await button('Upload 1 file').click()
    await expect(page.getByText('stage-3-tender.pdf', { exact: true })).toBeVisible()
    await button('Submit tender').click()
    await status('Tender submitted')
    await switchRole('Administrator')
    await button('Assignment & audit').click()
    for (const [role, value] of [['Relationship manager', 'demo-manager'], ['Analyst', 'demo-analyst'],
      ['Approver', 'demo-approver']]) {
      await page.getByRole('combobox', { name: role, exact: true }).selectOption(value)
    }
    await button('Save assignment').click()
    await status('Assignment saved')
  })

  await test.step('Analyst corrects the conflicting dates and proposes evidenced gap resolutions', async () => {
    await switchRole('Analyst')
    await caseTab('Analysis runs').click()
    await page.getByRole('checkbox', { name: 'stage-3-tender.pdf · v1' }).check()
    await button('Request analysis').click()
    await expect(analysis.getByRole('status')).toContainText('Partial', { timeout: 15000 })
    await page.getByLabel('Filter findings').selectOption('deadlines')
    const conflict = analysis.getByRole('listitem').filter({ hasText: 'Conflict · Uncertain' })
    await conflict.getByText('Review suggestion', { exact: true }).click()
    await conflict.getByLabel('Finding decision').selectOption('edit')
    await conflict.getByLabel('Corrected finding').fill('The two published submission deadlines conflict.')
    await conflict.getByLabel('Report explanation').fill('Both dates remain open until the buyer confirms which governs.')
    await conflict.getByLabel('Internal review reason').fill('Keep the original conflicting citations.')
    await conflict.getByRole('button', { name: 'Save finding decision' }).click()
    await expect(conflict.getByText('Analyst decision: Edit · Keep the original conflicting citations.')).toBeVisible()
    await expect(gapList()).toHaveCount(2)
    await propose(gapList().nth(0))
    await propose(gapList().nth(1))

    await switchRole('Relationship manager')
    await button('Request information').click()
    await status('Case is awaiting information. Send your request in Messages.')
    await switchRole('Analyst')
    await caseTab('Analysis runs').click()
    await analysis.getByRole('listitem').filter({ hasText: 'Conflict · Uncertain' })
      .getByRole('checkbox', { name: 'Include in assessment' }).check()
    await expect(button('Use reviewed findings in assessment')).toBeDisabled()
    await expect(page.getByText(/customer must respond to the information request/)).toBeVisible()
    await switchRole('Customer')
    await expect(caseTab('Analysis runs')).toHaveCount(0)
    await button('Submit tender').click()
    await status('Tender submitted')
    await switchRole('Analyst')
    await caseTab('Analysis runs').click()
    await analysis.getByRole('listitem').filter({ hasText: 'Conflict · Uncertain' })
      .getByRole('checkbox', { name: 'Include in assessment' }).check()
    await button('Use reviewed findings in assessment').click()
    await button('Draft executive brief').click()
    await expect(page.getByLabel('Executive summary')).toHaveValue(/submission deadlines conflict/)
    await page.getByLabel('Executive summary').fill('Human-reviewed synthetic assessment')
    await confirmConclusion(page, true)
    await button('Save assessment').click()
    await status('Assessment version saved')
    await button('Approve first review').click()
    await expect(page.getByRole('alert')).toContainText('independently verified')
  })

  await test.step('Approver verifies the gap resolutions and two people approve a fresh assessment version', async () => {
    await switchRole('Approver')
    await caseTab('Analysis runs').click()
    await verify(gapList().nth(0))
    await verify(gapList().nth(1))
    await switchRole('Analyst')
    await button('Assessment').click()
    await button('Edit assessment').click()
    await confirmConclusion(page)
    await button('Save assessment').click()
    await status('Assessment version saved')
    await button('Approve first review').click()
    await status('Sent for independent review')
    await switchRole('Approver')
    await button('Assessment').click()
    await button('Approve assessment').click()
    await status('Independent approval recorded')
  })

  await test.step('Reopening a critical gap blocks release, even after both approvals', async () => {
    await switchRole('Analyst')
    await caseTab('Analysis runs').click()
    await propose(gapList().nth(0))
    await switchRole('Relationship manager')
    await expect(page.getByText(/Assessment v2 · Release pending/)).toBeVisible()
    await button('Release report').click()
    await expect(page.getByRole('alert')).toContainText('fresh approvals')
    await caseTab('Reports').click()
    await expect(report).toHaveCount(0)
  })

  await test.step('Reverification and fresh approvals allow the customer download', async () => {
    await switchRole('Approver')
    await caseTab('Analysis runs').click()
    await verify(gapList().nth(0))
    await switchRole('Analyst')
    await button('Assessment').click()
    await button('Edit assessment').click()
    await confirmConclusion(page)
    await button('Save assessment').click()
    await status('Assessment version saved')
    await button('Approve first review').click()
    await status('Sent for independent review')
    await switchRole('Approver')
    await button('Assessment').click()
    await button('Approve assessment').click()
    await status('Independent approval recorded')
    await switchRole('Relationship manager')
    await button('Release report').click()
    await status('Report released')
    await switchRole('Customer')
    await expect(caseTab('Analysis runs')).toHaveCount(0)
    await caseTab('Reports').click()
    const downloadPromise = page.waitForEvent('download')
    await report.click()
    const download = await downloadPromise
    expect(download.suggestedFilename()).toBe(`tenderiq-${caseId}-v3.pdf`)
    expect((await readFile(await download.path())).subarray(0, 5).toString()).toBe('%PDF-')
  })
})
