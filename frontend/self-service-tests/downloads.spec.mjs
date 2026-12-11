import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'

test('the demo workspace downloads all ten authenticated ZIP packs and the answer key', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Open workspace' }).click()
  await page.getByRole('link', { name: 'Demo journey' }).first().click()
  await page.getByText('Synthetic test packs', { exact: true }).click()

  const packs = page.getByRole('button', { name: / · ZIP$/ })
  await expect(packs).toHaveCount(10)
  const files = []
  for (const button of [...await packs.all(), page.getByRole('button', { name: 'Download expected answers' })]) {
    const responsePromise = page.waitForResponse(response => response.url().includes('/demo/downloads/'))
    const downloadPromise = page.waitForEvent('download')
    await button.click()
    const response = await responsePromise
    expect(response.status()).toBe(200)
    expect(response.request().headers()['authorization']).toBeDefined()
    const download = await downloadPromise
    files.push([download.suggestedFilename(), await download.path()])
  }

  execFileSync('python', ['-c', [
    'import json, sys',
    'from pathlib import Path',
    'from zipfile import ZipFile',
    'from tests.fixtures.milestone4_packs import PACKS',
    'files = dict(json.loads(sys.argv[1]))',
    'assert set(files) == {name + ".zip" for name in PACKS} | {"expected-answers.md"}',
    'for slug, docs in PACKS.items():',
    '    with ZipFile(files[slug + ".zip"]) as archive:',
    '        assert set(archive.namelist()) == set(docs) and archive.testzip() is None',
    'assert "Addendum 01" in Path(files["expected-answers.md"]).read_text()',
  ].join('\n'), JSON.stringify(files)], { cwd: fileURLToPath(new URL('../../', import.meta.url)) })
})
