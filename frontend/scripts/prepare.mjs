import { copyFileSync, cpSync, existsSync, mkdirSync, statSync } from 'node:fs'
import { spawnSync } from 'node:child_process'

// Keep the vendor module, its relative worker/worklet URLs and notices intact.
const alpha = 'node_modules/@coderline/alphatab'
mkdirSync('public/alphatab', {recursive:true})
for (const suffix of ['', '.core', '.worker', '.worklet']) {
  const file = 'alphaTab' + suffix + '.min.mjs'
  copyFileSync(alpha + '/dist/' + file, 'public/alphatab/' + file)
}
copyFileSync(alpha + '/LICENSE', 'public/alphatab/LICENSE.txt')
cpSync(alpha + '/dist/font', 'public/alphatab/font', {recursive:true})
for (const file of ['default.sf3','default-README.md','default-LICENSE.txt'])
  copyFileSync(alpha + '/dist/soundfont/' + file, 'public/alphatab/' + file)

const python = process.platform === 'win32' ? '../.venv/Scripts/python.exe' : '../.venv/bin/python'
const source = 'scripts/sandbox.py'
const stamp = 'public/sandbox/g10/timeline.json'
const files = ['study', 'long', ...Array.from({length: 10}, (_, i) => 'g' + String(i + 1).padStart(2, '0'))]
if (process.argv.includes('--force') || !existsSync(stamp) || statSync(source).mtimeMs > statSync(stamp).mtimeMs ||
    files.some(id => !existsSync('public/sandbox/' + id + '/timeline.json') ||
      (id.startsWith('g') && statSync('../tests/golden/' + id + '.musicxml').mtimeMs > statSync(stamp).mtimeMs))) {
  const executable=existsSync(python) ? python : 'python'
  if(process.env.CF_PAGES && !existsSync(python)) {
    const setup=spawnSync(executable,['-m','pip','install','-r','requirements.txt'],{stdio:'inherit'})
    if(setup.status!==0) throw setup.error ?? new Error('Sandbox dependencies unavailable')
  }
  const result = spawnSync(executable, [source], { stdio: 'inherit' })
  if (result.error) throw result.error
  process.exitCode = result.status ?? 1
}
