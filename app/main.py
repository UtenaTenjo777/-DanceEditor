import shutil
import uuid
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.blur import blur_other_persons
from app.media import (
    detect_noisy_track_present,
    estimate_alignment_offset_seconds,
    extract_audio_from_video,
    extract_mono_wav_for_matching,
    get_duration_seconds,
    merge_video_with_music,
    prepare_music_for_video,
    require_binary,
)
from app.schemas import CreateJobRequest, JobDetailResponse, JobResponse, JobStatus
from app.store import JobRecord, JobStore


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Dance Auto-Music MVP API", version="0.1.0")
store = JobStore()


def save_upload(file: UploadFile, target_path: Path) -> None:
    with target_path.open("wb") as out_file:
        shutil.copyfileobj(file.file, out_file)


def process_job(job_id: str) -> None:
    record = store.update(job_id, status=JobStatus.processing, message="Processing started")
    if not record:
        return
    job_dir = Path(record.workspace_dir)
    work_dir = job_dir / "work"
    output_dir = job_dir / "output"
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        require_binary("ffmpeg")
        require_binary("ffprobe")

        if not record.dance_video_path:
            raise RuntimeError("dance_video is missing")
        dance_video_path = Path(record.dance_video_path)
        music_audio_path = Path(record.music_audio_path) if record.music_audio_path else None
        reference_video_path = Path(record.reference_video_path) if record.reference_video_path else None

        if music_audio_path:
            source_audio = music_audio_path
        elif reference_video_path:
            source_audio = work_dir / "extracted_from_reference.m4a"
            extract_audio_from_video(reference_video_path, source_audio)
        else:
            raise RuntimeError("Either music_audio or reference_video must be provided")

        alignment_offset = 0.0
        alignment_confidence = 0.0
        dance_noisy_match_wav = work_dir / "dance_noisy_match.wav"
        source_match_wav = work_dir / "source_match.wav"

        try:
            extract_mono_wav_for_matching(dance_video_path, dance_noisy_match_wav)
            extract_mono_wav_for_matching(source_audio, source_match_wav)
            noisy_track_present = detect_noisy_track_present(dance_noisy_match_wav)
            if noisy_track_present:
                alignment_offset, alignment_confidence = estimate_alignment_offset_seconds(
                    dance_noisy_match_wav,
                    source_match_wav,
                )
                if alignment_confidence >= 0.6:
                    alignment_offset = max(-2.0, min(2.0, alignment_offset))
                else:
                    alignment_offset = 0.0
        except Exception:
            alignment_offset = 0.0
            alignment_confidence = 0.0

        # --- Blur other persons (optional) ---
        if record.blur_others:
            store.update(job_id, message="Blurring other persons...")
            blurred_video = work_dir / "blurred_dance.mp4"

            def _blur_progress(current: int, total: int) -> None:
                pct = int(current / total * 100) if total else 0
                store.update(job_id, message=f"Blurring: {pct}%")

            blur_other_persons(
                dance_video_path,
                blurred_video,
                on_progress=_blur_progress,
            )
            dance_video_path = blurred_video

        duration = get_duration_seconds(dance_video_path)
        prepared_music = work_dir / "prepared_music.m4a"
        prepare_music_for_video(
            music_source=source_audio,
            video_duration=duration,
            volume=record.music_volume,
            alignment_offset_seconds=alignment_offset,
            output_audio=prepared_music,
        )

        output_video = output_dir / "final.mp4"
        merge_video_with_music(dance_video_path, prepared_music, output_video)

        store.update(
            job_id,
            status=JobStatus.succeeded,
            output_path=str(output_video),
            alignment_offset_seconds=alignment_offset,
            alignment_confidence=alignment_confidence,
            message=f"Completed (alignment_offset={alignment_offset:.3f}s, confidence={alignment_confidence:.2f})",
        )
    except Exception as exc:
        store.update(job_id, status=JobStatus.failed, message=str(exc))


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/jobs", response_model=JobResponse)
def create_job(request: CreateJobRequest) -> JobResponse:
    job_id = uuid.uuid4().hex
    job_dir = DATA_DIR / job_id
    input_dir = job_dir / "input"
    input_dir.mkdir(parents=True, exist_ok=True)

    store.add(
        JobRecord(
            job_id=job_id,
            status=JobStatus.queued,
            source_mode=request.source_mode,
            music_volume=request.music_volume,
            blur_others=request.blur_others,
            workspace_dir=str(job_dir),
            message="Job created; upload files and start",
        )
    )
    return JobResponse(job_id=job_id, status=JobStatus.queued, message="Job created")


@app.post("/v1/jobs/{job_id}/files", response_model=JobResponse)
def upload_job_file(job_id: str, kind: str, file: UploadFile = File(...)) -> JobResponse:
    record = store.get(job_id)
    if not record:
        raise HTTPException(status_code=404, detail="Job not found")
    if not file.filename:
        raise HTTPException(status_code=400, detail="file is required")
    if kind not in {"dance_video", "music_audio", "reference_video"}:
        raise HTTPException(status_code=400, detail="kind must be one of dance_video/music_audio/reference_video")

    input_dir = Path(record.workspace_dir) / "input"
    input_dir.mkdir(parents=True, exist_ok=True)
    target_path = input_dir / f"{kind}_{file.filename}"
    save_upload(file, target_path)

    updates: dict[str, object] = {"message": f"Uploaded {kind}"}
    if kind == "dance_video":
        updates["dance_video_path"] = str(target_path)
    elif kind == "music_audio":
        updates["music_audio_path"] = str(target_path)
        updates["reference_video_path"] = None
    elif kind == "reference_video":
        updates["reference_video_path"] = str(target_path)
        updates["music_audio_path"] = None

    store.update(job_id, **updates)
    return JobResponse(job_id=job_id, status=record.status, message=f"Uploaded {kind}")


@app.post("/v1/jobs/{job_id}/start", response_model=JobResponse)
def start_job(job_id: str, background_tasks: BackgroundTasks) -> JobResponse:
    record = store.get(job_id)
    if not record:
        raise HTTPException(status_code=404, detail="Job not found")
    if record.status == JobStatus.processing:
        raise HTTPException(status_code=409, detail="Job already processing")
    if record.status == JobStatus.succeeded:
        return JobResponse(job_id=job_id, status=record.status, message="Already completed")
    if not record.dance_video_path:
        raise HTTPException(status_code=400, detail="dance_video is missing")
    if record.source_mode == "music_audio" and not record.music_audio_path:
        raise HTTPException(status_code=400, detail="music_audio is missing")
    if record.source_mode == "reference_video" and not record.reference_video_path:
        raise HTTPException(status_code=400, detail="reference_video is missing")

    store.update(job_id, status=JobStatus.queued, message="Queued for processing")
    background_tasks.add_task(process_job, job_id)
    return JobResponse(job_id=job_id, status=JobStatus.queued, message="Queued for processing")


@app.get("/v1/jobs/{job_id}", response_model=JobDetailResponse)
def get_job(job_id: str) -> JobDetailResponse:
    record = store.get(job_id)
    if not record:
        raise HTTPException(status_code=404, detail="Job not found")
    return JobDetailResponse(
        job_id=record.job_id,
        status=record.status,
        message=record.message,
        source_mode=record.source_mode,
        music_volume=record.music_volume,
        alignment_offset_seconds=record.alignment_offset_seconds,
        alignment_confidence=record.alignment_confidence,
        output_path=record.output_path,
    )


@app.get("/v1/jobs/{job_id}/download")
def download_result(job_id: str) -> FileResponse:
    record = store.get(job_id)
    if not record:
        raise HTTPException(status_code=404, detail="Job not found")
    if record.status != JobStatus.succeeded or not record.output_path:
        raise HTTPException(status_code=409, detail="Job is not completed")
    output = Path(record.output_path)
    if not output.exists():
        raise HTTPException(status_code=410, detail="Output file expired")
    return FileResponse(output, media_type="video/mp4", filename=f"{job_id}.mp4")
