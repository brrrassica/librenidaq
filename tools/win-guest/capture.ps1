# Phase 1 evidence capture: run USBPcapCMD on every \\.\USBPcapN device while a
# daqmx_driver.py phase executes. No Npcap/tshark needed on the guest.
# Analysis happens on the Linux host with tshark.
#
# Usage: powershell -ExecutionPolicy Bypass -File capture.ps1 -Phase <name>
param(
    [string]$Phase = "all",
    [string]$OutDir = "C:\Users\sales\captures"
)
$ErrorActionPreference = "Continue"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$upc = 'C:\Program Files\USBPcap\USBPcapCMD.exe'
$driver = Join-Path $PSScriptRoot 'daqmx_driver.py'

# Discover active USBPcap capture devices (filter attaches at boot).
$ifaces = @()
for ($n = 0; $n -lt 16; $n++) {
    $dev = "\\.\USBPcap$n"
    if (Test-Path -LiteralPath $dev) { $ifaces += $n }
}
if ($ifaces.Count -eq 0) { Write-Output "NO-USBPCAP-IFACES"; exit 2 }
Write-Output ("USBPCAP-IFACES: " + ($ifaces -join ","))

$procs = @()
foreach ($n in $ifaces) {
    $out = Join-Path $OutDir ("{0}_usbpcap{1}.pcap" -f $Phase, $n)
    $arg = "-d \\.\USBPcap$n -o `"$out`" -s 65535"
    $p = Start-Process -FilePath $upc -ArgumentList $arg -PassThru -WindowStyle Hidden
    $procs += $p
    Write-Output ("CAPTURE-START usbpcap{0} pid={1} -> {2}" -f $n, $p.Id, $out)
}
Start-Sleep 2

$logFile = Join-Path $OutDir ("{0}_driver.log" -f $Phase)
& python $driver $Phase 2>&1 | Tee-Object -FilePath $logFile
Write-Output "DRIVER-DONE"

Start-Sleep 3
foreach ($p in $procs) { try { Stop-Process -Id $p.Id -Force -ErrorAction Stop } catch {} }
Start-Sleep 1
Write-Output "CAPTURE-STOP"
Get-ChildItem $OutDir -Filter "$Phase*" | ForEach-Object { Write-Output ("ARTIFACT {0} {1}" -f $_.Length, $_.Name) }
