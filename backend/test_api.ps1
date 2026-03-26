$ErrorActionPreference='Stop'
$base='https://gcet--sam3-bg-remover-fastapi-app.modal.run'
$video='C:\Users\hites\Desktop\cvip\mini_project\sam3-bg-remover\video\videoplayback.mp4'
if(-not (Test-Path $video)){ throw "Missing video: $video" }

$form=@{
  file=Get-Item $video
  prompt='person'
  mode='transparent'
  fps='12'
  threshold='0.5'
}

$start=Invoke-RestMethod -Uri "$base/process" -Method Post -Form $form
$jobId=$start.job_id
Write-Output "JOB_ID=$jobId"

$final=$null
for($i=0; $i -lt 80; $i++){
  Start-Sleep -Seconds 5
  $s=Invoke-RestMethod -Uri "$base/status/$jobId" -Method Get
  $json=$s | ConvertTo-Json -Depth 8 -Compress
  Write-Output "POLL_$i=$json"
  if($s.status -ne 'processing'){ $final=$s; break }
}

if($null -eq $final){
  Write-Output "RESULT|$jobId|timeout"
  exit 0
}

if($final.status -ne 'completed'){
  Write-Output ("RESULT|"+$jobId+"|failed|"+$final.error)
  exit 0
}

$out='C:\Users\hites\Desktop\cvip\mini_project\sam3-bg-remover\video\output_'+$jobId+'.webm'
Invoke-WebRequest -Uri "$base/download/$jobId" -OutFile $out
$size=(Get-Item $out).Length
Write-Output "RESULT|$jobId|completed|saved=$out|bytes=$size"
