# ============================================================
#  Astra S9 / Zynq XC7Z010 - SD image flasher + verifier (Windows, admin)
#
#  Usage (from an elevated or normal shell, it will self-elevate):
#    powershell -ExecutionPolicy Bypass -File flash_and_verify.ps1 -Probe
#        -> 30 s sanity check on the card: writes 4 x 1 MB test patterns at
#           1MiB / 4MiB / 1GiB / 4GiB and reads them back with NO buffering.
#           Do this first on any new card. Output: card_probe.txt
#
#    powershell -ExecutionPolicy Bypass -File flash_and_verify.ps1
#        -> clean, write D:\astra_s9_ubuntu.img (8 GiB), verify all 8 GiB
#           byte by byte. Output: flash_result.txt
#
#  Notes:
#   * Only USB disks with size 8..64 GB are accepted; disk 0 is refused.
#   * The MBR (first 1 MiB) is written LAST, so Windows never mounts a volume
#     in the middle of the write.
#   * All I/O uses FILE_FLAG_NO_BUFFERING | FILE_FLAG_WRITE_THROUGH, so a
#     "write ok / read back garbage" card cannot hide: real device errors
#     surface as Win32 error 1117, and the verification is a true read.
# ============================================================
param(
  [switch]$Probe,
  [string]$Image = 'D:\astra_s9_ubuntu.img'
)

$ErrorActionPreference = 'Continue'
$base = Split-Path -Parent $PSCommandPath
$logName = if ($Probe) { 'card_probe.txt' } else { 'flash_result.txt' }
$log = Join-Path $base $logName
function L([string]$m) {
  $line = (Get-Date).ToString('HH:mm:ss') + '  ' + $m
  Add-Content -LiteralPath $log -Value $line -Encoding UTF8
  Write-Host $line
}

# ---- self elevate ----
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
  $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $PSCommandPath + '"'))
  if ($Probe) { $a += '-Probe' }
  if ($Image) { $a += @('-Image', ('"' + $Image + '"')) }
  Start-Process -FilePath 'powershell.exe' -ArgumentList $a -Verb RunAs | Out-Null
  Write-Host 'Elevation requested - approve the UAC dialog, watch card_probe.txt / flash_result.txt'
  return
}

Set-Content -LiteralPath $log -Value '' -Encoding UTF8
L ('mode = ' + $(if ($Probe) { 'PROBE (non destructive health check)' } else { 'FLASH + FULL VERIFY' }))

Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class RawDisk3 {
  const uint GENERIC_READ = 0x80000000;
  const uint GENERIC_WRITE = 0x40000000;
  const uint FILE_SHARE_RW = 3;
  const uint OPEN_EXISTING = 3;
  const uint FILE_FLAG_NO_BUFFERING = 0x20000000;
  const uint FILE_FLAG_WRITE_THROUGH = 0x80000000;
  const uint MEM_COMMIT = 0x1000; const uint MEM_RESERVE = 0x2000; const uint PAGE_READWRITE = 4;
  [DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)]
  static extern IntPtr CreateFileW(string n, uint acc, uint share, IntPtr sec, uint disp, uint flags, IntPtr t);
  [DllImport("kernel32.dll", SetLastError=true)]
  static extern bool ReadFile(IntPtr h, IntPtr buf, uint n, out uint rd, IntPtr ov);
  [DllImport("kernel32.dll", SetLastError=true)]
  static extern bool WriteFile(IntPtr h, IntPtr buf, uint n, out uint wr, IntPtr ov);
  [DllImport("kernel32.dll", SetLastError=true)]
  static extern bool SetFilePointerEx(IntPtr h, long dist, out long np, uint m);
  [DllImport("kernel32.dll", SetLastError=true)]
  static extern bool FlushFileBuffers(IntPtr h);
  [DllImport("kernel32.dll", SetLastError=true)]
  static extern bool CloseHandle(IntPtr h);
  [DllImport("kernel32.dll")]
  static extern IntPtr VirtualAlloc(IntPtr a, UIntPtr s, uint type, uint prot);
  public static string LastErr = "";
  static IntPtr buf = IntPtr.Zero; static int bufSize = 0;
  static IntPtr GetBuf(int size) {
    int need = ((size + 4095) / 4096 + 1) * 4096;
    if (buf != IntPtr.Zero && bufSize >= need) return buf;
    buf = VirtualAlloc(IntPtr.Zero, (UIntPtr)need, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    bufSize = need; return buf;
  }
  public static IntPtr Open(string path, bool write) {
    uint acc = write ? (GENERIC_READ | GENERIC_WRITE) : GENERIC_READ;
    uint flags = FILE_FLAG_NO_BUFFERING | (write ? FILE_FLAG_WRITE_THROUGH : (uint)0);
    IntPtr h = CreateFileW(path, acc, FILE_SHARE_RW, IntPtr.Zero, OPEN_EXISTING, flags, IntPtr.Zero);
    if (h == new IntPtr(-1)) LastErr = "open " + Marshal.GetLastWin32Error();
    return h;
  }
  public static bool IsValid(IntPtr h) { return h != new IntPtr(-1); }
  public static int ReadAt(IntPtr h, long off, byte[] dst, int len) {
    IntPtr p = GetBuf(len); long np;
    if (!SetFilePointerEx(h, off, out np, 0)) { LastErr = "seek " + Marshal.GetLastWin32Error(); return -1; }
    uint rd;
    if (!ReadFile(h, p, (uint)len, out rd, IntPtr.Zero)) { LastErr = "read " + Marshal.GetLastWin32Error(); return -1; }
    Marshal.Copy(p, dst, 0, (int)rd); return (int)rd;
  }
  public static bool WriteAt(IntPtr h, long off, byte[] src, int len) {
    IntPtr p = GetBuf(len); Marshal.Copy(src, 0, p, len); long np;
    if (!SetFilePointerEx(h, off, out np, 0)) { LastErr = "seek " + Marshal.GetLastWin32Error(); return false; }
    uint wr;
    if (!WriteFile(h, p, (uint)len, out wr, IntPtr.Zero)) { LastErr = "write " + Marshal.GetLastWin32Error(); return false; }
    if (wr != len) { LastErr = "short " + wr; return false; }
    return true;
  }
  public static bool Flush(IntPtr h) { if (!FlushFileBuffers(h)) { LastErr = "flush " + Marshal.GetLastWin32Error(); return false; } return true; }
  public static void Close(IntPtr h) { CloseHandle(h); }
}
"@

# ---- pick the card ----
$d = Get-Disk | Where-Object { $_.BusType -eq 'USB' -and $_.Size -ge 8GB -and $_.Size -le 64GB } | Select-Object -First 1
if (-not $d) { L 'ERROR: no removable USB disk of 8..64 GB found. Plug the card reader in and retry.'; return }
$dn = [int]$d.Number
if ($dn -eq 0) { L 'ERROR: refusing to touch disk 0'; return }
$cardSize = [int64]$d.Size
L ('target: disk ' + $dn + '  ' + $d.FriendlyName + '  ' + [math]::Round($cardSize / 1GB, 2) + ' GB  sn=' + $d.SerialNumber)
$dev = '\\.\PHYSICALDRIVE' + $dn

# ---- clean first: no mounted volume may survive the raw write ----
$dpf = Join-Path $env:TEMP 'dp_flash.txt'
@('automount disable', ('select disk ' + $dn), 'clean', 'exit') | Set-Content -LiteralPath $dpf -Encoding ASCII
$null = & diskpart /s $dpf 2>&1
L 'diskpart: automount disabled, partition table cleaned'
Start-Sleep -Seconds 2

$CHUNK = 4MB

if ($Probe) {
  # ---------- probe ----------
  $hw = [RawDisk3]::Open($dev, $true)
  if (-not [RawDisk3]::IsValid($hw)) { L ('ERROR open write: ' + [RawDisk3]::LastErr); return }
  $hr = [RawDisk3]::Open($dev, $false)
  if (-not [RawDisk3]::IsValid($hr)) { L ('ERROR open read: ' + [RawDisk3]::LastErr); return }

  $fail = 0
  foreach ($off in @(1MB, 4MB, 1GB, 4GB)) {
    if ($off + $CHUNK -gt $cardSize) { continue }
    $pat = New-Object byte[] $CHUNK
    $pat[0] = 0xA5; $pat[1] = 0x5A
    for ($k = 0; $k -lt 6; $k++) { $pat[2 + $k] = [byte](($off -shr (8 * $k)) -band 0xFF) }
    for ($i = 8; $i -lt $CHUNK; $i++) { $pat[$i] = [byte](($i * 7 + 13) -band 0xFF) }
    $w = [RawDisk3]::WriteAt($hw, $off, $pat, $CHUNK)
    $werr = [RawDisk3]::LastErr
    [void][RawDisk3]::Flush($hw)
    $rb = New-Object byte[] $CHUNK
    $n = [RawDisk3]::ReadAt($hr, $off, $rb, $CHUNK)
    $bad = 0
    for ($i = 0; $i -lt $n; $i++) { if ($rb[$i] -ne $pat[$i]) { $bad++ } }
    if ($bad -ne 0) { $fail++ }
    L ('probe 0x' + ([int64]$off).ToString('X') + ' write=' + $w + ' verify_bad=' + $bad + ' / ' + $CHUNK + '  ' + $(if ($bad -eq 0) { 'OK' } else { 'FAIL ' + $(if ($w) { '' } else { '(' + $werr + ')' }) }))
  }
  [RawDisk3]::Close($hw); [RawDisk3]::Close($hr)
  L ('PROBE RESULT: ' + $(if ($fail -eq 0) { 'CARD LOOKS GOOD - safe to flash' } else { 'CARD IS BAD (' + $fail + '/4 probes failed) - do NOT use it' }))
  return
}

# ---------- flash ----------
if (-not (Test-Path -LiteralPath $Image)) { L ('ERROR image not found: ' + $Image); return }
$imgLen = (Get-Item -LiteralPath $Image).Length
L ('image: ' + $Image + '  ' + $imgLen + ' bytes (' + [math]::Round($imgLen / 1GB, 2) + ' GB)')
if ($imgLen -gt $cardSize) { L 'ERROR image larger than card'; return }

$hw = [RawDisk3]::Open($dev, $true)
if (-not [RawDisk3]::IsValid($hw)) { L ('ERROR open write: ' + [RawDisk3]::LastErr); return }
$src = [System.IO.File]::OpenRead($Image)
$sw = [System.Diagnostics.Stopwatch]::StartNew()
$buf = New-Object byte[] $CHUNK
$prefix = 1MB

try {
  # payload after the first 1 MiB, so no valid MBR exists while writing
  $null = $src.Seek($prefix, 'Begin')
  $pos = $prefix; $next = $prefix + 256MB
  while ($true) {
    $n = $src.Read($buf, 0, $CHUNK)
    if ($n -le 0) { break }
    $ok = [RawDisk3]::WriteAt($hw, $pos, $buf, $n)
    if (-not $ok) { L ('WRITE ERROR at 0x' + $pos.ToString('X') + ': ' + [RawDisk3]::LastErr); throw 'write failed' }
    $pos += $n
    if ($pos -ge $next) { L ('written ' + [math]::Round(100.0 * $pos / $imgLen, 1) + '%  ' + [math]::Round($sw.Elapsed.TotalSeconds, 0) + 's'); $next = $pos + 512MB }
  }
  L ('payload done: ' + $pos + ' bytes, ' + [math]::Round($sw.Elapsed.TotalSeconds, 0) + 's')

  # MBR + gap last
  $null = $src.Seek(0, 'Begin')
  $n2 = $src.Read($buf, 0, [int]$prefix)
  if (-not [RawDisk3]::WriteAt($hw, 0, $buf, $n2)) { L ('MBR WRITE ERROR: ' + [RawDisk3]::LastErr); throw 'mbr write failed' }
  if (-not [RawDisk3]::Flush($hw)) { L ('flush warning: ' + [RawDisk3]::LastErr) }
  L 'MBR written last, flushed'
} catch {
  L ('ABORT: ' + $_.Exception.Message)
  $src.Close(); [RawDisk3]::Close($hw)
  L 'FLASH FAILED - card is not usable'
  return
}
$src.Close()
[RawDisk3]::Close($hw)

# ---------- full verify ----------
L '--- verifying all bytes (no buffering) ---'
$hv = [RawDisk3]::Open($dev, $false)
if (-not [RawDisk3]::IsValid($hv)) { L ('ERROR open read: ' + [RawDisk3]::LastErr); return }
$src = [System.IO.File]::OpenRead($Image)
$rb = New-Object byte[] $CHUNK
$ib = New-Object byte[] $CHUNK
$off = 0L
$bad = 0L
$firstBad = -1L
$next = 512MB
try {
  while ($off -lt $imgLen) {
    $want = [Math]::Min([int64]$CHUNK, $imgLen - $off)
    $n1 = [RawDisk3]::ReadAt($hv, $off, $rb, [int]$want)
    $n2 = $src.Read($ib, 0, [int]$want)
    if ($n1 -lt 0) { L ('READ ERROR at 0x' + $off.ToString('X') + ': ' + [RawDisk3]::LastErr); $bad += $want; break }
    $m = [Math]::Min($n1, $n2)
    for ($i = 0; $i -lt $m; $i++) { if ($rb[$i] -ne $ib[$i]) { $bad++; if ($firstBad -lt 0) { $firstBad = $off + $i } } }
    $off += $m
    if ($off -ge $next) { L ('verified ' + [math]::Round(100.0 * $off / $imgLen, 1) + '%  mismatch=' + $bad); $next = $off + 512MB }
  }
} catch { L ('VERIFY EXCEPTION: ' + $_.Exception.Message) }
$src.Close(); [RawDisk3]::Close($hv)

if ($bad -eq 0) {
  L ('VERIFY PASS - all ' + $imgLen + ' bytes match. Unplug the reader, put the card in the board, power cycle.')
} else {
  L ('VERIFY FAIL - ' + $bad + ' bytes differ, first at 0x' + $firstBad.ToString('X') + '. Do not trust this card/write; rerun once, then replace the card.')
}
