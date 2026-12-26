param(
    [string]$OutDir = (Join-Path $env:USERPROFILE 'Desktop\FPGA')
)
if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Force -Path $OutDir | Out-Null }
Start-Transcript -Path (Join-Path $OutDir 'fat_read_out.txt') -Force | Out-Null
$ErrorActionPreference = 'Continue'
$p = Get-Partition -DiskNumber 1 -PartitionNumber 1
if (-not $p.DriveLetter) {
  try { Add-PartitionAccessPath -DiskNumber 1 -PartitionNumber 1 -AssignDriveLetter -ErrorAction Stop; Start-Sleep 2 } catch { Write-Output "assign fail: $($_.Exception.Message)" }
}
$p2 = Get-Partition -DiskNumber 1 -PartitionNumber 1
Write-Output "letter=$($p2.DriveLetter)"
if ($p2.DriveLetter) {
  $dl = "$($p2.DriveLetter):"
  Write-Output "=== BOOT contents ==="
  Get-ChildItem "$dl\" -Force | Select-Object Name,Length,LastWriteTime | Format-Table -AutoSize
  if (Test-Path "$dl\myinit.log") {
    Write-Output "=== myinit.log ==="
    Get-Content "$dl\myinit.log" | ForEach-Object { Write-Output $_ }
  } else { Write-Output "=== myinit.log NOT FOUND ===" }
}
Stop-Transcript | Out-Null

