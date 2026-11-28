# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File tools/update_references.ps1
[CmdletBinding()]
param([string]$Root)
$ErrorActionPreference = 'Stop'
if (!$Root) { $Root=Split-Path $PSScriptRoot -Parent }
$Root = (Resolve-Path -LiteralPath $Root).Path
Add-Type -AssemblyName System.Drawing
. (Join-Path $PSScriptRoot 'reference_matching.ps1')
function Read-JsonFile([string]$Path) {
    return (Get-Content -LiteralPath $Path -Encoding UTF8 -Raw | ConvertFrom-Json)
}
function Write-JsonIfChanged([string]$Path, $Value) {
    $json = (ConvertTo-Json -InputObject $Value -Depth 30) + [Environment]::NewLine
    if ((Test-Path -LiteralPath $Path) -and [IO.File]::ReadAllText($Path) -ceq $json) { return }
    $tmp = "$Path.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        [IO.File]::WriteAllText($tmp, $json, [Text.UTF8Encoding]::new($false))
        if ([IO.File]::Exists($Path)) { [IO.File]::Replace($tmp, $Path, [System.Management.Automation.Language.NullString]::Value) }
        else { [IO.File]::Move($tmp, $Path) }
    } finally { if ([IO.File]::Exists($tmp)) { [IO.File]::Delete($tmp) } }
}
function Get-Palette([Drawing.Bitmap]$Image, [bool]$UseOverviewRegions) {
    # Choose a lightly paper-washed pigment from real pixels nearest to each declared art direction.
    # Each rectangle is expressed in normalized image coordinates.
    $spec = [ordered]@{
        plaster = @('#eadcc5', .34,.30,.61,.60)
        timber  = @('#895a44', .01,.56,.46,.79)
        tile    = @('#536b72', .02,.45,.45,.70)
        water   = @('#86b4b0', .58,.56,.96,.96)
    }
    $result = [ordered]@{}
    foreach ($name in $spec.Keys) {
        $hint = $spec[$name]
        $target = [Drawing.ColorTranslator]::FromHtml($hint[0])
        $roi = if ($UseOverviewRegions) { $hint[1..4] } else { @(0.0,0.0,1.0,1.0) }
        $pixels = @(for ($y = [int]($roi[1]*$Image.Height); $y -lt $roi[3]*$Image.Height; $y+=3) {
            for ($x = [int]($roi[0]*$Image.Width); $x -lt $roi[2]*$Image.Width; $x+=3) {
                $c = $Image.GetPixel($x,$y)
                if ($c.A -lt 180) { continue }
                $d = [Math]::Pow($c.R-$target.R,2)+[Math]::Pow($c.G-$target.G,2)+[Math]::Pow($c.B-$target.B,2)
                [PSCustomObject]@{ d=$d; rgb=$c }
            }
        })
        $near = @($pixels | Sort-Object d | Select-Object -First 16)
        if ($near.Count -eq 0) { $result[$name] = $hint[0]; continue }
        [int]$r=0; [int]$g=0; [int]$b=0
        foreach ($pixel in $near) { $r+=$pixel.rgb.R; $g+=$pixel.rgb.G; $b+=$pixel.rgb.B }
        $result[$name] = '#{0:x2}{1:x2}{2:x2}' -f [int]($r/$near.Count),[int]($g/$near.Count),[int]($b/$near.Count)
    }
    return $result
}
function Find-PixelCrop([Drawing.Bitmap]$Part, [Drawing.Bitmap]$Whole) {
    # Conservative test for unchanged-resolution crops. Resampled or recolored views stay unclassified.
    if ($Part.Width -lt 16 -or $Part.Height -lt 16 -or $Part.Width -gt $Whole.Width -or $Part.Height -gt $Whole.Height) { return }
    $checks=@(foreach ($fy in @(.09,.25,.48,.72,.90)) {
        foreach ($fx in @(.08,.21,.37,.53,.71,.93)) {
            $x=[int]($fx*$Part.Width); $y=[int]($fy*$Part.Height)
            $c=$Part.GetPixel($x,$y)
            [pscustomobject]@{x=$x; y=$y; argb=$c.ToArgb(); light=[int]$c.R+$c.G+$c.B}
        }
    })
    $extrema=$checks | Measure-Object light -Minimum -Maximum
    if (($extrema.Maximum-$extrema.Minimum) -lt 100) { return }
    $anchor=$checks | Sort-Object light | Select-Object -Skip 5 -First 1
    $rect=[Drawing.Rectangle]::new(0,0,$Whole.Width,$Whole.Height)
    $lock=$Whole.LockBits($rect,[Drawing.Imaging.ImageLockMode]::ReadOnly,[Drawing.Imaging.PixelFormat]::Format32bppArgb)
    try {
        if ($lock.Stride -ne 4*$Whole.Width) { return }
        $buffer=New-Object 'int[]' ($Whole.Width*$Whole.Height)
        [Runtime.InteropServices.Marshal]::Copy($lock.Scan0,$buffer,0,$buffer.Length)
    } finally { $Whole.UnlockBits($lock) }
    $i=[array]::IndexOf($buffer,[int]$anchor.argb)
    while ($i -ge 0) {
        $left=$i%$Whole.Width-$anchor.x
        $top=[int][math]::Floor($i/$Whole.Width)-$anchor.y
        if ($left -ge 0 -and $top -ge 0 -and $left+$Part.Width -le $Whole.Width -and $top+$Part.Height -le $Whole.Height) {
            $match=$true
            foreach($p in $checks){if($buffer[($top+$p.y)*$Whole.Width+$left+$p.x] -ne $p.argb){$match=$false;break}}
            if($match){
                $partRect=[Drawing.Rectangle]::new(0,0,$Part.Width,$Part.Height)
                $partLock=$Part.LockBits($partRect,[Drawing.Imaging.ImageLockMode]::ReadOnly,[Drawing.Imaging.PixelFormat]::Format32bppArgb)
                try {
                    if ($partLock.Stride -ne 4*$Part.Width) { return }
                    $length=$Part.Width*$Part.Height*4
                    $actual=New-Object 'byte[]' $length
                    $expected=New-Object 'byte[]' $length
                    [Runtime.InteropServices.Marshal]::Copy($partLock.Scan0,$actual,0,$length)
                    $rowBytes=$Part.Width*4
                    for($j=0;$j -lt $Part.Height;$j++){
                        [Buffer]::BlockCopy($buffer,(($top+$j)*$Whole.Width+$left)*4,$expected,$j*$rowBytes,$rowBytes)
                    }
                    $digest=[Security.Cryptography.SHA256]::Create()
                    try {$exact=[Convert]::ToBase64String($digest.ComputeHash($expected)) -ceq [Convert]::ToBase64String($digest.ComputeHash($actual))}
                    finally {$digest.Dispose()}
                    if($exact){return @($left,$top,$Part.Width,$Part.Height)}
                } finally {$Part.UnlockBits($partLock)}
            }
        }
        $i=[array]::IndexOf($buffer,[int]$anchor.argb,[int]($i+1))
    }
}
$catalog = (Read-JsonFile (Join-Path $Root 'config/reference_evidence.json')).images
$plan = Read-JsonFile (Join-Path $Root 'config/city_design.json')
$manifestPath = Join-Path $Root 'references_manifest.json'
$previous = if (Test-Path -LiteralPath $manifestPath) { Read-JsonFile $manifestPath }
$planPath = Join-Path $Root 'city.plan.json'
$previousPlan = if (Test-Path -LiteralPath $planPath) { Read-JsonFile $planPath }
$known = @{}; foreach ($row in $catalog) { $known[$row.sha256]=$row }
$images = New-Object Collections.ArrayList
$resolvedConflicts=New-Object Collections.ArrayList
$claims=@{}
$seen = @{}; $overrides = @{}; $paletteSource=$null
$extensions = @('.png','.jpg','.jpeg','.bmp')
foreach ($folder in @('harbor-five-views','references')) {
    $dir=Join-Path $Root $folder
    if (!(Test-Path -LiteralPath $dir)) { continue }
    $inputs = @(Get-ChildItem -LiteralPath $dir -File -Recurse | Where-Object { $extensions -contains $_.Extension.ToLowerInvariant() } | Sort-Object FullName)
    foreach ($file in $inputs) {
        $hash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        $rel = $file.FullName.Substring($Root.TrimEnd('\','/').Length+1).Replace('\','/')
        $authored = $known[$hash]
        $sidecar = [IO.Path]::ChangeExtension($file.FullName,'.ref.json')
        $notes = if (Test-Path -LiteralPath $sidecar) { Read-JsonFile $sidecar }
        $bmp=[Drawing.Bitmap]::new($file.FullName)
        try {
            $thumb=[Drawing.Bitmap]::new($bmp,96,64)
            try {
                $rgb=@(for($y=0;$y -lt 64;$y+=8){for($x=0;$x -lt 96;$x+=8){$c=$thumb.GetPixel($x+4,$y+4);($c.R+$c.G+$c.B)/3}})
                $avg=($rgb | Measure-Object -Average).Average
                $visualKey=-join @($rgb | ForEach-Object { if ($_ -ge $avg) {'1'} else {'0'} })
                $grid=Get-ColorGrid $thumb
            } finally { $thumb.Dispose() }
            $row = [ordered]@{
                id="ref.$($hash.Substring(0,16))"; path=$rel; sha256=$hash; width=$bmp.Width; height=$bmp.Height
                tonal_signature=$visualKey; color_layout_12x8=$grid; use='style_only'; relationship='unclassified'; orientation='unknown'
                landmarks=@(); occlusion='unknown'; details='Unannotated image. Pixel palette available; spatial evidence pending.'
                confidence=0.0; basis='Content fingerprinted; no geometric correspondence established.'
                source_ref=$null
            }
            if ($null -ne $authored) {
                foreach($key in @('id','use','relationship','orientation','landmarks','occlusion','details','confidence','basis')) { $row[$key]=$authored.$key }
            }
            if ($null -ne $notes) {
                if ($notes.sha256 -and $notes.sha256 -ne $hash) { throw "Stale sidecar hash: $sidecar" }
                foreach($key in @('use','relationship','orientation','landmarks','occlusion','details','confidence','basis','source_ref')) {
                    if ($notes.PSObject.Properties[$key]) { $row[$key]=$notes.$key }
                }
            }
            if ($seen.ContainsKey($hash)) {
                $row.id = "duplicate.$($hash.Substring(0,16)).$($images.Count)"
                $row.use='detail_only'; $row.relationship='byte_duplicate'; $row.source_ref=$seen[$hash]
            } else { $seen[$hash]=$row.id }
            if ($row.relationship -notin @('unclassified','overview','distinct_view','repainted_similar_view','crop','byte_duplicate','style_reference')) { throw "Unknown relationship in $rel" }
            if ($row.use -notin @('style_only','holdout','detail_only','fit')) { throw "Unknown use in $rel" }
            if ($row.relationship -in @('crop','byte_duplicate') -and (!$row.source_ref -or $row.use -eq 'fit')) { throw "Crop/duplicate requires source_ref and cannot be a fit view: $rel" }
            if ($row.confidence -lt 0 -or $row.confidence -gt 1) { throw "Confidence out of range: $rel" }
            if ($notes.landmark_parameters -and $row.use -notin @('style_only','holdout') -and $row.relationship -ne 'byte_duplicate') {
                foreach($item in $notes.landmark_parameters.PSObject.Properties) {
                    if ($item.Name -notin @($row.landmarks)) { throw "Landmark override missing from landmarks in $rel" }
                    if (!($plan.landmark_parameters.PSObject.Properties[$item.Name])) { throw "Unknown persistent landmark in $rel" }
                    foreach ($parameter in $item.Value.PSObject.Properties) {
                        $defaults=$plan.landmark_parameters.($item.Name)
                        if (!($defaults.PSObject.Properties[$parameter.Name])) { throw "Unknown parameter in $rel" }
                        if ($parameter.Value -isnot [int] -and $parameter.Value -isnot [long]) { throw "Expected integer in $rel" }
                        if ($parameter.Value -lt 1 -or $parameter.Value -gt 12) { throw "Parameter outside 1..12 in $rel" }
                        $token="$($item.Name).$($parameter.Name)"
                        $decision=[pscustomobject][ordered]@{value=$parameter.Value;source=$row.id;landmark=$item.Name;parameter=$parameter.Name;provenance='图中可见';basis=$row.basis;confidence=$row.confidence;fit_priority=[int]($row.use -eq 'fit')}
                        $claims[$token]=@($claims[$token] | Where-Object {$_}) + @($decision)
                        if ($overrides.ContainsKey($token)) {
                            $ranked=@($overrides[$token],$decision | Sort-Object @{Expression='fit_priority';Descending=$true},@{Expression='confidence';Descending=$true},source)
                            $decision=$ranked[0]
                        }
                        $defaults.($parameter.Name)=$decision.value
                        $overrides[$token]=$decision
                    }
                }
            }
            [void]$images.Add([pscustomobject]$row)
        } finally { $bmp.Dispose() }
    }
}
if (!$images.Count) { throw "No readable PNG/JPEG/BMP images under $Root\references or $Root\harbor-five-views." }
$uniqueViews=@($images | Where-Object {$_.relationship -notin @('crop','byte_duplicate')})
if ($uniqueViews.Count -eq 1 -and $uniqueViews[0].id -eq 'holdout.east' -and $uniqueViews[0].use -eq 'holdout') {
    $uniqueViews[0].use='fit'
    $uniqueViews[0].basis='Only independent input present. Used as the sole scene view; no independent holdout score is available.'
    $uniqueViews[0] | Add-Member single_view_fallback $true
}
foreach($token in @($claims.Keys | Sort-Object)) {
    $selected=$overrides[$token]
    foreach($other in @($claims[$token] | Where-Object {$_.value -ne $selected.value} | Sort-Object source)) {
        [void]$resolvedConflicts.Add([ordered]@{subject=$token;adopted_source=$selected.source;adopted_value=$selected.value;other_source=$other.source;other_value=$other.value;rule='Direct fit evidence, then confidence, then stable source ID';affected=@($selected.landmark)})
    }
}
$sources=@($images | Where-Object {$_.relationship -in @('overview','distinct_view','repainted_similar_view')})
foreach ($probe in @($images | Where-Object {$_.relationship -eq 'unclassified'})) {
    $part=[Drawing.Bitmap]::new((Join-Path $Root $probe.path))
    try {
        foreach($source in $sources) {
            if ($probe.width -gt $source.width -or $probe.height -gt $source.height) { continue }
            $whole=[Drawing.Bitmap]::new((Join-Path $Root $source.path))
            try { $bounds=Find-PixelCrop $part $whole } finally { $whole.Dispose() }
            if (!$bounds) { continue }
            $probe.relationship='crop'; $probe.source_ref=$source.id; $probe.use='detail_only'
            $probe.confidence=0.99; $probe.orientation='Inherited view orientation; crop may exclude landmarks.'
            $probe.basis='30 color probes located the rectangle. SHA-256 over all decoded ARGB pixels confirms the unscaled crop.'
            $probe | Add-Member crop_xywh @($bounds)
            break
        }
    } finally { $part.Dispose() }
}
$ids=@($images | ForEach-Object {$_.id})
foreach ($row in $images) {
    if ($row.source_ref -and $row.source_ref -notin $ids) { throw "Unresolved source_ref '$($row.source_ref)' in $($row.path)" }
    $row | Add-Member fit_geometry ([bool]($row.use -eq 'fit' -and $row.relationship -in @('overview','distinct_view')))
}
$paletteSource=($images | Where-Object {$_.id -eq 'overview.harbor' -and $_.fit_geometry} | Select-Object -First 1)
if (!$paletteSource) { $paletteSource=($images | Where-Object {$_.use -ne 'holdout' -and $_.relationship -notin @('byte_duplicate','crop')} | Sort-Object @{Expression={$_.use -ne 'fit'}},id | Select-Object -First 1) }
if (!$paletteSource) { throw 'Need at least one image available outside the holdout/crop set.' }
$bitmap=[Drawing.Bitmap]::new((Join-Path $Root $paletteSource.path))
try { $small=[Drawing.Bitmap]::new($bitmap,192,128)
    try { $palette=Get-Palette $small ($paletteSource.id -eq 'overview.harbor') } finally { $small.Dispose() }
} finally { $bitmap.Dispose() }
$plan | Add-Member palette $palette
$plan | Add-Member palette_source $paletteSource.id
$votes=@(Get-LocalMaterialVotes $images $sources)
$districtPalettes=Get-DistrictPalettes $votes $palette
$plan | Add-Member district_palettes $districtPalettes
$plan | Add-Member local_color_evidence $votes
$plan | Add-Member resolved_parameter_conflicts @($resolvedConflicts)
$plan | Add-Member reference_overrides @($overrides.Keys | Sort-Object | ForEach-Object { $overrides[$_] })
$fitIDs=@($images | Where-Object {$_.fit_geometry} | ForEach-Object {$_.id})
$plan | Add-Member fitted_view_count $fitIDs.Count
# Stage-2 master plan (elevations, network, sections), compiled by tools/masterplan.py from config/masterplan.json.
$masterplanPath = Join-Path $Root 'reports/masterplan/compiled.json'
if (Test-Path -LiteralPath $masterplanPath) {
    $compiledPlan = Read-JsonFile $masterplanPath
    $sourceHash = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $Root 'config/masterplan.json')).Hash.ToLowerInvariant()
    if ($compiledPlan.source_sha256 -ne $sourceHash) { throw 'reports/masterplan/compiled.json is stale: run .\city.ps1 plan (config/masterplan.json changed since last compile).' }
    if (!$compiledPlan.compiled_ok) { throw 'Master plan compiled with errors: see reports/masterplan/index.html' }
    $plan | Add-Member masterplan $compiledPlan
}
if ($fitIDs.Count -lt 2) { $plan.unknown_regions+=@('缺少相互独立的拟合视角，侧墙进深、远岸入口关系与背街路网采用样板设计。') }
foreach ($place in $plan.landmarks) {
    $originalSources=@($place.sources | Where-Object {$_ -in $fitIDs})
    $addedSources=@($images | Where-Object {$_.fit_geometry -and (!$known.ContainsKey($_.sha256) -or $_.single_view_fallback) -and $place.id -in @($_.landmarks)} | ForEach-Object {$_.id})
    $place.sources=@($originalSources+$addedSources | Select-Object -Unique)
    if (!$place.sources.Count) { $place.provenance='新增设计'; $place.basis='No matched input evidence; template placement retained.' }
    elseif (!$originalSources.Count) { $place.provenance='图中可见'; $place.basis='Landmark identity supplied by the image annotations; template location retained.' }
}
foreach ($rel in $plan.spatial_relations) {
    $rel.sources=@($rel.sources | Where-Object {$_ -in $fitIDs})
    if (!$rel.sources.Count) { $rel.provenance='新增设计' }
}
foreach ($basis in $plan.parameter_basis) {
    $key="$($basis.object).$($basis.parameter)"
    if ($overrides.ContainsKey($key)) {
        $basis.source=$overrides[$key].source
        $basis.provenance=$overrides[$key].provenance
        $basis.reason=$overrides[$key].basis
    }
    if ($basis.source -notin $ids) { $basis.source=$null; $basis.provenance='新增设计' }
}
$plan.conflicts=@($plan.conflicts | Where-Object {@($_.sources | Where-Object {$_ -in $ids}).Count -ge 2})
foreach ($camera in $plan.cameras) {
    if ($camera.source -notin $ids -or ($camera.id -eq 'holdout' -and $camera.source -in $fitIDs)) { $camera.source=$null }
}
$manifest=[ordered]@{schema_version=1;city_id=$plan.city_id;fit_policy='Only fit_geometry records contribute spatial evidence. A crop or repaint does not create parallax. Unknown files retain zero spatial confidence until annotated.';images=@($images)}
$prior=@{}
if ($previous) { foreach($record in $previous.images){$prior[$record.path]=$record} }
$added=@(); $changed=@()
foreach ($row in $images) {
    if (!$prior.ContainsKey($row.path)) { $added+=$row.path }
    elseif (($prior[$row.path] | ConvertTo-Json -Depth 8 -Compress) -cne ($row | ConvertTo-Json -Depth 8 -Compress)) { $changed+=$row.path }
    $prior.Remove($row.path)
}
$removed=@($prior.Keys | Sort-Object)
$affected=@()
if (!$previousPlan -or (($previousPlan.palette | ConvertTo-Json -Compress) -cne ($palette | ConvertTo-Json -Compress))) { $affected+='shared_palette' }
$districtIds=@(@($districtPalettes.Keys)+@($previousPlan.district_palettes.PSObject.Properties.Name) | Where-Object {$_} | Sort-Object -Unique)
foreach ($districtId in $districtIds) {
    if (($districtPalettes[$districtId] | ConvertTo-Json -Compress) -cne ($previousPlan.district_palettes.$districtId | ConvertTo-Json -Compress)) { $affected+="district.$districtId.materials" }
}
foreach ($obj in $plan.landmark_parameters.PSObject.Properties) {
    if (!$previousPlan -or (($previousPlan.landmark_parameters.($obj.Name) | ConvertTo-Json -Compress) -cne ($obj.Value | ConvertTo-Json -Compress))) { $affected+=$obj.Name }
}
$delta=[ordered]@{added=$added;changed=$changed;removed=$removed;changed_geometry_or_material_inputs=$affected;fit_views=$fitIDs;withheld=@($images | Where-Object {$_.use -eq 'holdout'} | ForEach-Object {$_.id})}
$reportDir=Join-Path $Root 'reports'
[void][IO.Directory]::CreateDirectory($reportDir)
Write-JsonIfChanged $manifestPath $manifest
Write-JsonIfChanged $planPath $plan
Write-JsonIfChanged (Join-Path $reportDir 'reference_delta.json') $delta
Write-Host ("Loaded {0} images, {1} fitted views. Added {2}, changed {3}, removed {4}. Geometry/material inputs changed: {5}" -f $images.Count,$fitIDs.Count,$added.Count,$changed.Count,$removed.Count,($affected -join ', '))
