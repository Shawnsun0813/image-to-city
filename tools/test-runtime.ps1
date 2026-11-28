[CmdletBinding()]
param(
    [string] $Godot,
    [string] $Generated = 'res://waterfront',
    [string] $Regenerated,
    [string] $ReportDir,
    [switch] $Expanded
)
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
if (-not $Godot) {
    $portable = Get-ChildItem -LiteralPath (Join-Path $project '.local/godot') -Filter '*_console.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($portable) { $Godot = $portable.FullName } else { $Godot = (Get-Command godot).Source }
}
if (-not $ReportDir) {
    $ReportDir = Join-Path $project ('reports/physics-' + (Get-Date -Format yyyyMMdd-HHmmss-fff))
}
$ReportDir = [IO.Path]::GetFullPath($ReportDir)
New-Item -ItemType Directory -Force -Path $ReportDir | Out-Null
$testSave = Join-Path $ReportDir 'route-save.json'
if (Test-Path -LiteralPath $testSave) { throw "Suite requires a fresh route save. Choose a new ReportDir." }
$caseRoot = 'res://.local/runtime-fixtures/' + [Guid]::NewGuid().ToString('N')

function New-Variant([string] $Label, [string] $Option) {
    $target = "$caseRoot/$Label"
    & $Godot --headless --path $project --log-file (Join-Path $ReportDir "generate-$Label.log") --script res://tools/generate.gd -- "--output=$target" $Option | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "Generation failed for $Label" }
    return $target
}

function Invoke-Route([string] $Mode, [string] $RegionDir, [string] $Fault = '') {
    $caseDir = if ($Fault) { Join-Path $ReportDir ('negative-' + $Fault) } else { $ReportDir }
    New-Item -ItemType Directory -Path $caseDir -Force | Out-Null
    $caseSave = if ($Fault) { Join-Path $caseDir 'negative-save.json' } else { $testSave }
    $engineArgs = @('--headless', '--fixed-fps', '60', '--path', $project, '--log-file', (Join-Path $caseDir ($Mode + '.log')), '--', "--test=$Mode", "--generated=$RegionDir", "--save=$caseSave", "--report-dir=$caseDir")
    & $Godot @engineArgs
    $code = $LASTEXITCODE
    $resultFile = Join-Path $caseDir ($Mode + '.json')
    if (-not (Test-Path -LiteralPath $resultFile)) { throw "Missing report after $Mode $Fault (exit $code)." }
    $result = Get-Content -LiteralPath $resultFile -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($Fault) {
        $raw = Get-Content -LiteralPath $resultFile -Raw
        $expected = if ($Fault -eq 'duplicate') { 'Duplicate/empty object_id' } else { 'Reachable prompt city.market.slip|Unreachable operation position city.market.slip' }
        if ($code -eq 0 -or $result.status -ne 'failed' -or $raw -notmatch $expected) { throw "Fault did not produce expected failure: $Fault" }
    } elseif ($code -ne 0 -or $result.status -ne 'passed') { throw "Test failed: $Mode, see $resultFile" }
}
Invoke-Route 'outbound' $Generated
Invoke-Route 'return' $Generated
if (-not $Regenerated) { $Regenerated = New-Variant 'moved-street' '--move-street' }
Invoke-Route 'regenerated' $Regenerated
Invoke-Route 'outbound' (New-Variant 'duplicate' '--duplicate-id') 'duplicate'
Invoke-Route 'outbound' (New-Variant 'railing' '--block-operate') 'railing'
if ($Expanded) {
    $expandedCity = New-Variant 'four-districts' '--expand'
    Invoke-Route 'expansion' $expandedCity
    Invoke-Route 'expansion-resume' $expandedCity
}
Write-Output "Physics reports: $ReportDir"
