"""Blur non-main persons in dance videos using YOLOv8 person detection."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np


# ---------------------------------------------------------------------------
# Lazy model loading
# ---------------------------------------------------------------------------

_yolo_model = None


def _get_yolo_model():
    """Lazy-load YOLOv8n model (auto-downloads ~6 MB on first run)."""
    global _yolo_model
    if _yolo_model is None:
        from ultralytics import YOLO

        _yolo_model = YOLO("yolov8n.pt")
    return _yolo_model


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------


def _iou(box_a: np.ndarray, box_b: np.ndarray) -> float:
    """Compute IoU between two [x1, y1, x2, y2] boxes."""
    x1 = max(float(box_a[0]), float(box_b[0]))
    y1 = max(float(box_a[1]), float(box_b[1]))
    x2 = min(float(box_a[2]), float(box_b[2]))
    y2 = min(float(box_a[3]), float(box_b[3]))
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_a = (float(box_a[2]) - float(box_a[0])) * (float(box_a[3]) - float(box_a[1]))
    area_b = (float(box_b[2]) - float(box_b[0])) * (float(box_b[3]) - float(box_b[1]))
    union = area_a + area_b - inter
    return float(inter / union) if union > 0 else 0.0


def _find_main_dancer_index(
    boxes_xyxy: list[np.ndarray],
    frame_w: int,
    frame_h: int,
    prev_main_box: Optional[np.ndarray],
) -> int:
    """Select the main dancer among detected person boxes.

    Scoring strategy:
    - First frame (no tracking history): area 60% + centrality 40%
    - Subsequent frames: area 20% + centrality 10% + tracking IoU 70%
    """
    scores: list[float] = []
    cx, cy = frame_w / 2.0, frame_h / 2.0
    max_dist = (cx**2 + cy**2) ** 0.5

    for xyxy in boxes_xyxy:
        x1, y1, x2, y2 = float(xyxy[0]), float(xyxy[1]), float(xyxy[2]), float(xyxy[3])
        area = (x2 - x1) * (y2 - y1)
        area_score = area / (frame_w * frame_h) if (frame_w * frame_h) > 0 else 0.0

        box_cx = (x1 + x2) / 2.0
        box_cy = (y1 + y2) / 2.0
        dist = ((box_cx - cx) ** 2 + (box_cy - cy) ** 2) ** 0.5
        centrality = 1.0 - dist / max_dist if max_dist > 0 else 1.0

        tracking = 0.0
        if prev_main_box is not None:
            tracking = _iou(xyxy, prev_main_box)

        if prev_main_box is not None:
            score = area_score * 0.2 + centrality * 0.1 + tracking * 0.7
        else:
            score = area_score * 0.6 + centrality * 0.4
        scores.append(score)

    return int(np.argmax(scores))


# ---------------------------------------------------------------------------
# Core blur function
# ---------------------------------------------------------------------------

BLUR_KSIZE = 99  # Gaussian kernel size (must be odd)
BLUR_SIGMA = 30  # Gaussian sigma


def blur_other_persons(
    input_video: Path,
    output_video: Path,
    *,
    on_progress: Optional[Callable[[int, int], None]] = None,
) -> None:
    """Process *input_video*: detect persons via YOLOv8n, keep the main
    dancer sharp, apply heavy Gaussian blur to every other detected person.

    The blurred video (without audio) is written to *output_video* via an
    ffmpeg pipe for proper H.264 encoding.

    Parameters
    ----------
    input_video : Path
        Source dance video.
    output_video : Path
        Destination path for the blurred video (no audio track).
    on_progress : callable, optional
        ``on_progress(current_frame, total_frames)`` called every 30 frames.
    """
    from app.media import require_binary

    require_binary("ffmpeg")
    model = _get_yolo_model()

    cap = cv2.VideoCapture(str(input_video))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video: {input_video}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0

    # Launch ffmpeg writer process
    ffmpeg_cmd = [
        "ffmpeg",
        "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "bgr24",
        "-s", f"{width}x{height}",
        "-r", str(fps),
        "-i", "pipe:0",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-preset", "veryfast",
        "-crf", "18",
        "-an",
        str(output_video),
    ]
    proc = subprocess.Popen(
        ffmpeg_cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )

    prev_main_box: Optional[np.ndarray] = None
    frame_idx = 0

    try:
        while True:
            ret, frame = cap.read()
            if not ret:
                break

            # Detect persons (COCO class 0)
            results = model(frame, classes=[0], conf=0.3, verbose=False)
            detections = results[0].boxes

            if detections is not None and len(detections) > 1:
                boxes_xyxy = [det.xyxy[0].cpu().numpy() for det in detections]
                main_idx = _find_main_dancer_index(boxes_xyxy, width, height, prev_main_box)
                prev_main_box = boxes_xyxy[main_idx].copy()

                for i, xyxy in enumerate(boxes_xyxy):
                    if i == main_idx:
                        continue
                    x1, y1, x2, y2 = int(xyxy[0]), int(xyxy[1]), int(xyxy[2]), int(xyxy[3])
                    x1, y1 = max(0, x1), max(0, y1)
                    x2, y2 = min(width, x2), min(height, y2)
                    if x2 > x1 and y2 > y1:
                        roi = frame[y1:y2, x1:x2]
                        blurred = cv2.GaussianBlur(roi, (BLUR_KSIZE, BLUR_KSIZE), BLUR_SIGMA)
                        frame[y1:y2, x1:x2] = blurred

            elif detections is not None and len(detections) == 1:
                prev_main_box = detections[0].xyxy[0].cpu().numpy().copy()

            assert proc.stdin is not None
            proc.stdin.write(frame.tobytes())
            frame_idx += 1

            if on_progress and total_frames > 0 and frame_idx % 30 == 0:
                on_progress(frame_idx, total_frames)

    finally:
        cap.release()
        if proc.stdin:
            proc.stdin.close()
        proc.wait()

    if proc.returncode != 0:
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        raise RuntimeError(f"ffmpeg blur encoding failed: {stderr_bytes.decode(errors='replace')[:500]}")
