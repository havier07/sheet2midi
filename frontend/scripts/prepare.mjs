import { existsSync, statSync } from 'node:fs'
import { spawnSync } from 'node:child_process'

const python = process.platform === 'win32' ? '../.venv/Scripts/python.exe' : '../.venv/bin/python'
const source = 'scripts/sandbox.py'
const stamp = 'public/sandbox/g10/timeline.json'
const files = ['study', 'long', ...Array.from({length: 10}, (_, i) => 'g' + String(i + 1).padStart(2, '0'))]
if (process.argv.includes('--force') || !existsSync(stamp) || statSync(source).mtimeMs > statSync(stamp).mtimeMs ||
    files.some(id => !existsSync('public/sandbox/' + id + '/timeline.json') ||
      (id.startsWith('g') && statSync('../tests/golden/' + id + '.musicxml').mtimeMs > statSync(stamp).mtimeMs))) {
  const result = spawnSync(existsSync(python) ? python : 'python', [source], { stdio: 'inherit' })
  if (result.error) throw result.error
  process.exitCode = result.status ?? 1
}
