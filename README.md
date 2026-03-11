# Dance Auto-Music MVP API

FastAPI service for:

- create processing job
- upload dance video
- upload music audio **or** upload reference video and extract audio
- auto replace original noisy audio track
- detect noisy track from original dance video and auto-align uploaded music
- poll job status and download final video

Exported video is encoded as `H.264 (yuv420p) + AAC LC` for broad compatibility with common players.
If old output files were generated before this update, re-run processing to get compatible output.

## Requirements

- Python 3.10+
- ffmpeg and ffprobe available in `PATH`

## Run

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

If `ffmpeg` is newly installed via winget and not yet in current terminal PATH, restart terminal first.

## API

- `GET /health`
- `POST /v1/jobs` (json)
  - `source_mode`: `music_audio` or `reference_video`
  - `music_volume`: 0~2 (default 1.2)
- `POST /v1/jobs/{job_id}/files?kind=...` (multipart)
  - field name: `file`
  - `kind`: `dance_video` / `music_audio` / `reference_video`
- `POST /v1/jobs/{job_id}/start`
- `GET /v1/jobs/{job_id}`
  - includes `alignment_offset_seconds` and `alignment_confidence`
- `GET /v1/jobs/{job_id}/download`

## Example

```bash
curl -X POST "http://127.0.0.1:8000/v1/jobs" \
  -H "content-type: application/json" \
  -d "{\"source_mode\":\"reference_video\",\"music_volume\":0.9}"

curl -X POST "http://127.0.0.1:8000/v1/jobs/<job_id>/files?kind=dance_video" \
  -F "file=@./samples/dance.mp4"

curl -X POST "http://127.0.0.1:8000/v1/jobs/<job_id>/files?kind=reference_video" \
  -F "file=@./samples/reference.mp4"

curl -X POST "http://127.0.0.1:8000/v1/jobs/<job_id>/start"
```

## Mini Program MVP Client

- Client files are in `miniprogram/`.
- Update API host in `miniprogram/utils/config.js`.
- Import `miniprogram/` into WeChat DevTools.
- For real-device testing, backend must be accessible over HTTPS domain that is added to mini-program request domain whitelist.

### Mini Program end-to-end debug (not curl-only)

1. Start backend:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

2. Configure mini-program API host in `miniprogram/utils/config.js`:
  - DevTools on same PC: `http://127.0.0.1:8000`
  - Real device: use an HTTPS public domain (or HTTPS tunnel) mapped to your local `8000`

3. Open WeChat DevTools and import `miniprogram/` as project root.

4. In DevTools, open `pages/index/index` and test full flow:
  - Select dance video
  - Select reference video (or music audio)
  - Click "开始处理"
  - Wait for status to become `succeeded`
  - Click "保存结果到相册"

5. If mini-program request fails, check in this order:
  - `miniprogram/utils/config.js` host is correct
  - request domain whitelist includes your HTTPS domain (real device required)
  - backend terminal logs show `/v1/jobs` and `/v1/jobs/{id}/files` requests
  - `GET /v1/jobs/{id}` `message` contains ffmpeg or file format error details

### Why previous tests used backend calls

- CLI environment can directly run terminal/HTTP checks, but cannot directly operate WeChat DevTools UI interactions.
- So previous steps first validated server pipeline deterministically, then mini-program should be verified via DevTools/real-device with the steps above.

## Local Integration Debug

Run with reference-video extraction path:

```bash
powershell -ExecutionPolicy Bypass -File scripts/local_e2e.ps1
```

Run with direct music-audio path:

```bash
powershell -ExecutionPolicy Bypass -File scripts/local_e2e.ps1 -SourceMode music_audio
```
