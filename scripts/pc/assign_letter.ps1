param(
    [string]$OutDir = (Join-Path $env:USERPROFILE 'Desktop\FPGA')
)
if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Force -Path $OutDir | Out-Null }
Start-Transcript -Path (Join-Path $OutDir 'assign_out.txt') -Force | Out-Null
$ErrorActionPreference = 'Continue'
Write-Output "== partitions =="
Get-Partition -DiskNumber 1 | Select-Object PartitionNumber,DriveLetter,Offset,Size,Type | Format-Table -AutoSize
$p = Get-Partition -DiskNumber 1 -PartitionNumber 1
if (-not $p.DriveLetter) {
  try {
    Add-PartitionAccessPath -DiskNumber 1 -PartitionNumber 1 -AssignDriveLetter -ErrorAction Stop
    Write-Output "assigned ok"
  } catch { Write-Output "assign fail: $($_.Exception.Message)" }
  Start-Sleep 2
}
$p2 = Get-Partition -DiskNumber 1 -PartitionNumber 1
Write-Output "letter now: $($p2.DriveLetter)"
if ($p2.DriveLetter) {
  $dl = "$($p2.DriveLetter):"
  Get-ChildItem "$dl\" -Force | Select-Object Name,Length | Format-Table -AutoSize
}
Write-Output "== disk1 =="
Get-Disk 1 | Select-Object Number,IsReadOnly,IsOffline | Format-List
Stop-Transcript | Out-Null

