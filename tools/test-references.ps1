[CmdletBinding()]
param([switch]$VerifyGodot)
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$fixture=Join-Path "$root/reports" ("watercolor-ref-"+[guid]::NewGuid().ToString('N'))
$results=[ordered]@{}
function Require([bool]$Condition,[string]$Name) {
    if (!$Condition) { throw "Reference regression failed: $Name" }
    $results[$Name]='pass'
}
function Get-Document([string]$Name) { Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $fixture $Name) | ConvertFrom-Json }
function Build-FixtureCity {
    $engine=Join-Path $root '.local/godot/Godot_v4.5.1-stable_win64_console.exe'
    $uri='res://reports/'+[IO.Path]::GetFileName($fixture)
    & $engine --headless --path $root --log-file "$fixture/generator.log" --script res://tools/generate.gd -- "--output=$uri/geometry" "--plan=$uri/city.plan.json" | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "Fixture engine failed: $LASTEXITCODE" }
}
$scan=Join-Path $PSScriptRoot 'update_references.ps1'
try {
    [void][IO.Directory]::CreateDirectory("$fixture/config")
    [void][IO.Directory]::CreateDirectory("$fixture/references")
    Copy-Item -LiteralPath "$root/config/city_design.json","$root/config/reference_evidence.json" -Destination "$fixture/config"
    Copy-Item -LiteralPath "$root/harbor-five-views/01-harbor.png" -Destination "$fixture/references/a.png"
    & $scan -Root $fixture
    $plan=Get-Document 'city.plan.json'
    $manifest=Get-Document 'references_manifest.json'
    Require ($manifest.images.Count -eq 1 -and $manifest.images[0].fit_geometry -and $plan.palette_source -eq 'overview.harbor') 'single_original'
    Require (!($plan.cameras | Where-Object {$_.id -eq 'holdout'}).source) 'missing_view_unavailable'
    $image=[Drawing.Bitmap]::new("$fixture/references/a.png")
    try {
        $crop=$image.Clone([Drawing.Rectangle]::new(309,216,433,201),[Drawing.Imaging.PixelFormat]::Format32bppArgb)
        try { $crop.Save("$fixture/references/b.png",[Drawing.Imaging.ImageFormat]::Png) } finally { $crop.Dispose() }
    } finally { $image.Dispose() }
    Copy-Item -LiteralPath "$fixture/references/a.png" -Destination "$fixture/references/c.png"
    & $scan -Root $fixture
    $manifest=Get-Document 'references_manifest.json'
    $delta=Get-Document 'reports/reference_delta.json'
    $cropRecord=$manifest.images | Where-Object {$_.relationship -eq 'crop'}
    Require ($cropRecord.source_ref -eq 'overview.harbor' -and ($cropRecord.crop_xywh -join ',') -eq '309,216,433,201' -and !$cropRecord.fit_geometry) 'crop_is_detail_only'
    Require (@($manifest.images | Where-Object {$_.relationship -eq 'byte_duplicate' -and !$_.fit_geometry}).Count -eq 1) 'duplicate_not_a_view'
    Require ($delta.added.Count -eq 2 -and $delta.changed_geometry_or_material_inputs.Count -eq 0) 'add_redundant_images_no_geometry'
    $sidecar=@{
        relationship='crop'; source_ref='overview.harbor'; use='detail_only'; landmarks=@('building.station')
        basis='Regression fixture: local station window edit.'; confidence=0.9
        landmark_parameters=@{'building.station'=@{windows=4}}
    }
    [IO.File]::WriteAllText("$fixture/references/b.ref.json",($sidecar|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false))
    & $scan -Root $fixture
    $plan=Get-Document 'city.plan.json'
    $delta=Get-Document 'reports/reference_delta.json'
    Require ($delta.changed_geometry_or_material_inputs.Count -eq 1 -and $delta.changed_geometry_or_material_inputs[0] -eq 'building.station' -and $plan.landmark_parameters.'building.station'.windows -eq 4) 'local_parameter_change'
    $hash=(Get-FileHash "$fixture/city.plan.json").Hash
    & $scan -Root $fixture
    $delta=Get-Document 'reports/reference_delta.json'
    Require ($delta.changed.Count -eq 0 -and $delta.added.Count -eq 0 -and $delta.changed_geometry_or_material_inputs.Count -eq 0 -and $hash -eq (Get-FileHash "$fixture/city.plan.json").Hash) 'idempotent_rerun'
    Copy-Item -LiteralPath "$root/harbor-five-views/03-square.png" -Destination "$fixture/references/d.png"
    $sidecar.relationship='distinct_view'; $sidecar.use='fit'; $sidecar.Remove('source_ref')
    $sidecar.landmark_parameters.'building.station'.windows=6
    [IO.File]::WriteAllText("$fixture/references/d.ref.json",($sidecar|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false))
    & $scan -Root $fixture
    $plan=Get-Document 'city.plan.json'
    Require ($plan.landmark_parameters.'building.station'.windows -eq 6 -and $plan.resolved_parameter_conflicts.Count -eq 1) 'local_conflict_resolved_without_prompt'
    if ($VerifyGodot) { Build-FixtureCity; $before=Get-Document 'geometry/generation.json' }
    $image=[Drawing.Bitmap]::new("$fixture/references/d.png")
    $paint=[Drawing.Graphics]::FromImage($image)
    $tint=[Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(23,220,12,42))
    try {
        $paint.FillRectangle($tint,0,0,$image.Width,$image.Height)
        $image.Save("$fixture/references/e.png",[Drawing.Imaging.ImageFormat]::Png)
    } finally {$tint.Dispose();$paint.Dispose();$image.Dispose()}
    & $scan -Root $fixture
    $plan=Get-Document 'city.plan.json'; $manifest=Get-Document 'references_manifest.json'
    $delta=Get-Document 'reports/reference_delta.json'
    $guess=$manifest.images | Where-Object {$_.path -eq 'references/e.png'}
    Require ($guess.nearest_view.candidate -eq 'station.square' -and $guess.relationship -eq 'matched_appearance' -and !$guess.fit_geometry) 'unannotated_color_match'
    Require ($plan.district_palettes.A.plaster -and !$plan.district_palettes.B -and ($delta.changed_geometry_or_material_inputs -join ',') -eq 'district.A.materials') 'automatic_local_material_only'
    if ($VerifyGodot) {
        Build-FixtureCity
        $after=Get-Document 'geometry/generation.json'
        Require (($after.updated -join ',') -eq 'A' -and $before.scene_hashes.A -ne $after.scene_hashes.A -and $before.scene_hashes.B -eq $after.scene_hashes.B -and $before.scene_hashes.common -eq $after.scene_hashes.common) 'headless_regenerated_only_A_scene'
    }
    $plain=[Drawing.Bitmap]::new(40,37)
    $paint=[Drawing.Graphics]::FromImage($plain)
    try {$paint.Clear([Drawing.Color]::Purple);$plain.Save("$fixture/references/f.png",[Drawing.Imaging.ImageFormat]::Png)} finally {$paint.Dispose();$plain.Dispose()}
    & $scan -Root $fixture
    $manifest=Get-Document 'references_manifest.json';$delta=Get-Document 'reports/reference_delta.json'
    $unknown=$manifest.images | Where-Object {$_.path -eq 'references/f.png'}
    Require ($unknown.nearest_view.confidence -eq 'tentative' -and $unknown.measured_palette -and !$unknown.fit_geometry -and $delta.changed_geometry_or_material_inputs.Count -eq 0) 'weak_match_preserves_city'
    $single=Join-Path $fixture 'single'
    [void][IO.Directory]::CreateDirectory("$single/references")
    Copy-Item -LiteralPath "$fixture/config" -Destination "$single/config" -Recurse
    Copy-Item -LiteralPath "$root/harbor-five-views/02-east-overlook.png" -Destination "$single/references/only.png"
    & $scan -Root $single
    $delta=Get-Document 'single/reports/reference_delta.json'
    $plan=Get-Document 'single/city.plan.json'
    Require ($delta.withheld.Count -eq 0 -and $plan.fitted_view_count -eq 1 -and $plan.palette_source -eq 'holdout.east' -and !($plan.cameras | Where-Object {$_.id -eq 'holdout'}).source) 'single_view_has_no_held_out_score'
    $data=[ordered]@{tool='tools/test-references.ps1';platform=[Environment]::OSVersion.VersionString;powershell=$PSVersionTable.PSVersion.ToString();fixture='temporary isolated directory';checks=$results}
    [IO.File]::WriteAllText("$root/reports/reference-tests.json",($data|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false))
    $results | Out-String | Write-Host
} finally {
    $tempBase=[IO.Path]::GetFullPath("$root/reports").TrimEnd('\','/')
    $testDir=[IO.Path]::GetFullPath($fixture)
    if ([IO.Directory]::Exists($testDir) -and [IO.Path]::GetDirectoryName($testDir) -eq $tempBase -and [IO.Path]::GetFileName($testDir) -match '^watercolor-ref-[0-9a-f]{32}$') {
        Remove-Item -LiteralPath $testDir -Recurse -Force
    }
}
