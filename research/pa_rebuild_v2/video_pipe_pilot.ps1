$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type -AssemblyName System.Drawing
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
$asTask=([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function AwaitOp($op,$type){$t=$asTask.MakeGenericMethod($type).Invoke($null,@($op));$t.Wait();$t.Result}
$video=Get-ChildItem 'bili_downloads/collection' -Filter '01_*.mp4' | Select-Object -First 1
$ff=(Resolve-Path '_pydeps_new/imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe').Path
$psi=New-Object Diagnostics.ProcessStartInfo; $psi.FileName=$ff;$psi.UseShellExecute=$false;$psi.RedirectStandardOutput=$true;$psi.RedirectStandardError=$true;$psi.Arguments='-hide_banner -loglevel error -i "'+$video.FullName+'" -vf "select=not(mod(n\,60)),crop=1280:160:0:530,scale=1280:160" -frames:v 3 -fps_mode passthrough -f rawvideo -pix_fmt bgra pipe:1'
$p=[Diagnostics.Process]::Start($psi);$stream=$p.StandardOutput.BaseStream;$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages();$frameSize=1280*160*4
for($i=0;$i -lt 3;$i++){
 $buf=New-Object byte[] $frameSize;$pos=0;while($pos -lt $frameSize){$n=$stream.Read($buf,$pos,$frameSize-$pos);if(!$n){$p.WaitForExit(); $err=$p.StandardError.ReadToEnd(); throw "EOF after $pos bytes; ffmpeg exit $($p.ExitCode): $err"};$pos+=$n}
 $bmp=[Drawing.Bitmap]::new(1280,160,[Drawing.Imaging.PixelFormat]::Format32bppArgb);$rect=New-Object Drawing.Rectangle 0,0,1280,160;$bits=$bmp.LockBits($rect,[Drawing.Imaging.ImageLockMode]::WriteOnly,[Drawing.Imaging.PixelFormat]::Format32bppArgb);[Runtime.InteropServices.Marshal]::Copy($buf,0,$bits.Scan0,$frameSize);$bmp.UnlockBits($bits);$ms=New-Object IO.MemoryStream;$bmp.Save($ms,[Drawing.Imaging.ImageFormat]::Png);$bmp.Dispose();$bytes=$ms.ToArray();$ms.Dispose()
 $ram=New-Object Windows.Storage.Streams.InMemoryRandomAccessStream;$net=[IO.WindowsRuntimeStreamExtensions]::AsStreamForWrite($ram);$net.Write($bytes,0,$bytes.Length);$net.Flush();$ram.Seek(0);$dec=AwaitOp ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($ram)) ([Windows.Graphics.Imaging.BitmapDecoder]);$soft=AwaitOp ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]);$res=AwaitOp ($engine.RecognizeAsync($soft)) ([Windows.Media.Ocr.OcrResult]);Write-Output (([ordered]@{frame_number=$i*60;nominal_seconds=$i*2;text=$res.Text;timestamp_verified=$false;audio_verified=$false}|ConvertTo-Json -Compress));$soft.Dispose();$net.Dispose();$ram.Dispose()
}
$p.WaitForExit();$err=$p.StandardError.ReadToEnd();if($p.ExitCode -ne 0){throw "ffmpeg exit $($p.ExitCode): $err"}
