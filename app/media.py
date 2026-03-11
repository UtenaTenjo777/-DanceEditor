import wave
import shutil
import subprocess
from pathlib import Path

import numpy as np


def require_binary(name: str) -> None:
    if not shutil.which(name):
        raise RuntimeError(f"Missing required binary: {name}")


def run_cmd(args: list[str]) -> None:
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode != 0:
        stderr = result.stderr.strip()
        raise RuntimeError(stderr or "Unknown ffmpeg error")


def get_duration_seconds(video_path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "ffprobe failed")
    return float(result.stdout.strip())


def extract_audio_from_video(reference_video: Path, target_audio: Path) -> None:
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(reference_video),
            "-vn",
            "-ac",
            "2",
            "-ar",
            "44100",
            str(target_audio),
        ]
    )


def extract_mono_wav_for_matching(source_media: Path, target_wav: Path) -> None:
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(source_media),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "11025",
            "-sample_fmt",
            "s16",
            str(target_wav),
        ]
    )


def _load_wav_signal(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wav_file:
        sample_rate = wav_file.getframerate()
        channels = wav_file.getnchannels()
        frames = wav_file.readframes(wav_file.getnframes())
    samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32)
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples, sample_rate


def _signal_envelope(signal: np.ndarray, block_size: int = 512) -> np.ndarray:
    if signal.size == 0:
        return np.zeros(1, dtype=np.float32)
    abs_signal = np.abs(signal)
    frame_count = abs_signal.size // block_size
    if frame_count <= 0:
        return np.array([float(abs_signal.mean())], dtype=np.float32)
    trimmed = abs_signal[: frame_count * block_size]
    return trimmed.reshape(frame_count, block_size).mean(axis=1)


def detect_noisy_track_present(mono_wav: Path) -> bool:
    signal, _ = _load_wav_signal(mono_wav)
    if signal.size == 0:
        return False
    rms = float(np.sqrt(np.mean(np.square(signal / 32768.0))))
    return rms > 0.003


def estimate_alignment_offset_seconds(noisy_wav: Path, music_wav: Path) -> tuple[float, float]:
    noisy_signal, sample_rate_noisy = _load_wav_signal(noisy_wav)
    music_signal, sample_rate_music = _load_wav_signal(music_wav)

    if noisy_signal.size < 2048 or music_signal.size < 2048:
        return 0.0, 0.0
    if sample_rate_noisy != sample_rate_music:
        return 0.0, 0.0

    block_size = 512
    noisy_env = _signal_envelope(noisy_signal, block_size=block_size)
    music_env = _signal_envelope(music_signal, block_size=block_size)

    if noisy_env.size < 8 or music_env.size < 8:
        return 0.0, 0.0

    noisy_norm = (noisy_env - noisy_env.mean()) / (noisy_env.std() + 1e-6)
    music_norm = (music_env - music_env.mean()) / (music_env.std() + 1e-6)

    correlation = np.correlate(noisy_norm, music_norm, mode="full") / max(music_norm.size, 1)
    peak_index = int(np.argmax(correlation))
    lag_frames = peak_index - (music_norm.size - 1)
    lag_seconds = lag_frames * block_size / sample_rate_noisy

    peak_value = float(correlation[peak_index])
    confidence = max(0.0, min(1.0, (peak_value + 1.0) / 2.0))
    return lag_seconds, confidence


def prepare_music_for_video(
    music_source: Path,
    video_duration: float,
    volume: float,
    alignment_offset_seconds: float,
    output_audio: Path,
) -> None:
    fade_out_start = max(video_duration - 0.5, 0.0)
    input_seek = max(-alignment_offset_seconds, 0.0)
    delay_ms = int(max(alignment_offset_seconds, 0.0) * 1000)

    filters: list[str] = []
    if delay_ms > 0:
        filters.append(f"adelay={delay_ms}|{delay_ms}")
    filters.extend(
        [
            "loudnorm=I=-14:TP=-1.5:LRA=11",
            "afade=t=in:st=0:d=0.4",
            f"afade=t=out:st={fade_out_start:.3f}:d=0.5",
            f"volume={volume:.2f}",
        ]
    )
    audio_filter = ",".join(filters)

    args = [
        "ffmpeg",
        "-y",
        "-stream_loop",
        "-1",
    ]
    if input_seek > 0:
        args.extend(["-ss", f"{input_seek:.3f}"])
    args.extend(
        [
            "-i",
            str(music_source),
            "-t",
            f"{video_duration:.3f}",
            "-af",
            audio_filter,
            "-ac",
            "2",
            "-ar",
            "44100",
            str(output_audio),
        ]
    )
    run_cmd(
        args
    )


def merge_video_with_music(video_path: Path, music_path: Path, output_video: Path) -> None:
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-i",
            str(music_path),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-profile:v",
            "high",
            "-level:v",
            "4.1",
            "-preset",
            "veryfast",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(output_video),
        ]
    )
