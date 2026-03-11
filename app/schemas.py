from enum import Enum
from pydantic import BaseModel, Field


class JobStatus(str, Enum):
    queued = "queued"
    processing = "processing"
    succeeded = "succeeded"
    failed = "failed"


class JobResponse(BaseModel):
    job_id: str
    status: JobStatus
    message: str | None = None


class JobDetailResponse(JobResponse):
    source_mode: str
    music_volume: float = Field(ge=0.0, le=2.0)
    alignment_offset_seconds: float | None = None
    alignment_confidence: float | None = None
    output_path: str | None = None


class CreateJobRequest(BaseModel):
    source_mode: str = Field(pattern="^(music_audio|reference_video)$")
    music_volume: float = Field(default=1.2, ge=0.0, le=2.0)
    blur_others: bool = Field(default=False, description="Auto-blur non-main persons in the dance video")
