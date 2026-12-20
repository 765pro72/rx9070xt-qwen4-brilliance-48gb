#Requires -Version 5.1
param(
    [switch]$ApplyCommonNow,
    [switch]$Once,
    [int]$ThresholdMiB = 150,
    [int]$IntervalSec = 30
)

$ErrorActionPreference = 'SilentlyContinue'

# 1. Detect Intel / integrated GPU before touching registry
$gpus = Get-CimInstance Win32_VideoController
$igpu = $gpus | Where-Object { $_.Name -match 'Intel|UHD|Iris|Radeon\(TM\) Graphics' } | Select-Object -First 1
if (-not $igpu) {
    Write-Host "[IGPU-GUARD] No Intel/integrated GPU detected on this system. Exiting safely without modifying registry."
    exit 0
}
$igpuHasDisplay = [bool]($igpu.CurrentHorizontalResolution -gt 0)
Write-Host "[IGPU-GUARD] Detected iGPU: $($igpu.Name) (hasDisplay=$igpuHasDisplay)"

$regPath = 'HKCU:\Software\Microsoft\DirectX\UserGpuPreferences'
if (!(Test-Path $regPath)) {
    $null = New-Item -Path $regPath -Force
}

function Show-BalloonToast([string]$title, [string]$text) {
    try {
        Add-Type -AssemblyName System.Windows.Forms | Out-Null
        $n = New-Object System.Windows.Forms.NotifyIcon
        $n.Icon = [System.Drawing.SystemIcons]::Information
        $n.Visible = $true
        $n.ShowBalloonTip(5000, $title, $text, [System.Windows.Forms.ToolTipIcon]::Info)
        Start-Sleep -Milliseconds 300
        $n.Dispose()
    } catch {}
}

function Set-IgpuPref([string]$exePath, [string]$procName) {
    if ([string]::IsNullOrWhiteSpace($exePath) -or !(Test-Path -LiteralPath $exePath)) { return $false }
    $cur = (Get-ItemProperty -Path $regPath -Name $exePath -ErrorAction SilentlyContinue).$exePath
    if ($cur -eq 'GpuPreference=1;') { return $false }
    Set-ItemProperty -Path $regPath -Name $exePath -Value 'GpuPreference=1;' -Type String
    Write-Host "[IGPU-GUARD] Locked to iGPU (GpuPreference=1;): $exePath"
    Show-BalloonToast "IGPU-GUARD: Locked $procName to iGPU" "Restart $procName to free RX 9070 XT VRAM."
    return $true
}

if ($ApplyCommonNow) {
    $commonNames = @('msedge','Code','Antigravity','WeChat','QQ','AweSun','PotPlayerMini64','mpv','DeskBox','msedgewebview2')
    foreach ($cn in $commonNames) {
        Get-Process -Name $cn -ErrorAction SilentlyContinue | ForEach-Object {
            if ($_.Path) { $null = Set-IgpuPref $_.Path $_.ProcessName }
        }
    }
}

# Keep DSH NEXT and Windows IME/shell on RX 9070 XT native rendering to avoid typing/shell lag.
# Antigravity is offloaded to UHD 770 iGPU (frees ~1 GiB VRAM); Chrome is allowed on UHD 770.
$whitelistNames = @('radiance','radiance-patched','BrillianceDashboard','llama-server','DSH NEXT','dwm','csrss','winlogon','TextInputHost','explorer','StartMenuExperienceHost','ShellExperienceHost','ShellHost','SearchHost','SystemSettings','ApplicationFrameHost','steam','steamwebhelper','comfyui','IDMan','RadeonSoftware','AMDRSSrcExt','AMDRSServ','cmd','powershell','pwsh','conhost','WindowsTerminal','DMMGamePlayer','JianyingPro','Photoshop','Adobe Premiere Pro','Magpie')

function Test-Whitelisted([string]$name, [string]$exePath) {
    # 283 local preview only. Keep other Electron apps under the normal policy.
    if ($exePath -ieq 'G:\sc\node_modules\electron\dist\electron.exe') { return $true }
    # In single-cable mode (display plugged into RX 9070 XT), let user Chrome stay on Windows default
    # so it renders natively on RX 9070 XT without starving UHD 770 or dwm PCIe bandwidth; once a display
    # is plugged into the iGPU, Chrome will automatically move to UHD 770. Keep Playwright headless locked.
    if (-not $igpuHasDisplay -and $name -ieq 'chrome' -and $exePath -notmatch 'ms-playwright') { return $true }
    if ($whitelistNames -contains $name) { return $true }
    if ($exePath -match '\\steamapps\\|\\Games\\|^E:\\Brilliance\\|^E:\\Hy-MT3\\|^E:\\ComfyUI\\|gta6|dmm|epic|adobe|jianying|magpie|futuremark') { return $true }
    return $false
}

while ($true) {
    $c = (Get-Counter '\GPU Process Memory(*)\Dedicated Usage').CounterSamples | Where-Object { $_.CookedValue -gt 0 }
    $byPid = @{}
    foreach ($s in $c) {
        if ($s.InstanceName -match 'pid_(\d+)_') {
            $p = [int]$matches[1]
            $byPid[$p] = $byPid[$p] + $s.CookedValue
        }
    }
    foreach ($kv in $byPid.GetEnumerator()) {
        $mib = $kv.Value / 1MB
        if ($mib -le $ThresholdMiB) { continue }
        $pr = Get-Process -Id $kv.Key -ErrorAction SilentlyContinue
        if (-not $pr -or -not $pr.Path) { continue }
        if (Test-Whitelisted $pr.ProcessName $pr.Path) { continue }
        $null = Set-IgpuPref $pr.Path $pr.ProcessName
    }
    if ($Once) { break }
    Start-Sleep -Seconds $IntervalSec
}
