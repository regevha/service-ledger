# Offline Windows OCR for an image-only page. PNG bytes arrive on stdin.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() |
    Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 } |
    Select-Object -First 1
function Wait-WinOperation($Operation, $ResultType) {
    $task = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
    $task.GetAwaiter().GetResult()
}
$stream = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]::new()
$inputStream = [Console]::OpenStandardInput()
$outputStream = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForWrite($stream)
$inputStream.CopyTo($outputStream)
$outputStream.Flush()
$stream.Seek(0)
$decoderType = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$decoder = Wait-WinOperation ($decoderType::CreateAsync($stream)) $decoderType
$bitmap = Wait-WinOperation ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime])
$engine = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]::TryCreateFromUserProfileLanguages()
if (!$engine) { throw 'No installed OCR engine' }
$result = Wait-WinOperation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime])
$line = 0
$words = foreach ($row in $result.Lines) {
    foreach ($word in $row.Words) {
        $r = $word.BoundingRect
        @{text=$word.Text; line=$line; x=$r.X/$bitmap.PixelWidth; y=$r.Y/$bitmap.PixelHeight; w=$r.Width/$bitmap.PixelWidth; h=$r.Height/$bitmap.PixelHeight}
    }
    $line++
}
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
ConvertTo-Json -InputObject @($words) -Compress
