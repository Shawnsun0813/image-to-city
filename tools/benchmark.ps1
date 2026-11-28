[CmdletBinding()]
param([switch]$Editor, [switch]$Market, [switch]$Capture, [string]$OutputDir)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
if (!$OutputDir) { $OutputDir = Join-Path $root ('verification/visible-' + (Get-Date -Format 'yyyyMMdd-HHmmss')) }
$OutputDir = [IO.Path]::GetFullPath($OutputDir)
[void][IO.Directory]::CreateDirectory($OutputDir)
$exe = Join-Path $root '.local/market-build/Harbor.exe'
$prefix = @()
if ($Editor) {
    $exe = Join-Path $root '.local/godot/Godot_v4.5.1-stable_win64.exe'
    $prefix = @('--path',$root)
}
if (!(Test-Path -LiteralPath $exe)) { throw "Executable missing: $exe" }
$save = "$OutputDir/bench-save.json"
if ((Test-Path -LiteralPath $save) -and !$Capture) { throw "Choose a new benchmark folder: $OutputDir" }
& "$PSScriptRoot/baseline.ps1" -OutputPath "$OutputDir/start-memory.json"
$cases = @('outbound','return')
if ($Market) { $cases = @('market') }
if ($Capture) { $cases = @('capture') }
foreach ($mode in $cases) {
    $log = "$OutputDir/$mode.log"
    $cli = @($prefix) + @('--windowed','--resolution','1280x720','--log-file',$log,'--',"--report-dir=$OutputDir","--save=$save")
    if ($Capture) { $cli += '--capture' } else { $cli += "--test=$mode" }
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $exe
    $info.WorkingDirectory = $root
    $info.UseShellExecute = $false
    $info.Arguments = ($cli | ForEach-Object { '"' + $_ + '"' }) -join ' '
    $started = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
    $proc = [Diagnostics.Process]::Start($info)
    $pidOfGame = $proc.Id
    $peak = 0L
    $timer = [Diagnostics.Stopwatch]::StartNew()
    try {
        while (!$proc.WaitForExit(60)) {
            $proc.Refresh()
            if (!$proc.HasExited) { $peak = [Math]::Max($peak, $proc.PeakWorkingSet64) }
            if ($timer.Elapsed.TotalMinutes -gt 7) { $proc.Kill(); throw "Timed out: $mode" }
        }
        $code = $proc.ExitCode
    } finally { $proc.Dispose() }
    $file = "$OutputDir/$mode.json"
    if (!(Test-Path -LiteralPath $file)) { throw "Missing $file (exit $code), see $log" }
    $run = Get-Content -LiteralPath $file -Raw -Encoding UTF8 | ConvertFrom-Json
    $ready = Select-String -Path $log -Pattern 'HARBOR_READY_UNIX_MS=(\d+)' | Select-Object -First 1
    $latency = if ($ready) { [long]$ready.Matches[0].Groups[1].Value - $started }
    $result = [ordered]@{
        executable = $exe; pid = $pidOfGame; mode = $mode; exit_code = $code
        process_launch_to_operable_ms = $latency; peak_process_working_set_bytes = $peak
        runtime = $run.performance; status = $run.status
    }
    [IO.File]::WriteAllText("$OutputDir/$mode-process.json", ($result | ConvertTo-Json -Depth 8))
    if ($code -ne 0 -or $run.status -ne 'passed') { throw "$mode failed. See $file" }
    Write-Output "$mode passed: $file"
}
