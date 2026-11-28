param([Parameter(Mandatory)][ValidatePattern('^[a-zA-Z0-9_-]+$')][string]$Pass,
    [switch]$Gray,[switch]$Details,[switch]$Motion,[switch]$Before)
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$out=Join-Path $root "verification/waterfront/$Pass"
[void][IO.Directory]::CreateDirectory($out)
$region=if($Before){'generated'}else{'waterfront'}
$extra=@()
if($Gray){$extra+='--gray'}
if($Details){$extra+='--details'}
if($Motion){$extra+='--motion'}
& "$root/.local/godot/Godot_v4.5.1-stable_win64_console.exe" --path $root --windowed --resolution 1080x720 --fixed-fps 60 --log-file "$out/render.log" --script res://tools/art_review.gd -- "--generated=res://$region" "--save=$out/isolated.json" "--review-dir=$out" @extra
if($LASTEXITCODE -ne 0){throw "Render failed: $Pass"}

