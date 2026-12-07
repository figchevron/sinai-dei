# Installs "our FIG Service" (com.fig.service) on the connected phone and runs the Flash swap.
#
# Usage (double-click run.bat, or):
#   powershell -ExecutionPolicy Bypass -File install-on-device.ps1
#   powershell -ExecutionPolicy Bypass -File install-on-device.ps1 -Serial <serial>   (when two phones are connected)
#   ... -NoPause        reboot right after the swap, without waiting for a key press
#
# Before running: disable the old Flash in the phone's Settings > Apps.
param([string]$Serial = "", [switch]$NoPause, [string]$ApkName = "flash-installer.apk")

$ErrorActionPreference = "Stop"
$localAdb = Join-Path $PSScriptRoot "platform-tools\adb.exe"
$sdkAdb = Join-Path $env:LOCALAPPDATA "Android\Sdk\platform-tools\adb.exe"
$adb = if (Test-Path $localAdb) { $localAdb } else { $sdkAdb }
$apk = Join-Path $PSScriptRoot $ApkName
$pkg = if ($ApkName -eq "fig-yanes-installer.apk") { "com.fig.yanes" } else { "com.fig.service" }
$activity = "$pkg/com.flash.updater.MainActivity"
$tag = "FlashInstaller"

function Adb {
    if ($Serial) { & $adb -s $Serial @args } else { & $adb @args }
}

function Wait-Boot {
    Adb wait-for-device | Out-Null
    do {
        Start-Sleep -Seconds 5
        $b = (Adb shell getprop sys.boot_completed | Out-String).Trim()
    } while ($b -ne "1")
    # fig_magisk_setup.sh runs right after boot and needs a moment to grant root
    Start-Sleep -Seconds 25
}

# Launches the installer once and waits for a result marker:
#   done / fix_done / fix_reboot / failed / need_reboot / timeout
function Run-Installer([int]$minutes) {
    Adb logcat -c
    Adb shell am start -n $activity "--ez" "auto" "true" | Out-Null
    $deadline = (Get-Date).AddMinutes($minutes)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 5
        $log = Adb logcat -d -s "${tag}:I" | Out-String
        if ($log -match "FIX_ENABLED") { return "fix_done" }
        if ($log -match "FIX_NEEDS_REBOOT") { return "fix_reboot" }
        if ($log -match "FIX_FAILED") { return "failed" }
        if ($log -match "SWAP_DONE") { return "done" }
        if ($log -match "SWAP_FAILED") { return "failed" }
        if ($log -match "NEED_REBOOT_FOR_ROOT") { return "need_reboot" }
    }
    return "timeout"
}

# True when PackageManager already registered the NEW Flash from /system/app
# (i.e. the swap itself is complete and no reboot is needed for registration).
function Test-NewFlashRegistered {
    $p = (Adb shell pm path com.flash.updater | Out-String).Trim()
    return $p -match "^package:/system/app/FlashUpdater/"
}

if (-not (Test-Path $apk)) {
    Write-Host "missing: $apk"
    exit 1
}

Write-Host "== devices =="
& $adb devices -l

Write-Host "== waiting for device =="
Adb wait-for-device | Out-Null

Write-Host "== disabling old Flash (com.flash.updater) via ADB =="
Adb shell "pm disable-user --user 0 com.flash.updater" | Out-Null
Adb shell "pm list packages -d | grep -q com.flash.updater && echo 'disabled: OK' || echo 'WARNING: could not disable com.flash.updater'"

Write-Host "== install installer =="
$installOut = (Adb install -r $apk 2>&1 | Out-String).Trim()
if ($installOut -match "INSTALL_FAILED_UPDATE_INCOMPATIBLE") {
    Write-Host "Signature mismatch detected - uninstalling existing com.fig.service..."
    Adb uninstall $pkg 2>&1 | Out-Null
    Adb shell "pm uninstall --user 0 $pkg" 2>&1 | Out-Null
    $installOut = (Adb install -r $apk 2>&1 | Out-String).Trim()
}
Write-Host $installOut
if ($installOut -notmatch "Success") {
    Write-Host "RESULT: install failed"
    exit 1
}

Write-Host "== run installer on the phone =="
$result = Run-Installer 3
if ($result -eq "need_reboot") {
    Write-Host "== no root yet: the ROM grants root to com.fig.service during boot -> rebooting =="
    Adb reboot | Out-Null
    Wait-Boot
    $result = Run-Installer 6
}
if ($result -eq "fix_reboot") {
    Write-Host "== enable-fix written to package settings: the phone reboots itself =="
    Wait-Boot
    $result = "fix_done"
}

Write-Host ""
Write-Host "== installer log from the phone (/sdcard/fig_test_out.txt) =="
Adb shell cat /sdcard/fig_test_out.txt

if ($result -notin @("done", "fix_done")) {
    Write-Host ""
    Write-Host "RESULT: $result - nothing more to do here, read the log above."
    exit 1
}

Write-Host ""
Write-Host "== state =="
Adb shell "pm path com.flash.updater; dumpsys package com.flash.updater | grep -E 'versionName|enabled=' | head -3; dumpsys device_policy | grep -iE 'Device Owner' -A2 | head -4"

# The swap path needs one reboot so PackageManager registers the burned Flash.
# The fix path (Flash already in place, only enabling it) needs no reboot.
if ($result -eq "done" -and -not (Test-NewFlashRegistered)) {
    if (-not $NoPause) {
        Write-Host ""
        Write-Host "Press any key to reboot the phone and load the new Flash (Ctrl+C to stop here)..."
        $null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
    }
    Adb reboot | Out-Null
    Wait-Boot
    Write-Host "== state after reboot =="
    Adb shell "dumpsys device_policy | grep -iE 'Device Owner|admin=' | head -4; pm path com.flash.updater; dumpsys package com.flash.updater | grep versionName"
}

Write-Host ""
Write-Host "RESULT: finished."
Write-Host "Note: on the next reboot the new Flash completes its own setup and closes ADB"
Write-Host "      (fail-closed until the server allows it) - that is by design."
