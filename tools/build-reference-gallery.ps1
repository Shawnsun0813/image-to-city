[CmdletBinding()]
param()
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$out=Join-Path $root 'verification/final-views'
$manifest=Get-Content -LiteralPath "$root/references_manifest.json" -Raw -Encoding utf8 | ConvertFrom-Json
Add-Type -AssemblyName System.Drawing
$cases=@(
    @{id='overview.harbor'; filename='Overview.png'; label='Overview'; slug='overview'}
    @{id='bridge.return'; filename='BridgeView.png'; label='Bridge approach'; slug='bridge'}
    @{id='holdout.east'; filename='HoldoutView.png'; label='Withheld viewpoint'; slug='holdout'}
)
$page=[IO.File]::ReadAllText("$PSScriptRoot/reference-gallery.html")
$sourceNames=@{'overview.harbor'='01-harbor.png';'bridge.return'='04-stone-bridge.png';'holdout.east'='02-east-overlook.png'}
for($i=0;$i -le 30;$i++) {
    $path=Join-Path $out ('corner/frame_{0:d2}.png' -f $i)
    if (!(Test-Path -LiteralPath $path)) {throw "Corner frame missing: $path"}
}
foreach ($case in $cases) {
    $record=$manifest.images | Where-Object {$_.id -eq $case.id} | Select-Object -First 1
    if (!$record) { throw "Reference missing: $($case.id)" }
    $url=($record.path.Split('/') | ForEach-Object {[Uri]::EscapeDataString($_)}) -join '/'
    $page=$page.Replace("../../harbor-five-views/"+$sourceNames[$case.id],"../../"+$url)
    $original=[Drawing.Image]::FromFile((Join-Path $root $record.path))
    $render=[Drawing.Image]::FromFile((Join-Path $out $case.filename))
    try {
        $pictureHeight=540; $pad=18; $gap=14; $titleTop=64
        $w1=[int][math]::Round($original.Width*$pictureHeight/$original.Height)
        $w2=[int][math]::Round($render.Width*$pictureHeight/$render.Height)
        $plate=[Drawing.Bitmap]::new(($w1+$w2+2*$pad+$gap),($pictureHeight+106))
        $graphics=[Drawing.Graphics]::FromImage($plate)
        $title=[Drawing.Font]::new('Georgia',21)
        $small=[Drawing.Font]::new('Segoe UI',10)
        $brush=[Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml('#263832'))
        try {
            $graphics.Clear([Drawing.ColorTranslator]::FromHtml('#faf7ef'))
            $graphics.InterpolationMode=[Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
            $graphics.DrawString($case.label,$title,$brush,$pad,10)
            $left=[Drawing.Rectangle]::new($pad,$titleTop,$w1,$pictureHeight)
            $right=[Drawing.Rectangle]::new(($pad+$w1+$gap),$titleTop,$w2,$pictureHeight)
            $graphics.DrawImage($original,$left)
            $graphics.DrawImage($render,$right)
            $graphics.DrawString("Watercolor   /   $([IO.Path]::GetFileName($record.path))",$small,$brush,$pad,($titleTop+$pictureHeight+5))
            $graphics.DrawString("Godot Compatibility   /   $($case.filename)   /   $($render.Width) x $($render.Height)",$small,$brush,($pad+$w1+$gap),($titleTop+$pictureHeight+5))
            $plate.Save((Join-Path $out "comparison-$($case.slug).png"),[Drawing.Imaging.ImageFormat]::Png)
        } finally { $graphics.Dispose();$title.Dispose();$small.Dispose();$brush.Dispose();$plate.Dispose() }
    } finally { $original.Dispose(); $render.Dispose() }
}
[IO.File]::WriteAllText("$out/index.html",$page,[Text.UTF8Encoding]::new($false))
Write-Host "Gallery available: $out/index.html"
