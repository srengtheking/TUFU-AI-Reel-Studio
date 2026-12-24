# Reads subtitles that are part of the picture, with the text reader built into Windows (no download, nothing leaves the PC).
# Started by host-helper.ps1. Result: data\host\text-<asset>.tsv with "seconds<TAB>text" per picture; ".part" while it runs.
param([Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{32}$')][string]$Asset, [ValidateRange(0, 95)][int]$Top = 60, [ValidateRange(5, 100)][int]$Bottom = 90, [string]$Language = "en-US")
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\lib\tufu-common.ps1"
if ($Bottom -le $Top) { throw "The lower edge must be below the upper edge" }
$data = Join-Path (Get-TufuRoot) "data"
$film = Get-ChildItem (Join-Path $data "assets\$Asset") -Filter "original.*" -File -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $film) { throw "Video not found" }
$out = Join-Path $data "host\text-$Asset.tsv"
$work = Join-Path ([IO.Path]::GetTempPath()) "tufu-text-$Asset"
New-Item -ItemType Directory -Force -Path $work | Out-Null
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Result($operation, $type) { $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation)); [void]$task.Wait(); $task.Result }
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]::new($Language))
if (-not $engine) { throw "Windows has no text reader for $Language. Add the language in Windows settings." }
$length = [double]::Parse((& ffprobe -v error -show_entries format=duration -of csv=p=0 $film.FullName), [Globalization.CultureInfo]::InvariantCulture)
$culture = [Globalization.CultureInfo]::InvariantCulture
$rate = 2.5; $piece = 120
$writer = New-Object IO.StreamWriter("$out.part", $false, (New-Object Text.UTF8Encoding $false))
try {
  for ($start = 0; $start -lt $length; $start += $piece) {
    Get-ChildItem $work -Filter "*.jpg" | Remove-Item -Force
    $filter = "fps=$($rate.ToString($culture)),crop=iw:ih*$(($Bottom - $Top) / 100.0):0:ih*$($Top / 100.0),scale=1200:-2"
    & ffmpeg -v error -y -ss $start -t $piece -i $film.FullName -an -sn -vf $filter -q:v 3 (Join-Path $work "%05d.jpg")
    if ($LASTEXITCODE -ne 0) { throw "The pictures of the video could not be read" }
    foreach ($file in [IO.Directory]::GetFiles($work, "*.jpg") | Sort-Object) {
      $stored = Wait-Result ([Windows.Storage.StorageFile]::GetFileFromPathAsync($file)) ([Windows.Storage.StorageFile])
      $stream = Wait-Result ($stored.OpenAsync(0)) ([Windows.Storage.Streams.IRandomAccessStream])
      $decoder = Wait-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
      $bitmap = Wait-Result ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
      $text = (Wait-Result ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])).Text
      $bitmap.Dispose(); $stream.Dispose()
      $at = $start + ([int][IO.Path]::GetFileNameWithoutExtension($file) - 1) / $rate
      $writer.WriteLine($at.ToString("0.00", $culture) + "`t" + ($text -replace "\s+", " "))
    }
    $writer.Flush()
  }
  $writer.Close()
  Move-Item -Force "$out.part" $out
} finally {
  $writer.Dispose()
  Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
}
