<#
.SYNOPSIS
Launch OddVault locally (if not already running) and open it in your default browser.
#>
param(
    [int]$Port = 8501
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$VenvStreamlit = Join-Path $ProjectRoot ".venv\Scripts\streamlit.exe"
$StreamlitExe = if (Test-Path $VenvStreamlit) { $VenvStreamlit } else { (Get-Command streamlit).Source }
$AppPath = Join-Path $ProjectRoot "src\streamlit_app.py"
$Url = "http://localhost:$Port"

function Test-PortOpen {
    param([int]$CheckPort)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect("127.0.0.1", $CheckPort, $null, $null)
        $ok = $iar.AsyncWaitHandle.WaitOne(250, $false)
        if ($ok -and $client.Connected) {
            $client.EndConnect($iar)
            return $true
        }
        return $false
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

if (-not (Test-PortOpen -CheckPort $Port)) {
    Start-Process `
        -FilePath $StreamlitExe `
        -ArgumentList "run `"$AppPath`" --server.port $Port --server.headless true" `
        -WorkingDirectory $ProjectRoot `
        -WindowStyle Hidden

    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Milliseconds 500
        if (Test-PortOpen -CheckPort $Port) {
            break
        }
    }
}

Start-Process $Url
