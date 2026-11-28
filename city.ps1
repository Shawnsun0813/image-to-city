[CmdletBinding()]
param(
    [ValidateSet('plan','whitebox','review','generate','play','market','edit','export','benchmark','baseline')][string]$Action = 'market',
    [ValidatePattern('^(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]+$')][string]$Output = 'waterfront',
    [switch]$Sample,
    [switch]$Expand,
    [switch]$NoPlay
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$engine = Join-Path $root '.local/godot/Godot_v4.5.1-stable_win64_console.exe'
$gui = $engine.Replace('_console.exe','.exe')
$report = Join-Path $root 'verification'
[void][IO.Directory]::CreateDirectory($report)
function Require-Engine {
    if (!(Test-Path -LiteralPath $engine)) { throw 'Run .\tools\prepare.ps1 to prepare Godot 4.5.1.' }
}
function Initialize-ArtImport {
    $grain = Get-ChildItem -LiteralPath "$root/.godot/imported" -Filter 'market_grain.png-*.ctex' -ErrorAction SilentlyContinue | Select-Object -First 1
    if (!$grain) { Invoke-Engine @('--headless','--path',$root,'--log-file',"$report/texture-import.log",'--import') }
}
function Invoke-Engine([string[]]$EngineArgs) {
    & $engine @EngineArgs
    if ($LASTEXITCODE -ne 0) { throw "Godot exited with $LASTEXITCODE" }
}
function Invoke-Masterplan {
    # Stage 2: compile and check config/masterplan.json, draw plan/sections/camera overlay.
    $python = Get-Command python -ErrorAction SilentlyContinue
    if (!$python) { throw 'Python not found: the master plan cannot be compiled, so plan/generate stop here instead of reusing an old report.' }
    & $python.Source "$root/tools/masterplan.py"
    if ($LASTEXITCODE -ne 0) { throw 'Master plan has errors: see reports/masterplan/index.html' }
}
Push-Location -LiteralPath $root
try {
    switch ($Action) {
        'baseline' { & "$root/tools/baseline.ps1"; break }
        'plan' {
            Invoke-Masterplan
            & "$root/tools/update_references.ps1"
            Start-Process "$root/reports/masterplan/index.html"
            break
        }
        'whitebox' {
            # Stage 3 V1: masterplan → Godot whitebox → walk test → open the game at the painting camera.
            Require-Engine
            Invoke-Masterplan
            & "$root/tools/update_references.ps1"
            $wb = Join-Path $report 'whitebox'
            [void][IO.Directory]::CreateDirectory($wb)
            Invoke-Engine @('--headless','--path','.','--log-file',"$wb/import.log",'--import')   # new facade/texture files
            Invoke-Engine @('--headless','--path','.','--log-file',"$wb/generate.log",'--script','res://tools/whitebox.gd')
            & $engine --headless --path . --quit-after 400000 --log-file "$wb/walk.log" res://whitebox.tscn -- "--walktest=$wb/walk.json"
            if ($LASTEXITCODE -ne 0) { Write-Warning "Walk test found problems: see $wb/walk.json" }
            # same-camera captures (painting size) + per-object pedestrian shots, then the review desk
            & $gui --path . --quit-after 20000 --resolution 1536x1024 --log-file "$wb/capture.log" res://whitebox.tscn -- "--capture=$wb/v1" | Out-Null
            & (Get-Command python).Source "$root/tools/review_desk.py"
            if (!$NoPlay) { & $gui --path . --log-file "$wb/play.log" res://whitebox.tscn }
            break
        }
        'review' {
            & (Get-Command python).Source "$root/tools/review_desk.py"
            Start-Process "$root/reports/review/index.html"
            break
        }
        'generate' {
            Require-Engine
            Initialize-ArtImport
            Invoke-Masterplan
            & "$root/tools/update_references.ps1"
            $generatorArgs = @('--headless','--path','.','--log-file',"$report/generation.log",'--script','res://tools/generate.gd','--',"--output=res://$Output")
            if ($Expand -or (!$Sample -and (Test-Path "$root/config/rules-release.json"))) { $generatorArgs += '--expand' }
            Invoke-Engine $generatorArgs
            break
        }
        'market' {
            Require-Engine
            Initialize-ArtImport
            & $gui --path . --log-file "$report/market-play.log" -- "--generated=res://$Output" --market-entry
            break
        }
        'play' {
            Require-Engine
            Initialize-ArtImport
            if (!(Test-Path "$root/$Output/common.tscn")) { throw 'Generate the city first.' }
            & $gui --path . --log-file "$report/play.log" -- "--generated=res://$Output" --city-save
            break
        }
        'edit' {
            Require-Engine
            & $gui --editor --path . --log-file "$report/editor.log" "res://$Output/City.tscn"
            break
        }
        'export' {
            Require-Engine
            Initialize-ArtImport
            if (!(Test-Path 'waterfront/common.tscn')) { throw 'Generate the default city before exporting.' }
            if (!(Test-Path '.local/godot/editor_data/export_templates/4.5.1.stable/windows_release_x86_64.exe')) { throw 'Run .\tools\prepare.ps1 -Templates first.' }
            [void][IO.Directory]::CreateDirectory("$root/.local/market-build")
            Invoke-Engine @('--headless','--path','.','--log-file',"$report/export.log",'--export-release','Windows Desktop',"$root/.local/market-build/Harbor.exe")
            break
        }
        'benchmark' { & "$root/tools/benchmark.ps1"; break }
    }
} finally { Pop-Location }
