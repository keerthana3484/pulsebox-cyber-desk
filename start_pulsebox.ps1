<#
.SYNOPSIS
    PulseBox Desk — Unified Local Orchestration Script
.DESCRIPTION
    Starts the local PulseBox environment:
    1. Flask Backend & Device Gateway (Port 5000: /ws/device, Port 5001: Admin & /simulator)
    2. Laptop Agent Daemon (/ws/agent loopback)
    3. Serial Bridge (Optional: enabled via -EnableSerial or auto-detected COM port)
.PARAMETER SerialPort
    COM port for physical ESP32 device over USB (default: COM3).
.PARAMETER EnableSerial
    Switch to attach USB serial bridge on $SerialPort.
.PARAMETER LiveGitHub
    Switch to disable mocks and run against live read-only GitHub API.
.PARAMETER NoAgent
    Switch to skip launching the laptop agent.
.PARAMETER OpenBrowser
    Switch to automatically launch default browser with Admin Console & Simulator.
#>

param(
    [string]$SerialPort = "COM3",
    [switch]$EnableSerial,
    [switch]$LiveGitHub,
    [switch]$NoAgent,
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Stop"

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "            PulseBox Cyber Desk Appliance                 " -ForegroundColor White
Write-Host "         Local Service Orchestration Launcher             " -ForegroundColor DarkCyan
Write-Host "==========================================================" -ForegroundColor Cyan

# 1. Environment & Path Sanity Checks
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    Write-Host "[ERROR] python.exe not found in PATH. Please install Python 3.10+." -ForegroundColor Red
    exit 1
}

# 2. Configure Environment Variables (Zero Secrets Leaked)
if ($LiveGitHub) {
    $env:USE_MOCKS = "false"
    Write-Host "[Mode] Real Mode (USE_MOCKS=false)" -ForegroundColor Yellow
} else {
    $env:USE_MOCKS = "true"
    Write-Host "[Mode] Mock Mode (USE_MOCKS=true)" -ForegroundColor Green
}

if ($EnableSerial) {
    $env:SERIAL_ENABLED = "true"
    $env:SERIAL_PORT = $SerialPort
    Write-Host "[Hardware] USB Serial Bridge enabled on $SerialPort" -ForegroundColor Magenta
} else {
    $env:SERIAL_ENABLED = "false"
    Write-Host "[Hardware] USB Serial Bridge disabled (Simulator / Wi-Fi mode)" -ForegroundColor Gray
}

$jobs = @()

try {
    # 3. Launch Flask Backend & Gateway (Ports 5000 & 5001)
    Write-Host "[1/3] Starting PulseBox Backend Gateway..." -ForegroundColor Cyan
    $backendProc = Start-Process python -ArgumentList "backend/app.py" -PassThru -NoNewWindow
    $jobs += $backendProc
    Start-Sleep -Seconds 2

    if ($backendProc.HasExited) {
        Write-Host "[ERROR] Backend failed to start. Exit code: $($backendProc.ExitCode)" -ForegroundColor Red
        exit 1
    }
    Write-Host "      Backend running (PID $($backendProc.Id))" -ForegroundColor Green

    # 4. Launch Laptop Agent
    if (-not $NoAgent) {
        Write-Host "[2/3] Starting PulseBox Laptop Agent..." -ForegroundColor Cyan
        $agentConfig = "agent/config.json"
        if (-not (Test-Path $agentConfig)) {
            Write-Host "[WARN] agent/config.json not found, using agent/config.example.json" -ForegroundColor Yellow
            $agentConfig = "agent/config.example.json"
        }
        $agentProc = Start-Process python -ArgumentList "agent/agent.py --config $agentConfig" -PassThru -NoNewWindow
        $jobs += $agentProc
        Start-Sleep -Seconds 1
        Write-Host "      Agent running (PID $($agentProc.Id))" -ForegroundColor Green
    } else {
        Write-Host "[2/3] Laptop Agent skipped (-NoAgent)" -ForegroundColor Gray
    }

    # 5. Service Status Summary
    Write-Host ""
    Write-Host "----------------------------------------------------------" -ForegroundColor DarkGray
    Write-Host "  Service Status Summary:" -ForegroundColor White
    Write-Host "  * Device Gateway WS : ws://127.0.0.1:5000/ws/device" -ForegroundColor Gray
    Write-Host "  * Admin Dashboard   : http://127.0.0.1:5001/" -ForegroundColor Green
    Write-Host "  * Browser Simulator : http://127.0.0.1:5001/simulator/" -ForegroundColor Cyan
    Write-Host "  * Agent WebSocket   : ws://127.0.0.1:5001/ws/agent" -ForegroundColor Gray
    if ($EnableSerial) {
        Write-Host "  * USB Serial Bridge : $SerialPort (115200 baud)" -ForegroundColor Magenta
    }
    Write-Host "----------------------------------------------------------" -ForegroundColor DarkGray
    Write-Host "Press Ctrl + C in this terminal to stop all PulseBox services." -ForegroundColor Yellow
    Write-Host ""

    if ($OpenBrowser) {
        Start-Process "http://127.0.0.1:5001/simulator/"
    }

    # Keep script active until user interrupts with Ctrl+C
    while ($true) {
        Start-Sleep -Seconds 1
        foreach ($proc in $jobs) {
            if ($proc.HasExited) {
                Write-Host "[WARN] Process $($proc.Id) terminated unexpectedly (ExitCode: $($proc.ExitCode))." -ForegroundColor Yellow
            }
        }
    }
}
finally {
    Write-Host "`nStopping PulseBox services..." -ForegroundColor Cyan
    foreach ($proc in $jobs) {
        if (-not $proc.HasExited) {
            Write-Host "  Terminating PID $($proc.Id)..." -ForegroundColor Gray
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        }
    }
    Write-Host "All PulseBox services stopped cleanly." -ForegroundColor Green
}

