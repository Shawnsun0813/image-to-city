param([switch]$Templates)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$cache = Join-Path $root '.local'
$base = 'https://github.com/godotengine/godot-builds/releases/download/4.5.1-stable'
$editor = 'Godot_v4.5.1-stable_win64.exe.zip'
$bundle = 'Godot_v4.5.1-stable_export_templates.tpz'
$checksums = @{
    $editor = 'ab84df90ead5a888530faaabe744a27678ef7635068883900174fae37f7fc6178d033b551d88963c7dc2466580915a582bbc79aca97c19085900655761f56a27'
    $bundle = '8a65c73541184fbcf1a7afedb37c9c15ed0f3babdaafe36ff47ccc515548ac84bc7563ba5b94c253e6085b121ac608b7e03d35dfc0b2c8c690a646a8755b57e5'
}
[void][IO.Directory]::CreateDirectory($cache)
function Get-Archive([string]$name) {
    $path = Join-Path $cache $name
    if (!(Test-Path -LiteralPath $path)) {
        & curl.exe -fL --retry 2 "$base/$name" -o "$path.part"
        if ($LASTEXITCODE -ne 0) { throw "Download failed: $name" }
        if ((Get-FileHash -Algorithm SHA512 "$path.part").Hash -ne $checksums[$name]) { throw "Bad SHA512: $name.part" }
        Move-Item -LiteralPath "$path.part" -Destination $path
    } elseif ((Get-FileHash -Algorithm SHA512 $path).Hash -ne $checksums[$name]) {
        throw "Bad SHA512: $path"
    }
    return $path
}
$dir = Join-Path $cache 'godot'
$exe = Join-Path $dir 'Godot_v4.5.1-stable_win64_console.exe'
if (!(Test-Path -LiteralPath $exe)) {
    Expand-Archive -LiteralPath (Get-Archive $editor) -DestinationPath $dir
}
if (!(Test-Path "$dir/_sc_")) { [IO.File]::WriteAllText("$dir/_sc_", '') }
$version = & $exe --version
if ($version -notmatch '^4\.5\.1\.stable\.official\.f62fdbde1') { throw "Unexpected engine: $version" }
Write-Output $version
if ($Templates) {
    $dest = Join-Path $dir 'editor_data/export_templates/4.5.1.stable'
    [void][IO.Directory]::CreateDirectory($dest)
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead((Get-Archive $bundle))
    try {
        foreach ($entry in $archive.Entries) {
            if ($entry.FullName -match '^templates/(version\.txt|[^/]*windows[^/]*x86_64[^/]*)$') {
                $target = Join-Path $dest $entry.Name
                if (!(Test-Path -LiteralPath $target)) {
                    [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $target)
                }
            }
        }
        if (!(Test-Path "$dest/windows_release_x86_64.exe") -or (Get-Content "$dest/version.txt").Trim() -ne '4.5.1.stable') { throw 'Windows export template missing or incompatible' }
        Write-Output $dest
    } finally { $archive.Dispose() }
}
