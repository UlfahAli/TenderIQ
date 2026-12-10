import { execFileSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'

test('a buyer amendment updates a matched assessment and creates one useful alert', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Open synthetic demo' }).click()
  await page.getByRole('button', { name: 'Synthetic Westmere cloud hosting' }).click()
  let assessment = page.getByRole('region', { name: 'Assessment' })
  await expect(assessment.getByRole('heading', { name: 'Check this first' })).toBeVisible()
  await expect(assessment.getByText('Company compliance not established')).toBeVisible()
  const originalDate = await assessment.locator('dd').first().textContent()

  await assessment.getByText('Source evidence', { exact: true }).click()
  await expect(assessment.getByText('Westmere ITT.pdf · v1 · page:1').first()).toBeVisible()
  await page.getByRole('button', { name: 'Update company evidence' }).click()
  await page.getByRole('combobox', { name: 'Waste carrier licence', exact: true }).selectOption('not_held')
  await page.getByRole('button', { name: 'Save company details' }).click()
  await expect(assessment.getByRole('heading', { name: 'Don’t bid' })).toBeVisible()

  await page.getByRole('button', { name: 'Simulate buyer amendment' }).click()
  await expect(page.getByText(/Published deadline changed from/)).toHaveCount(1)
  await page.getByRole('button', { name: 'Open update' }).click()
  await expect(assessment.locator('dd').first()).not.toHaveText(originalDate)
  await expect(assessment.getByText('Westmere ITT and addendum.pdf · v2 · page:1').first()).toBeVisible()
  await page.getByRole('button', { name: 'Simulate buyer amendment' }).click()
  await expect(page.getByText(/Published deadline changed from/)).toHaveCount(1)
})


test('a customer uploads a pack they found elsewhere in one action', async ({ page }) => {
  const directory = mkdtempSync(join(tmpdir(), 'tenderiq-upload-'))
  try {
    execFileSync('python', ['-m', 'tests.fixtures.milestone4_packs', directory], {
      cwd: fileURLToPath(new URL('../../', import.meta.url)),
    })
    await page.goto('/')
    await page.getByRole('button', { name: 'Open synthetic demo' }).click()
    await page.getByLabel('Upload a tender you found elsewhere').setInputFiles([
      join(directory, 'formal-override', 'ITT.pdf'),
      join(directory, 'formal-override', 'Buyer Addendum 01.pdf'),
    ])
    const assessment = page.getByRole('region', { name: 'Assessment' })
    await expect(assessment.getByText('Pack v1 · completed')).toBeVisible({ timeout: 15000 })
    await expect(assessment.getByText(/Deadline comes from an explicit buyer addendum/)).toBeVisible()
    await expect(assessment.getByText(/17 Mar 2027/)).toBeVisible()
    await expect(page.getByText('Assessment complete.', { exact: true })).toBeVisible()
    await assessment.getByText('Source evidence', { exact: true }).click()
    await expect(assessment.getByText(/Buyer Addendum 01.pdf · v1 · page:1/)).toBeVisible()
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
})
