# Parallel multi-device watcher for FIG-H52 only.
# Runs install-on-device.ps1 -NoPause in parallel for each connected FIG-H52 device
# and writes per-device logs + status summary under .\logs\.
#
# Usage: double-click watch.bat

param([string]$ApkName = "flash-installer.apk")

$ErrorActionPreference = "Continue"

function Resolve-Adb {
    $candidates = @(
        (Join-Path $PSScriptRoot "platform-tools\adb.exe"),
        (Join-Path $env:LOCALAPPDATA "Android\Sdk\platform-tools\adb.exe")
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { return $c }
    }
    $inPath = Get-Command adb.exe -ErrorAction SilentlyContinue
    if ($inPath) { return $inPath.Source }
    return $null
}

$adb = Resolve-Adb
$installer = Join-Path $PSScriptRoot "install-on-device.ps1"
$logsDir = Join-Path $PSScriptRoot "logs"
$summaryFile = Join-Path $logsDir "summary.csv"

if (-not $adb) {
    Write-Host "ERROR: adb.exe not found (checked .\platform-tools, Android Sdk, and PATH)." -ForegroundColor Red
    exit 1
}
if (-not (Test-Path $installer)) {
    Write-Host "ERROR: install-on-device.ps1 not found at: $installer" -ForegroundColor Red
    exit 1
}
if (-not (Test-Path $logsDir)) {
    New-Item -ItemType Directory -Path $logsDir | Out-Null
}
if (-not (Test-Path $summaryFile)) {
    "Timestamp,Serial,Model,Status,LogFile" | Out-File -FilePath $summaryFile -Encoding utf8
}

$processed = New-Object 'System.Collections.Generic.HashSet[string]'
$jobs = @{} # serial -> @{ Job = ...; Log = ...; Model = ... }

Clear-Host
Write-Host "==================================================" -ForegroundColor Cyan
Write-Host "   FIG-H52 Parallel Auto-Installer (USB Debug)    " -ForegroundColor Cyan
Write-Host "==================================================" -ForegroundColor Cyan
Write-Host "ADB:  $adb"
Write-Host "Logs: $logsDir"
Write-Host "Waiting for FIG-H52 devices... (Press Ctrl+C to stop)" -ForegroundColor Yellow
Write-Host ""

while ($true) {
    # 1. Check finished processes
    foreach ($serial in @($jobs.Keys)) {
        $entry = $jobs[$serial]
        $proc = $entry.Proc
        if ($proc.HasExited) {
            $output = Get-Content -Path $entry.Log -Raw -ErrorAction SilentlyContinue
            $ok = ($proc.ExitCode -eq 0) -and ($output -match "RESULT: finished\.")
            $status = if ($ok) { "SUCCESS" } else { "FAILED" }
            $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
            "$ts,$serial,$($entry.Model),$status,$($entry.Log)" | Out-File -FilePath $summaryFile -Append -Encoding utf8

            if ($ok) {
                Write-Host "[$ts] [SUCCESS] $serial ($($entry.Model)) -> $($entry.Log)" -ForegroundColor Green
            } else {
                Write-Host "[$ts] [FAILED]  $serial ($($entry.Model)) -> $($entry.Log)" -ForegroundColor Red
            }
            $jobs.Remove($serial)
        }
    }

    # 2. Scan connected devices
    $lines = & $adb devices 2>$null
    foreach ($line in $lines) {
        if ($line -match '^([^\s]+)\s+device$') {
            $serial = $Matches[1]
            if (-not $processed.Contains($serial)) {
                [void]$processed.Add($serial)
                $model = (& $adb -s $serial shell getprop ro.product.model 2>$null | Out-String).Trim()
                $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"

                if ($model -notmatch '^FIG[_-]H52$') {
                    Write-Host "[$ts] [SKIPPED] $serial (Model '$model' is not FIG-H52)" -ForegroundColor DarkGray
                    "$ts,$serial,$model,SKIPPED_NOT_H52," | Out-File -FilePath $summaryFile -Append -Encoding utf8
                    continue
                }

                $logFile = Join-Path $logsDir "$serial.log"
                $errFile = Join-Path $logsDir "$serial.err.log"
                Write-Host "[$ts] [STARTED] $serial ($model) -> running in background..." -ForegroundColor Cyan
                $proc = Start-Process -FilePath "powershell.exe" -ArgumentList "-ExecutionPolicy Bypass -File `"$installer`" -Serial $serial -NoPause -ApkName `"$ApkName`"" -RedirectStandardOutput $logFile -RedirectStandardError $errFile -PassThru -WindowStyle Hidden

                $jobs[$serial] = @{ Proc = $proc; Log = $logFile; Model = $model }
            }
        }
    }

    Start-Sleep -Seconds 3
}
