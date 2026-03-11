from dataclasses import dataclass
from threading import Lock

from app.schemas import JobStatus


@dataclass
class JobRecord:
    job_id: str
    status: JobStatus
    source_mode: str
    music_volume: float
    workspace_dir: str
    output_path: str | None = None
    message: str | None = None
    dance_video_path: str | None = None
    music_audio_path: str | None = None
    reference_video_path: str | None = None
    blur_others: bool = False
    alignment_offset_seconds: float | None = None
    alignment_confidence: float | None = None


class JobStore:
    def __init__(self) -> None:
        self._lock = Lock()
        self._items: dict[str, JobRecord] = {}

    def add(self, record: JobRecord) -> None:
        with self._lock:
            self._items[record.job_id] = record

    def get(self, job_id: str) -> JobRecord | None:
        with self._lock:
            return self._items.get(job_id)

    def update(self, job_id: str, **values: object) -> JobRecord | None:
        with self._lock:
            record = self._items.get(job_id)
            if not record:
                return None
            for key, value in values.items():
                setattr(record, key, value)
            return record
