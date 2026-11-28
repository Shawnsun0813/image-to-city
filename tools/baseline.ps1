param([string]$OutputPath)
$ErrorActionPreference = 'Stop'
if (!$OutputPath) { $OutputPath = Join-Path (Split-Path $PSScriptRoot -Parent) ('verification/baseline-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.json') }
if (!('HarborMemory' -as [type])) {
    Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class HarborMemory {
    [StructLayout(LayoutKind.Sequential)]
    public class Status {
        public uint length=64, load;
        public ulong total, available, pageTotal, pageAvailable, virtualTotal, virtualAvailable, extended;
    }
    [DllImport("kernel32.dll")] public static extern bool GlobalMemoryStatusEx([In, Out] Status value);
    [DllImport("kernel32.dll")] public static extern ulong GetTickCount64();
}
'@
}
$m = New-Object 'HarborMemory+Status'
if (![HarborMemory]::GlobalMemoryStatusEx($m)) { throw 'GlobalMemoryStatusEx failed' }
$gpu = Get-ItemProperty 'HKLM:/SYSTEM/CurrentControlSet/Control/Class/{4d36e968-e325-11ce-bfc1-08002be10318}/*' -ErrorAction SilentlyContinue |
    Where-Object DriverDesc | Select-Object DriverDesc,'HardwareInformation.qwMemorySize'
$sample = [ordered]@{
    observed_at = [DateTimeOffset]::Now.ToString('o')
    computer = $env:COMPUTERNAME
    windows = [Environment]::OSVersion.VersionString
    uptime_minutes = [Math]::Round([HarborMemory]::GetTickCount64() / 60000, 1)
    memory_load_percent = $m.load
    physical_total_bytes = $m.total
    available_bytes = $m.available
    gpu = @($gpu)
}
$sample.boot_estimate = [DateTimeOffset]::Now.AddMinutes(-$sample.uptime_minutes).ToString('o')
$sample.within_first_15_minutes_of_boot = $sample.uptime_minutes -le 15
[void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($OutputPath)))
$json = $sample | ConvertTo-Json -Depth 4
[IO.File]::WriteAllText([IO.Path]::GetFullPath($OutputPath), $json)
$json
Write-Host "Saved $OutputPath"
