param([int]$First=1,[int]$Last=33)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
$asTask=([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function AwaitOp($op,$type) { $t=$asTask.MakeGenericMethod($type).Invoke($null,@($op)); $t.Wait(); $t.Result }
$root=(Get-Location).Path
$out=Join-Path $root 'PA_Agent/research/pa_rebuild_v2/transcripts'
New-Item -ItemType Directory -Force $out | Out-Null
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$ff=Join-Path $root '_pydeps_new/imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe'
$coverage = [System.Collections.Generic.List[object]]::new()
$failed = 0
if ($First -lt 1 -or $Last -gt 33 -or $First -gt $Last) { throw 'Invalid episode range' }
for($n=$First;$n -le $Last;$n++) {
 $id='E{0:D2}' -f $n; $video=Get-ChildItem (Join-Path $root 'bili_downloads/collection') -Filter ('{0:D2}_*.mp4' -f $n) | Select-Object -First 1
 if(-not $video){Write-Output "MISSING $id"; $coverage.Add([ordered]@{episode=$id;status='missing_video';frames=0;errors=0}); $failed++; continue}
 $path=Join-Path $out ($id+'.jsonl')
 $dir=Join-Path $out ($id+'_frames')
 if ((Test-Path $path) -or ((Test-Path $dir) -and @(Get-ChildItem -LiteralPath $dir -Force).Count -gt 0)) { Write-Output "EXISTS $id"; $coverage.Add([ordered]@{episode=$id;status='existing_output_not_overwritten';frames=0;errors=0}); $failed++; continue }
 New-Item -ItemType Directory -Force $dir | Out-Null
 & $ff -hide_banner -loglevel error -i $video.FullName -vf 'fps=1/2,crop=iw:ih*0.22:0:ih*0.74,scale=iw*2:ih*2' (Join-Path $dir 'frame_%05d.jpg')
 if($LASTEXITCODE -ne 0){Write-Output "FFMPEG_FAILED $id $LASTEXITCODE"; $coverage.Add([ordered]@{episode=$id;status='ffmpeg_failed';ffmpeg_exit=$LASTEXITCODE;frames=0;errors=0}); $failed++; continue}
 $writer=[IO.StreamWriter]::new($path,$false,[Text.UTF8Encoding]::new($false)); $frames=Get-ChildItem $dir -Filter 'frame_*.jpg' | Sort-Object Name
 $count=0;$errors=0;$nonempty=0;$sw=[Diagnostics.Stopwatch]::StartNew()
 foreach($frame in $frames){
  $sec=([int]$frame.BaseName.Substring(6)-1)*2+1
  try {
   $f=AwaitOp ([Windows.Storage.StorageFile]::GetFileFromPathAsync($frame.FullName)) ([Windows.Storage.StorageFile]);$s=AwaitOp ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]);$dec=AwaitOp ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder]);$bmp=AwaitOp ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]);$res=AwaitOp ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult]);$text=$res.Text; $s.Dispose();$bmp.Dispose()
   $obj=[ordered]@{sample_seconds=$sec;interval_seconds=2;text=$text;source='burned_in_frame_ocr';verified_audio=$false;confidence='unscored; OCR may omit or misrecognize speech'}
  } catch {$errors++;$obj=[ordered]@{sample_seconds=$sec;interval_seconds=2;text='';error=$_.Exception.Message;source='burned_in_frame_ocr';verified_audio=$false}}
  $writer.WriteLine(($obj | ConvertTo-Json -Compress));$count++; if ($obj.text) { $nonempty++ }
 }
 $writer.Close();$sw.Stop(); Write-Output "DONE $id frames=$count errors=$errors ocr_seconds=$($sw.Elapsed.TotalSeconds) output=$path"
 $status=if ($count -eq 0 -or $errors -gt 0 -or $nonempty -eq 0) {'incomplete'} else {'sampled_unverified'}
 if ($status -eq 'incomplete') { $failed++ }
 $coverage.Add([ordered]@{episode=$id;status=$status;frames=$count;errors=$errors;nonempty_samples=$nonempty;first_sample_seconds=if($count){1}else{$null};last_sample_seconds=if($count){1+2*($count-1)}else{$null};interval_seconds=2;timestamps_verified=$false;audio_verified=$false;output=$path})
 # Preserve generated frames until the caller explicitly reviews cleanup.

}
$manifest=Join-Path $out ('coverage_{0:D2}_{1:D2}_{2}.json' -f $First,$Last,[guid]::NewGuid().ToString('N'))
[ordered]@{requested_first=$First;requested_last=$Last;failed=$failed;episodes=@($coverage.ToArray());note='OCR samples only, timing and speech not verified'} | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $manifest -Encoding UTF8
Write-Output "COVERAGE $manifest failures=$failed"
if ($failed -gt 0 -or $coverage.Count -eq 0) { exit 1 }
exit 0
