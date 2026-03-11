param(
    [string]$BaseUrl = "http://127.0.0.1:8000",
    [ValidateSet("reference_video", "music_audio")]
    [string]$SourceMode = "reference_video",
    [double]$MusicVolume = 0.9,
    [string]$DanceVideo = "samples/dance.mp4",
    [string]$ReferenceVideo = "samples/reference.mp4",
    [string]$MusicAudio = "samples/music.mp3"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $DanceVideo)) {
    throw "Dance video not found: $DanceVideo"
}

if ($SourceMode -eq "reference_video" -and -not (Test-Path $ReferenceVideo)) {
    throw "Reference video not found: $ReferenceVideo"
}

if ($SourceMode -eq "music_audio" -and -not (Test-Path $MusicAudio)) {
    throw "Music audio not found: $MusicAudio"
}

Write-Host "1) health"
$health = Invoke-RestMethod "$BaseUrl/health"
$health | ConvertTo-Json -Compress | Write-Host

Write-Host "2) create job"
$createBody = @{
    source_mode  = $SourceMode
    music_volume = $MusicVolume
} | ConvertTo-Json
$job = Invoke-RestMethod -Method Post -Uri "$BaseUrl/v1/jobs" -ContentType "application/json" -Body $createBody
$job | ConvertTo-Json -Compress | Write-Host
$jobId = $job.job_id

Write-Host "3) upload dance_video"
curl.exe -s -X POST "$BaseUrl/v1/jobs/$jobId/files?kind=dance_video" -F "file=@$DanceVideo" | Write-Host

if ($SourceMode -eq "reference_video") {
    Write-Host "4) upload reference_video"
    curl.exe -s -X POST "$BaseUrl/v1/jobs/$jobId/files?kind=reference_video" -F "file=@$ReferenceVideo" | Write-Host
}
else {
    Write-Host "4) upload music_audio"
    curl.exe -s -X POST "$BaseUrl/v1/jobs/$jobId/files?kind=music_audio" -F "file=@$MusicAudio" | Write-Host
}

Write-Host "5) start job"
$start = Invoke-RestMethod -Method Post -Uri "$BaseUrl/v1/jobs/$jobId/start"
$start | ConvertTo-Json -Compress | Write-Host

Write-Host "6) poll"
$status = ""
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Seconds 1
    $detail = Invoke-RestMethod -Uri "$BaseUrl/v1/jobs/$jobId"
    $status = $detail.status
    Write-Host "   poll[$i] status=$status message=$($detail.message)"
    if ($status -eq "succeeded" -or $status -eq "failed") {
        break
    }
}

if ($status -ne "succeeded") {
    throw "Job failed, final status=$status"
}

Write-Host "7) download"
New-Item -ItemType Directory -Force out | Out-Null
$outPath = Join-Path (Get-Location) "out/$jobId.mp4"
Invoke-WebRequest -Uri "$BaseUrl/v1/jobs/$jobId/download" -OutFile $outPath
Write-Host "Downloaded: $outPath"
