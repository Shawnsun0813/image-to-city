# Compact, local color-layout descriptors. All calculations use the supplied pixels.
function Get-ColorGrid([Drawing.Bitmap]$Thumbnail) {
    $bytes=New-Object 'byte[]' (12*8*3)
    $i=0
    for ($y=0;$y -lt 8;$y++) {
        for ($x=0;$x -lt 12;$x++) {
            $red=0;$green=0;$blue=0
            for ($dy=1;$dy -lt 8;$dy+=2) {for ($dx=1;$dx -lt 8;$dx+=2) {
                $color=$Thumbnail.GetPixel($x*8+$dx,$y*8+$dy)
                $red+=$color.R;$green+=$color.G;$blue+=$color.B
            }}
            $bytes[$i]=[byte]($red/16);$bytes[$i+1]=[byte]($green/16);$bytes[$i+2]=[byte]($blue/16)
            $i+=3
        }
    }
    return [Convert]::ToBase64String($bytes)
}
function Compare-ColorGrid($InputView,$Other) {
    $a=[Convert]::FromBase64String($InputView.color_layout_12x8)
    $b=[Convert]::FromBase64String($Other.color_layout_12x8)
    $dist=0
    for ($i=0;$i -lt $a.Length;$i++) { $dist+=[math]::Abs([int]$a[$i]-[int]$b[$i]) }
    $hamming=0
    for ($i=0;$i -lt 96;$i++) { if ($InputView.tonal_signature[$i] -ne $Other.tonal_signature[$i]) { $hamming++ } }
    $rgb=$dist/(255*$a.Length)
    [pscustomobject]@{id=$Other.id;distance=[math]::Round(.8*$rgb+.2*($hamming/96),5);rgb_mean_error=[math]::Round($rgb,5);tonal_disagreement=[math]::Round($hamming/96,5)}
}
function Get-PatchRgb($View,[double[]]$Uv) {
    $rgb=[Convert]::FromBase64String($View.color_layout_12x8)
    $channels=@(0,0,0); $count=0
    for ($y=0;$y -lt 8;$y++) {for($x=0;$x -lt 12;$x++) {
        if (($x+.5)/12 -lt $Uv[0] -or ($x+.5)/12 -gt $Uv[2] -or ($y+.5)/8 -lt $Uv[1] -or ($y+.5)/8 -gt $Uv[3]) { continue }
        $idx=($y*12+$x)*3
        for ($c=0;$c -lt 3;$c++) {$channels[$c]+=$rgb[$idx+$c]}
        $count++
    }}
    if (!$count) { throw 'Empty sampling patch.' }
    foreach ($v in $channels) { [int][math]::Round($v/$count) }
}
function Get-LocalMaterialVotes($Views,$SpatialCandidates) {
    # Only these close views have a documented, sufficiently large material patch.
    $regions=@{
        'station.square'=@{district='A';material='plaster';uv=@(.33,.38,.92,.56)}
        'quay.market'=@{district='A';material='timber';uv=@(.01,.02,.32,.28)}
        'station.platform'=@{district='A';material='timber';uv=@(.49,.02,.94,.28)}
    }
    foreach ($probe in $Views) {
        if ($probe.relationship -ne 'unclassified' -or $probe.use -ne 'style_only') { continue }
        $bitmap=[Drawing.Bitmap]::new((Join-Path $Root $probe.path))
        try { $small=[Drawing.Bitmap]::new($bitmap,144,96)
            try { $probe | Add-Member measured_palette (Get-Palette $small $false) } finally { $small.Dispose() }
        } finally { $bitmap.Dispose() }
        $ranked=@($SpatialCandidates | Where-Object {$_.id -ne $probe.id} | ForEach-Object {Compare-ColorGrid $probe $_} | Sort-Object distance,id)
        if (!$ranked.Count) { continue }
        $best=$ranked[0]
        $margin=if ($ranked.Count -gt 1) {$ranked[1].distance-$best.distance} else {1.0}
        $strong=$best.distance -le .058 -and $best.tonal_disagreement -le .16 -and $margin -ge .018
        $match=[ordered]@{candidate=$best.id;method='12x8 RGB absolute distance + 96 tonal comparisons';distance=$best.distance;rgb_mean_error=$best.rgb_mean_error;tonal_disagreement=$best.tonal_disagreement;runner_up_margin=[math]::Round($margin,5);confidence=if($strong){'high_similarity'}else{'tentative'};independent_view=$false}
        $probe | Add-Member nearest_view $match
        if (!$strong -or !$regions.ContainsKey($best.id)) { continue }
        $source=($SpatialCandidates | Where-Object {$_.id -eq $best.id} | Select-Object -First 1)
        if (!$source.fit_geometry) { continue }
        $region=$regions[$best.id]
        $before=@(Get-PatchRgb $source $region.uv); $after=@(Get-PatchRgb $probe $region.uv)
        $delta=@(for ($c=0;$c -lt 3;$c++){[int][math]::Round([math]::Max(-16,[math]::Min(16,($after[$c]-$before[$c])*.6)))})
        $probe.relationship='matched_appearance'; $probe.use='detail_only'; $probe.orientation='Similar framing to '+$source.id
        $probe.source_ref=$source.id; $probe.details='Local color patch matched to '+$region.material
        $probe.confidence=0.8; $probe.basis='High relative color-layout similarity; material-only evidence. Exact camera and structural identity unverified.'
        if ([math]::Abs($delta[0])+[math]::Abs($delta[1])+[math]::Abs($delta[2]) -lt 4) { continue }
        [pscustomobject]@{district=$region.district;material=$region.material;source=$probe.id;matched=$source.id;patch_uv=$region.uv;rgb_before=$before;rgb_after=$after;channel_delta=$delta}
    }
}
function Get-DistrictPalettes($Votes,$SharedPalette) {
    $districts=[ordered]@{}
    foreach($group in @($Votes | Group-Object district,material | Sort-Object Name)) {
        $first=$group.Group[0]
        if (!$districts.Contains($first.district)) {$districts[$first.district]=[ordered]@{}}
        $base=[Drawing.ColorTranslator]::FromHtml($SharedPalette[$first.material])
        $channels=@([int]$base.R,[int]$base.G,[int]$base.B)
        for($c=0;$c -lt 3;$c++) {
            $offset=($group.Group | ForEach-Object {$_.channel_delta[$c]} | Measure-Object -Average).Average
            $channels[$c]=[int][math]::Max(0,[math]::Min(255,$channels[$c]+[math]::Round($offset)))
        }
        $districts[$first.district][$first.material]='#{0:x2}{1:x2}{2:x2}' -f $channels[0],$channels[1],$channels[2]
    }
    return $districts
}
