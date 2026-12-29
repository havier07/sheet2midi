$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$frontend = Join-Path $root 'frontend'
$children = @()

try {
    if (-not (Test-Path (Join-Path $frontend 'node_modules\vite\bin\vite.js'))) {
        throw 'Run npm ci in frontend first.'
    }
    # Separate hidden consoles keep Ctrl+C in the supervisor until taskkill /T.
    $children += Start-Process -FilePath $python -WorkingDirectory $root -PassThru -WindowStyle Hidden `
        -ArgumentList '-m uvicorn backend.main:app --host 127.0.0.1 --port 8000'
    $children += Start-Process -FilePath 'node.exe' -WorkingDirectory $frontend -PassThru -WindowStyle Hidden `
        -ArgumentList 'node_modules/vite/bin/vite.js'
    Write-Host 'Sheet2Midi http://localhost:5173  |  API http://127.0.0.1:8000/api/health'
    Write-Host 'Press Ctrl+C to stop both process trees.'
    while ($true) {
        foreach ($child in $children) {
            if ($child.HasExited) {
                throw "Process $($child.Id) stopped with exit code $($child.ExitCode)."
            }
        }
        Start-Sleep -Milliseconds 300
    }
}
finally {
    foreach ($child in $children) {
        if (-not $child.HasExited) {
            & taskkill.exe /F /T /PID $child.Id 2>$null | Out-Null
        }
        $child.Dispose()
    }
}
