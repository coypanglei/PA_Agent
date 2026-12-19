param([int]$First=1,[int]$Last=1)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type -AssemblyName System.Drawing
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
$asTask=([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function AwaitOp($op,$type) { $t=$asTask.MakeGenericMethod($type).Invoke($null,@($op)); $t.Wait(); $t.Result }
$root=(Get-Location).Path
$out=Join-Path $root 'PA_Agent/research/pa_rebuild_v2/storyboard_transcripts'
New-Item -ItemType Directory -Force $out | Out-Null
$indexes=Get-Content -Raw -Encoding UTF8 (Join-Path $root 'PA_Agent/research/pa_rebuild_v2/storyboard_indexes.json') | ConvertFrom-Json
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$failed=0
for($n=$First;$n -le $Last;$n++) {
 $id='E{0:D2}' -f $n; $output=Join-Path $out ($id+'.jsonl'); if(Test-Path $output){Write-Output "EXISTS $id"; $failed++;continue}
 $data=$indexes.episodes | Where-Object {$_.no -eq $n}; $sheets=Get-ChildItem (Join-Path $root ('notes/'+$id+'/storyboards')) -Filter 'sheet_*.jpg' | Sort-Object Name
 if(!$sheets -or !$data.index){Write-Output "MISSING $id"; $failed++;continue}
 $writer=[IO.StreamWriter]::new($output,$false,[Text.UTF8Encoding]::new($false));$count=0;$errors=0;$nonempty=0;$sw=[Diagnostics.Stopwatch]::StartNew()
 try {
 foreach($sheet in $sheets){
  $sheetNo=[int]$sheet.BaseName.Substring(6); $image=[Drawing.Bitmap]::FromFile($sheet.FullName)
  try {
  for($i=0;$i -lt 100;$i++){
   $tile=($sheetNo-1)*100+$i
   if($tile -ge $data.index.Count){break}
   $bmp=New-Object Drawing.Bitmap 960,200
   $g=[Drawing.Graphics]::FromImage($bmp)
   $src=New-Object Drawing.Rectangle (($i%10)*480),( [math]::Floor($i/10)*270+185),480,85
   $dest=New-Object Drawing.Rectangle 0,0,960,200
   $g.DrawImage($image,$dest,$src,[Drawing.GraphicsUnit]::Pixel);$g.Dispose()
   $ms=New-Object IO.MemoryStream; $bmp.Save($ms,[Drawing.Imaging.ImageFormat]::Png);$bmp.Dispose();$bytes=$ms.ToArray();$ms.Dispose()
   try {
    $stream=New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
    $net=[System.IO.WindowsRuntimeStreamExtensions]::AsStreamForWrite($stream);$net.Write($bytes,0,$bytes.Length);$net.Flush();$stream.Seek(0)
    $decoder=AwaitOp ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder]);$soft=AwaitOp ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]);$res=AwaitOp ($engine.RecognizeAsync($soft)) ([Windows.Media.Ocr.OcrResult]);$text=$res.Text;$soft.Dispose();$net.Dispose();$stream.Dispose()
    $record=[ordered]@{episode=$id;sheet=$sheet.Name;tile_zero_based=$tile;tile_in_sheet_zero_based=$i;raw_index_same_position=$data.index[$tile];time_mapping_verified=$false;text=$text;source='storyboard_crop_ocr';audio_verified=$false;confidence='unscored; sparse still image OCR may miss speech and misrecognize text'}
    if($text){$nonempty++}
   }catch{$errors++;$record=[ordered]@{episode=$id;sheet=$sheet.Name;tile_zero_based=$tile;error=$_.Exception.Message;time_mapping_verified=$false;audio_verified=$false}}
   $writer.WriteLine(($record | ConvertTo-Json -Compress));$count++
  }
  }finally{$image.Dispose()}
 }
 }finally{$writer.Close()}
 $sw.Stop();Write-Output "DONE $id count=$count nonempty=$nonempty errors=$errors seconds=$($sw.Elapsed.TotalSeconds)";if(!$count -or $errors){$failed++}
}
if($failed){exit 1}
