import { execFileSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'

test('a buyer amendment updates a matched assessment and creates one useful alert', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Open workspace' }).click()
  await expect(page.getByRole('heading', { name: 'Discover opportunities' })).toBeVisible()
  await expect(page.getByText('Synthetic test packs', { exact: true })).toHaveCount(0)
  await page.getByRole('link', { name: 'Demo journey' }).first().click()
  await page.getByRole('link', { name: 'Open example assessment' }).click()
  await expect(page.getByRole('heading', { name: 'Synthetic Westmere cloud hosting', level: 1 })).toBeVisible()
  let assessment = page.getByRole('region', { name: 'Assessment' })
  await expect(assessment.getByRole('heading', { name: 'Check this first' })).toBeVisible()
  await expect(assessment.getByText('Company compliance not established')).toBeVisible()
  const originalDate = await assessment.locator('dd').first().textContent()

  await assessment.getByText('Source evidence', { exact: true }).click()
  await expect(assessment.getByText('Westmere ITT.pdf · v1 · page:1').first()).toBeVisible()
  await page.getByRole('link', { name: 'Update company evidence' }).click()
  await page.getByRole('combobox', { name: 'Waste carrier licence', exact: true }).selectOption('not_held')
  await page.getByRole('button', { name: 'Save company details' }).click()
  await expect(page.getByRole('status')).toContainText('Company details saved')
  await page.getByRole('link', { name: 'Back to assessment' }).first().click()
  await expect(assessment.getByRole('heading', { name: 'Don’t bid' })).toBeVisible()

  await page.getByRole('link', { name: 'Demo journey' }).first().click()
  await page.getByRole('button', { name: 'Simulate buyer amendment' }).click()
  await expect(page.getByRole('status')).toContainText('Synthetic buyer amendment imported')
  await page.getByRole('link', { name: 'Assistant', exact: true }).click()
  await expect(page.getByText(/Published deadline changed from/)).toHaveCount(1)
  await page.getByRole('link', { name: 'Open update' }).click()
  await expect(assessment.locator('dd').first()).not.toHaveText(originalDate)
  await expect(assessment.getByRole('heading', { name: 'Synthetic Westmere cloud hosting', level: 1 })).toBeVisible()
  await assessment.getByText('Source evidence', { exact: true }).click()
  await expect(assessment.getByText('Westmere ITT and addendum.pdf · v2 · page:1').first()).toBeVisible()
  await page.getByRole('link', { name: 'Demo journey' }).first().click()
  await page.getByRole('button', { name: 'Simulate buyer amendment' }).click()
  await expect(page.getByRole('status')).toContainText('Synthetic buyer amendment imported')
  await page.getByRole('link', { name: 'Assistant', exact: true }).click()
  await expect(page.getByText(/Published deadline changed from/)).toHaveCount(1)
})


test('a customer uploads a pack they found elsewhere in one action', async ({ page }) => {
  const directory = mkdtempSync(join(tmpdir(), 'tenderiq-upload-'))
  try {
    execFileSync('python', ['-m', 'tests.fixtures.milestone4_packs', directory], {
      cwd: fileURLToPath(new URL('../../', import.meta.url)),
    })
    await page.goto('/')
    await page.getByRole('button', { name: 'Open workspace' }).click()
    await page.getByLabel('Upload a tender you found elsewhere').setInputFiles([
      join(directory, 'formal-override', 'ITT.pdf'),
      join(directory, 'formal-override', 'Buyer Addendum 01.pdf'),
    ])
    const assessment = page.getByRole('region', { name: 'Assessment' })
    await expect(assessment.getByText('Pack v1 · completed')).toBeVisible({ timeout: 15000 })
    await expect(assessment.getByText(/Deadline comes from an explicit buyer addendum/)).toBeVisible()
    await expect(assessment.getByText(/17 Mar 2027/)).toBeVisible()
    await expect(assessment.getByRole('heading', { name: 'Uploaded tender', exact: true, level: 1 })).toBeVisible()
    await page.getByRole('button', { name: 'Rename tender' }).click()
    await page.getByRole('textbox', { name: 'Tender name' }).fill('Example cloud services contract')
    await page.getByRole('button', { name: 'Save name' }).click()
    await expect(assessment.getByRole('heading', { name: 'Example cloud services contract', level: 1 })).toBeVisible()
    await page.getByRole('link', { name: 'My Tenders', exact: true }).first().click()
    await expect(page.getByRole('heading', { name: 'My Tenders', level: 1 })).toBeVisible()
    await page.getByRole('link', { name: 'Open assessment' }).click()
    await expect(assessment.getByRole('heading', { name: 'Example cloud services contract', exact: true, level: 1 })).toBeVisible()
    await page.getByRole('link', { name: 'Assistant', exact: true }).click()
    await expect(page.getByText(/Assessment needs a check\./)).toBeVisible()
    await page.getByRole('listitem').filter({ hasText: 'Assessment needs a check.' }).getByRole('link', { name: 'Open update' }).click()
    await assessment.getByText('Source evidence', { exact: true }).click()
    await expect(assessment.getByText(/Buyer Addendum 01.pdf · v1 · page:1/)).toBeVisible()
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
})

test('Discover identifies a public notice and opens its named preliminary assessment', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Find tenders worth pursuing' })).toBeVisible()
  await page.getByRole('button', { name: 'Open workspace' }).click()
  const discovery = page.getByRole('region', { name: 'Matched public notices' })
  await expect(discovery.getByText('Browser Test Council')).toBeVisible()
  await expect(discovery.getByText('£80,000')).toBeVisible()
  await expect(discovery.getByRole('heading', { name: 'Tender title Cloud service notice' })).toBeVisible()
  await expect(page.getByText('Synthetic Westmere cloud hosting')).toHaveCount(0)
  await page.getByRole('link', { name: 'View opportunity: Cloud service notice' }).click()
  await expect(page.getByRole('heading', { name: 'Cloud service notice', level: 1 })).toBeVisible()
  await expect(page.getByText('Preliminary notice match', { exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Cloud service notice', level: 1 })).toBeVisible()
})

test('workspace navigation remains usable on a narrower screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await page.getByRole('button', { name: 'Open workspace' }).click()
  await expect(page.getByRole('heading', { name: 'Discover opportunities' })).toBeVisible()
  const hasHorizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)
  expect(hasHorizontalOverflow).toBe(false)
  await page.getByRole('link', { name: 'Company', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Company', level: 1 })).toBeVisible()
})

test('an unrelated synthetic pack cannot change a public tender deadline', async ({ page }) => {
  const directory = mkdtempSync(join(tmpdir(), 'tenderiq-identity-'))
  try {
    execFileSync('python', ['-m', 'tests.fixtures.milestone4_packs', directory], {
      cwd: fileURLToPath(new URL('../../', import.meta.url)),
    })
    await page.goto('/')
    await page.getByRole('button', { name: 'Open workspace' }).click()
    await page.getByRole('link', { name: 'View opportunity: Cloud service notice' }).click()
    await page.locator('input[type=file]').setInputFiles([
      join(directory, 'formal-override', 'ITT.pdf'),
      join(directory, 'formal-override', 'Buyer Addendum 01.pdf'),
    ])
    const identity = page.getByRole('region', { name: 'Document identity' })
    await expect(identity.getByRole('button', { name: 'Assess documents separately' })).toBeVisible()
    await expect(identity.getByText('Buyer Addendum 01.pdf')).toBeVisible()
    await expect(page.getByText('Published procurement deadline')).toBeVisible()
    await expect(page.getByText(/2 Jan 2099/)).toBeVisible()
    await expect(page.getByText('Verified revised deadline')).toHaveCount(0)
    const assistant = page.getByRole('link', { name: 'Assistant', exact: true })
    await assistant.click()
    const action = page.getByRole('link', { name: 'Review document identity' })
    await expect(action).toBeVisible()
    const historical = page.getByRole('listitem').filter({ hasText: 'Tender identity conflict.' })
    await historical.getByRole('link', { name: 'Open update' }).click()
    await assistant.click()
    await expect(historical.getByText('Update ·', { exact: false }).first()).toBeVisible()
    await expect(historical.getByText('New update', { exact: false })).toHaveCount(0)
    await expect(action).toBeVisible()
    await action.click()
    await expect(identity).toBeFocused()
    await identity.getByRole('button', { name: 'Assess documents separately' }).click()
    await expect(page.getByRole('heading', { name: 'Uploaded tender', level: 1 })).toBeVisible()
    await assistant.click()
    await expect(historical).toBeVisible()
    await expect(page.getByRole('link', { name: 'Review missing or unclear information' }).first()).toBeVisible({ timeout: 15000 })
    await expect(action).toHaveCount(0)
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
})

test('an eligibility check clears when company evidence satisfies it', async ({ page }) => {
  const directory = mkdtempSync(join(tmpdir(), 'tenderiq-eligibility-'))
  try {
    const pack = join(directory, 'ITT.pdf')
    execFileSync('python', ['-c', [
      'from pathlib import Path',
      'import sys',
      'from tests.fixtures.documents import make_pdf',
      'Path(sys.argv[1]).write_bytes(make_pdf("Contract title: Council recycling services\\nSubmission deadline: 2099-03-12T12:00:00+00:00\\nMandatory licence: Hold a current waste carrier licence at submission."))',
    ].join('\n'), pack], { cwd: fileURLToPath(new URL('../../', import.meta.url)) })
    await page.goto('/')
    await page.getByRole('button', { name: 'Open workspace' }).click()
    await page.getByLabel('Upload a tender you found elsewhere').setInputFiles(pack)
    await expect(page.getByRole('heading', { name: 'Council recycling services', level: 1 })).toBeVisible()
    const assistant = page.getByRole('link', { name: 'Assistant', exact: true })
    await assistant.click()
    const checks = page.getByRole('listitem').filter({ hasText: 'Council recycling services' })
      .filter({ has: page.getByRole('link', { name: 'Review eligibility requirements' }) })
    await checks.getByRole('link', { name: 'Review eligibility requirements' }).click({ timeout: 15000 })
    await expect(page.getByRole('region', { name: 'Mandatory requirements' })).toBeFocused()
    await page.getByRole('link', { name: 'Update company evidence' }).click()
    await page.getByRole('combobox', { name: 'Waste carrier licence', exact: true }).selectOption('held')
    await page.getByLabel('Waste carrier licence expiry').fill('2099-12-31')
    await page.getByRole('button', { name: 'Save company details' }).click()
    await expect(page.getByRole('status')).toContainText('Company details saved')
    await assistant.click()
    await expect(page.getByText('Checking your tender assessments…')).toHaveCount(0)
    await expect(checks).toHaveCount(0)
    await expect(page.getByRole('listitem').filter({ hasText: 'Council recycling services' })
      .getByRole('link', { name: 'Open update' })).toBeVisible()
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
})

test('an unresolved deadline links to both dates and clears after a corrected pack', async ({ page }) => {
  const pdf = lines => execFileSync('python', ['-c',
    'from tests.fixtures.documents import make_pdf; import sys; sys.stdout.buffer.write(make_pdf(sys.argv[1]))',
    lines.join('\n')], { cwd: fileURLToPath(new URL('../../', import.meta.url)) })
  const base = ['Contract title: Riverbank services', 'Submission deadline: 2099-03-12T12:00:00+00:00']
  const conflicting = pdf([...base, 'Submission deadline: 2099-03-14T12:00:00+00:00'])
  const file = buffer => ({ name: 'ITT.pdf', mimeType: 'application/pdf', buffer })
  await page.goto('/')
  await page.getByRole('button', { name: 'Open workspace' }).click()
  await page.getByLabel('Upload a tender you found elsewhere').setInputFiles(file(conflicting))
  await expect(page.getByRole('heading', { name: 'Riverbank services', level: 1 })).toBeVisible()
  const assistant = page.getByRole('link', { name: 'Assistant', exact: true })
  await assistant.click()
  const action = page.getByRole('listitem').filter({ hasText: 'Riverbank services' })
    .getByRole('link', { name: 'Compare submission deadlines' })
  await action.click({ timeout: 15000 })
  const assessment = page.locator('#assessment-deadline')
  await expect(assessment).toBeFocused()
  await expect(assessment.getByText(/12 Mar 2099.*14 Mar 2099/)).toBeVisible()
  await page.getByLabel('Add tender pack').setInputFiles(file(pdf(base)))
  await expect(page.getByText('Pack v2 · completed')).toBeVisible({ timeout: 15000 })
  await assistant.click()
  await expect(page.getByText('Checking your tender assessments…')).toHaveCount(0)
  await expect(action).toHaveCount(0)
})
