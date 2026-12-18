param(
    [string]$BoardPort = "COM10",
    [int]$Baud = 115200,
    [string]$BoardUser = "root",
    [int]$Port = 8765,
    [switch]$NoAutoConnect,
    [switch]$NoOpen
)

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $MyInvocation.MyCommand.Path
$url = "http://127.0.0.1:$Port/"

function Test-Dashboard {
    try {
        $response = Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$Port/api/status" -TimeoutSec 2
        return $response.StatusCode -eq 200
    } catch {
        return $false
    }
}

if (Test-Dashboard) {
    Write-Host "Dashboard is already running: $url"
    if (-not $NoOpen) { Start-Process $url }
    exit 0
}

# Prefer the Python runtime that already has pyserial installed.
$candidate = "C:\Users\lenovo\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
$python = if (Test-Path $candidate) { $candidate } else { "python" }

if (-not $NoAutoConnect -and -not $env:BOARD_PASS) {
    $secure = Read-Host "开发板 $BoardUser 密码" -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
    $env:BOARD_PASS = $plain
}

$env:BOARD_PORT = $BoardPort
$env:BOARD_BAUD = "$Baud"
$env:BOARD_USER = $BoardUser
$env:PYTHONIOENCODING = "utf-8"

New-Item -ItemType Directory -Force -Path (Join-Path $project "logs") | Out-Null
$out = Join-Path $project "logs\dashboard.out.log"
$err = Join-Path $project "logs\dashboard.err.log"
$arguments = @("app.py", "--port", "$Port")
if ($NoAutoConnect) { $arguments += "--no-auto-connect" }
$process = Start-Process -FilePath $python -ArgumentList $arguments -WorkingDirectory $project `
    -RedirectStandardOutput $out -RedirectStandardError $err -WindowStyle Hidden -PassThru
$process.Id | Set-Content -Encoding ascii (Join-Path $project "logs\dashboard.pid")

$ready = $false
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Milliseconds 350
    if (Test-Dashboard) { $ready = $true; break }
}
if (-not $ready) {
    Write-Host "Dashboard failed to start. Check logs\dashboard.err.log" -ForegroundColor Red
    exit 1
}
Write-Host "Dashboard ready: $url"
Write-Host "PID: $($process.Id)"
if (-not $NoOpen) { Start-Process $url }
