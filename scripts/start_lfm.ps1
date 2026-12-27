# SPDX-License-Identifier: GPL-3.0-or-later
# Start the separately installed local interpreter; never touches DCS.
param(
    [string]$ServerPath = "",
    [string]$ModelPath = ""
)

$ErrorActionPreference = 'Stop'
$lfmFolder = if ($env:LFM_ROOT) { $env:LFM_ROOT } else { Join-Path $env:LOCALAPPDATA 'dcsctl\lfm' }
if (-not $ServerPath) {
    $candidates = @(
        Get-ChildItem -Path $lfmFolder -Filter 'llama-server.exe' -Recurse -ErrorAction SilentlyContinue |
            Sort-Object FullName -Descending
    )
    if ($candidates.Count -gt 0) {
        $ServerPath = $candidates[0].FullName
    } else {
        $ServerPath = Join-Path $lfmFolder 'llama-server.exe'
    }
}
if (-not $ModelPath) {
    $preferredModel = Join-Path $lfmFolder 'LFM2.5-1.2B-Instruct-Q4_K_M.gguf'
    if (Test-Path -LiteralPath $preferredModel -PathType Leaf) {
        $ModelPath = $preferredModel
    } else {
        $lfmModels = @(
            Get-ChildItem -Path $lfmFolder -Filter '*.gguf' -File -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -notlike 'mmproj*' -and $_.Name -like '*lfm*' } |
                Sort-Object Name
        )
        $otherModels = @(
            Get-ChildItem -Path $lfmFolder -Filter '*.gguf' -File -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -notlike 'mmproj*' } |
                Sort-Object Name
        )
        if ($lfmModels.Count -gt 0) {
            $ModelPath = $lfmModels[0].FullName
        } elseif ($otherModels.Count -gt 0) {
            $ModelPath = $otherModels[0].FullName
        } else {
            $ModelPath = $preferredModel
        }
    }
}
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
