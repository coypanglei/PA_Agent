param([int]$First=1,[int]$Last=33)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type -AssemblyName System.Drawing
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
$asTask=([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function AwaitOp($op,$type){$t=$asTask.MakeGenericMethod($type).Invoke($null,@($op));$t.Wait();$t.Result}
$root=(Get-Location).Path
$out=Join-Path $root 'PA_Agent/research/pa_rebuild_v2/video_transcripts'
New-Item -ItemType Directory -Force $out | Out-Null
$ff=(Resolve-Path '_pydeps_new/imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe').Path
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$failed=0
for($ep=$First;$ep -le $Last;$ep++){
 $id='E{0:D2}' -f $ep;$path=Join-Path $out ($id+'.jsonl');if(Test-Path $path){Write-Output "EXISTS $id";$failed++;continue}
 $video=Get-ChildItem 'bili_downloads/collection' -Filter ('{0:D2}_*.mp4' -f $ep) | Select-Object -First 1;if(!$video){Write-Output "MISSING $id";$failed++;continue}
 $psi=New-Object Diagnostics.ProcessStartInfo;$psi.FileName=$ff;$psi.UseShellExecute=$false;$psi.RedirectStandardOutput=$true;$psi.RedirectStandardError=$true;$psi.Arguments='-hide_banner -loglevel error -i "'+$video.FullName+'" -an -vf "fps=1,crop=1280:160:0:530" -fps_mode passthrough -f rawvideo -pix_fmt bgra pipe:1'
 $p=[Diagnostics.Process]::Start($psi);$stream=$p.StandardOutput.BaseStream;$frameSize=1280*160*4;$writer=[IO.StreamWriter]::new($path,$false,[Text.UTF8Encoding]::new($false));$i=0;$errors=0;$nonempty=0;$timer=[Diagnostics.Stopwatch]::StartNew()
 try{while($true){
  $buf=New-Object byte[] $frameSize;$pos=0;while($pos -lt $frameSize){$n=$stream.Read($buf,$pos,$frameSize-$pos);if(!$n){break};$pos+=$n};if($pos -eq 0){break};if($pos -ne $frameSize){throw "partial frame $pos"}
  try{
  $bmp=[Drawing.Bitmap]::new(1280,160,[Drawing.Imaging.PixelFormat]::Format32bppArgb);$rect=New-Object Drawing.Rectangle 0,0,1280,160;$bits=$bmp.LockBits($rect,[Drawing.Imaging.ImageLockMode]::WriteOnly,[Drawing.Imaging.PixelFormat]::Format32bppArgb);[Runtime.InteropServices.Marshal]::Copy($buf,0,$bits.Scan0,$frameSize);$bmp.UnlockBits($bits);$ms=New-Object IO.MemoryStream;$bmp.Save($ms,[Drawing.Imaging.ImageFormat]::Png);$bmp.Dispose();$bytes=$ms.ToArray();$ms.Dispose()
  $ram=New-Object Windows.Storage.Streams.InMemoryRandomAccessStream;$net=[IO.WindowsRuntimeStreamExtensions]::AsStreamForWrite($ram);$net.Write($bytes,0,$bytes.Length);$net.Flush();$ram.Seek(0);$dec=AwaitOp ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($ram)) ([Windows.Graphics.Imaging.BitmapDecoder]);$soft=AwaitOp ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]);$res=AwaitOp ($engine.RecognizeAsync($soft)) ([Windows.Media.Ocr.OcrResult]);$text=$res.Text;$soft.Dispose();$net.Dispose();$ram.Dispose();if($text){$nonempty++}
  $row=[ordered]@{sample_time=$i;interval_seconds=1;text=$text;source='original_video_frame_ocr';timestamp_basis='fps filter output pts; actual source frame pts not captured';audio_verified=$false;confidence='unscored; one-second sampling can miss short captions; OCR may err'}
  }catch{$errors++;$row=[ordered]@{sample_time=$i;error=$_.Exception.Message;audio_verified=$false}}
  $writer.WriteLine(($row|ConvertTo-Json -Compress));$i++
 }}finally{$writer.Close();$stream.Close()}
 $p.WaitForExit();$err=$p.StandardError.ReadToEnd();$timer.Stop();Write-Output "DONE $id samples=$i nonempty=$nonempty errors=$errors exit=$($p.ExitCode) seconds=$($timer.Elapsed.TotalSeconds)";if($p.ExitCode -ne 0 -or !$i -or $errors){$failed++;Write-Output $err}
}
if($failed){exit 1}
