# Start the local research model and the Docker demo together.
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$python = Join-Path $project 'output/lampang_tabicl_env/Scripts/python.exe'
if (!(Test-Path -LiteralPath $python)) {
    throw 'The local Lampang Python environment is missing. See docs/LAMPANG_SELECTIVE_REVIEW.md.'
}
$portCheck = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 8766)
try { $portCheck.Start() }
catch { throw 'Port 8766 is already in use. Close the existing Lampang worker before starting another.' }
finally { $portCheck.Stop() }
$logs = Join-Path ([System.IO.Path]::GetTempPath()) ('raksha-lampang-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $logs | Out-Null
$previousToken = $env:LAMPANG_SERVICE_TOKEN
$previousUrl = $env:LAMPANG_SERVICE_URL
$previousHubMode = $env:HF_HUB_OFFLINE
$worker = $null
try {
    $env:LAMPANG_SERVICE_TOKEN = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
    $env:LAMPANG_SERVICE_URL = 'http://host.docker.internal:8766'
    $env:HF_HUB_OFFLINE = '1'
    $worker = Start-Process -FilePath $python -WorkingDirectory (Join-Path $project 'backend') `
        -ArgumentList '-m uvicorn ml.inference.lampang_server:app --host 127.0.0.1 --port 8766 --no-access-log' `
        -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logs 'worker.out.log') `
        -RedirectStandardError (Join-Path $logs 'worker.err.log')
    $ready = $false
    foreach ($attempt in 1..40) {
        if ($worker.HasExited) { break }
        try {
            $health = Invoke-RestMethod 'http://127.0.0.1:8766/health' -TimeoutSec 1
            if ($health.status -eq 'ready' -and !$worker.HasExited) { $ready = $true; break }
        } catch { Start-Sleep -Milliseconds 750 }
    }
    if (!$ready) { throw "The Lampang worker did not start. Check the logs at $logs." }
    Push-Location $project
    try { docker compose up --build }
    finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw 'Docker Compose failed to start or run the app.' }
} finally {
    if ($worker -and !$worker.HasExited) { Stop-Process -Id $worker.Id }
    $env:LAMPANG_SERVICE_TOKEN = $previousToken
    $env:LAMPANG_SERVICE_URL = $previousUrl
    $env:HF_HUB_OFFLINE = $previousHubMode
}
