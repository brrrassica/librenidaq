# Phase 1 evidence capture: run tshark on every USBPcap interface while a
# daqmx_driver.py phase executes. Outputs pcapng + driver log per phase.
#
# Usage: powershell -File capture.ps1 -Phase <enumerate|reset|ao|ai|all>
param(
    [string]$Phase = "all",
    [string]$OutDir = "C:\Users\sales\captures"
)
$ErrorActionPreference = "Continue"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$tshark = 'C:\Program Files\Wireshark\tshark.exe'
$driver = Join-Path $PSScriptRoot 'daqmx_driver.py'

$devs = (& $tshark -D 2>$null) | Where-Object { $_ -match 'USBPcap(\d+)' }
if (-not $devs) { Write-Output "NO-USBPCAP-IFACES"; exit 2 }
Write-Output ("USBPCAP-IFACES: " + ($devs -join " | "))

$procs = @()
foreach ($d in $devs) {
    if ($d -match 'USBPcap(\d+)') { $n = $Matches[1] } else { continue }
    $out = Join-Path $OutDir ("{0}_usbpcap{1}.pcapng" -f $Phase, $n)
    $arg  = "-i \\.\USBPcap$n -w `"$out`" -a duration:180"
    $p = Start-Process -FilePath $tshark -ArgumentList $arg -PassThru -WindowStyle Hidden
    $procs += $p
    Write-Output ("CAPTURE-START usbpcap{0} pid={1} -> {2}" -f $n, $p.Id, $out)
}
Start-Sleep 2

$logFile = Join-Path $OutDir ("{0}_driver.log" -f $Phase)
& python $driver $Phase 2>&1 | Tee-Object -FilePath $logFile
Write-Output "DRIVER-DONE"

Start-Sleep 3
foreach ($p in $procs) { try { Stop-Process -Id $p.Id -Force -ErrorAction Stop } catch {} }
Write-Output "CAPTURE-STOP"
Get-ChildItem $OutDir -Filter "$Phase*" | ForEach-Object { Write-Output ("ARTIFACT {0} {1}" -f $_.Length, $_.Name) }
