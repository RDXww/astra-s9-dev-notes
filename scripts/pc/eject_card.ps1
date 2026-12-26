# dismount the SD card volume so it can be pulled safely
param(
    [string]$OutDir = (Join-Path $env:USERPROFILE 'Desktop\FPGA')
)
if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Force -Path $OutDir | Out-Null }
$ErrorActionPreference = 'Continue'
$out = Join-Path $OutDir 'eject_card.txt'
$L = @()
$L += 'time: ' + (Get-Date).ToString('HH:mm:ss')

$boot = Get-Volume | Where-Object { $_.FileSystemLabel -eq 'BOOT' }
if ($boot) {
  $dl = $boot.DriveLetter + ':'
  $L += 'BOOT volume at ' + $dl + ' -> dismounting'
  $r = & mountvol $dl /P 2>&1
  $L += ('mountvol /P -> ' + ($r -join ' | '))
} else {
  $L += 'no BOOT volume found (already dismounted?)'
}

Start-Sleep -Seconds 3
Update-HostStorageCache
Start-Sleep -Seconds 2
$L += '--- volumes after ---'
$L += (Get-Volume | Where-Object { $_.DriveLetter } |
  Select-Object DriveLetter, FileSystemLabel, FileSystem,
    @{n='GB';e={[math]::Round($_.Size/1GB,2)}} | Format-Table -AutoSize | Out-String)
$L += '--- disks ---'
$L += (Get-Disk | Select-Object Number, FriendlyName,
  @{n='GB';e={[math]::Round($_.Size/1GB,2)}}, IsOffline |
  Format-Table -AutoSize | Out-String)
$L += 'SAFE TO REMOVE the card now.'
$L | Set-Content -LiteralPath $out -Encoding UTF8
Write-Host 'done'

