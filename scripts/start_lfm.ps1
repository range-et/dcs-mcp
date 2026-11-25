# SPDX-License-Identifier: GPL-3.0-or-later
# Start the separately installed local interpreter; never touches DCS.
param(
    [string]$ServerPath = "$env:LOCALAPPDATA\dcsctl\lfm\b12728\llama-server.exe",
    [string]$ModelPath = "$env:LOCALAPPDATA\dcsctl\lfm\LFM2.5-1.2B-Instruct-Q4_K_M.gguf"
)

$ErrorActionPreference = 'Stop'
foreach ($lfmFile in @($ServerPath, $ModelPath)) {
    if (-not (Test-Path -LiteralPath $lfmFile -PathType Leaf)) {
        throw "Missing $lfmFile. See docs/chat.md for LFM setup."
    }
}
$lfmPortCheck = [System.Net.Sockets.TcpClient]::new()
try {
    $lfmPortCheck.Connect('127.0.0.1', 8001)
    throw 'Port 8001 is already in use. Leave the existing server running, or stop it before restarting.'
} catch [System.Net.Sockets.SocketException] {
    # Nothing is listening; the server can bind the port.
} finally {
    $lfmPortCheck.Dispose()
}
$lfmFolder = Join-Path $env:LOCALAPPDATA 'dcsctl\lfm'
New-Item -ItemType Directory -Path $lfmFolder -Force | Out-Null
$lfmArgs = @(
    '-m', ('"' + $ModelPath + '"'), '--alias', 'lfm', '--host', '127.0.0.1',
    '--port', '8001', '--jinja', '-c', '8192', '-ngl', '99', '--parallel', '1'
)
$lfmServerProcess = Start-Process -FilePath $ServerPath -ArgumentList $lfmArgs `
    -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $lfmFolder 'server.stdout.log') `
    -RedirectStandardError (Join-Path $lfmFolder 'server.stderr.log')
$lfmServerProcess.Id | Set-Content -LiteralPath (Join-Path $lfmFolder 'server.pid')
Write-Output "Started local LFM server (PID $($lfmServerProcess.Id)). Logs: $lfmFolder"
