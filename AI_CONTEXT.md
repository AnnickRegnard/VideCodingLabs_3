# AI_CONTEXT – S2 MPEG-4 Lab

Context for AI coding agents working in this repo. It describes what the code
does **today**. Where something is a rule for new work, it says so.

## 1. Project

- FastAPI "JPEG as a Service" from Practice 1 (title `practice1`, `app/main.py`),
  now extended in the S2 MPEG-4 lab with video endpoints (one endpoint per exercise).
- Python only. PEP 8, commented code, docstrings. When code is copied or adapted
  from a source, cite the URL in a comment next to it.
- Existing endpoints: `GET /health`, `GET /`, `POST /color/rgb-to-yuv`,
  `POST /image/resize`, `POST /image/chroma`, `POST /jpeg/encode`, `POST /battle`,
  `GET /version`, `GET /video/list`, `POST /video/resolution`, `POST /video/chroma`,
  `POST /video/chroma/compare`, `GET /video/info`, `POST /video/bbb-container`,
  `GET /video/tracks`, `POST /video/motion-vectors`, `POST /video/yuv-histogram`,
  `GET /video/gop`, `POST /video/gop-compare`, `GET /video/audio-tracks`
  (all video routes are in `app/routers/video.py`).
- Layout: `app/` (main, `routers/`, `schemas.py`, `limits.py`, `errors.py`),
  `services/` (S1 code + `ffmpeg_client.py`), `ffmpeg_worker.py`, `tests/`.

## 2. Architecture

Two containers on the `practice1-network` bridge network (`docker-compose.yml`):

- **api** (`Dockerfile`, python:3.11-slim-bookworm, multi-stage): uvicorn on
  port 8000, published on `127.0.0.1:8000` only. Env: `FFMPEG_SERVICE_URL=http://ffmpeg:8080`,
  `SHARED_DATA_DIR=/data`. Starts after the worker is healthy.
- **ffmpeg** (`Dockerfile.ffmpeg`, debian:bookworm-slim + ffmpeg + python3):
  runs `ffmpeg_worker.py`, a `ThreadingHTTPServer` on port 8080, exposed only
  inside the network.
- Both mount the named volume `shared_data` at `/data`.

Request flow: client uploads to the API → the router validates and decodes the
upload → `services/ffmpeg_client.py` writes an input file with a uuid name into
`/data` → POSTs a small JSON (file names + validated numbers) to a fixed worker
operation → the worker builds and runs the ffmpeg command, writes the output to
`/data`, answers `{"success": true}` → the client reads the output, deletes
exactly the files it created, and the router returns the result.

## 3. How we call FFmpeg

- **Only through the worker.** The API image has no ffmpeg binary. (The old S1
  helpers `services/color.py: ColorTranslator.resize` and `services/dwt.py:
  ffmpeg_metric` shell out to ffmpeg with `shell=True`; they are legacy, not used
  by the API, and must not be used or copied.)
- Worker operations today (all `POST`, JSON body; plus `GET/POST /health`):
  - `/resize` – `scale` int 1..16384, output `.png`
  - `/chroma` – `subsampling` in `4:4:4 | 4:2:2 | 4:2:0`, output `.png`
  - `/encode/jpeg` – `q` int 2..31, output `.jpg/.jpeg`
  - `/encode/jpeg2000` – `compression_level` int 1..100000, output `.jp2`
  - `/metrics` – PSNR + SSIM of `distorted_file` vs `reference_file` (parsed in the worker)
  - `/video/resize` – `input_video` from `/videos`, output `.mp4` (section 5)
  - `/video/chroma` – `subsampling` in `4:4:4 | 4:2:2 | 4:2:0`, output `.mp4`, then a
    fixed ffprobe of the output; returns pix_fmt/size/frames/duration (section 5)
  - `/video/probe` – `input_video` from `/videos`; fixed `ffprobe -show_format -show_streams`
    JSON, returned as `{"probe": {"format", "streams"}}` without `format.filename` (section 5)
  - `/video/bbb-container` – `input_video`, `start`; 20 s cut + 3 audio tracks in one `.mp4` (section 5)
  - `/video/tracks`, `/video/audio-tracks` – `input_video`; fixed ffprobe, no output file (section 5)
  - `/video/motion-vectors`, `/video/yuv-histogram` – `input_video`, `start`, `duration` 1..10 s;
    fixed filter graph, output `.mp4` (section 5)
  - `/video/gop` – `input_video`, `start`, `duration` 1..10 s; ffprobe frame types/sizes
  - `/video/gop-encode` – `g` 1..300, `bf` 0..16, `start`, `duration` 1..10 s; x264 encode,
    output `.mp4`, then ffprobe of the output's frames (section 5)
- Every file name goes through `safe_path()`: plain names only, resolved inside
  `DATA_DIR`, symlink escapes rejected. The output extension is fixed by the operation.
- Every command gets `-protocol_whitelist file -max_pixels 25000000`; image
  outputs also get `-frames:v 1 -fs 50MB` (`OUTPUT_LIMITS`).
- There is **no generic `/run` endpoint** (removed in P1 Ex 10, a test checks it
  returns 404). There must never be one again, nor any parameter that passes raw
  ffmpeg arguments or filter strings from the caller.
- **Rule for new FFmpeg features:** add (1) a new fixed operation in
  `ffmpeg_worker.py` with whitelisted/int-validated parameters, (2) a method in
  `services/ffmpeg_client.py` that calls it, (3) an API router in `app/routers/`
  registered in `app/main.py`.
- Note: `resize`/`chroma` in the client fall back to local Pillow/numpy code if
  the worker is unreachable; `/battle` returns 503 instead. Video operations
  cannot have a local fallback (no ffmpeg in the API).

## 4. Security and limits in place (new endpoints must respect them)

API (`app/limits.py`, `app/errors.py`, `app/main.py`):
- Uploads ≤ 20 MB (`BodySizeLimitMiddleware` + `open_upload_image`); `/color/*` JSON ≤ 512 KB.
- Images ≤ 25 MP (Pillow bomb warning turned into an error); `/jpeg/encode` ≤ 1 MP.
- CPU-heavy routes are plain `def` (threadpool) and wrapped in `@image_job`:
  max 4 concurrent jobs, 503 after 60 s wait.
- Errors: `public_error()` logs details and returns a fixed message; 422 answers
  do not echo the input. Never return stderr, paths or commands to the client.

Worker (`ffmpeg_worker.py`):
- JSON body ≤ 64 KB, socket timeout 10 s, ffmpeg timeout 30 s, max 4 ffmpeg
  processes (503-style "busy" after 30 s), success/failure only in responses,
  details in `docker compose logs ffmpeg`.
- Video operations do not use `-frames:v 1` (images only); they are capped by
  a max duration, `-fs` and their own ffmpeg timeout instead (see section 5).

Containers: both run as non-root user `app` UID/GID 1000 (same in both images,
so either can delete the other's files in `/data`). Limits: api 1.5 GB / 2 CPU /
256 pids; ffmpeg 2 GB / 2 CPU / 512 pids.

## 5. Videos

- Big Buck Bunny is on the host in `./videos/` (`big_buck_bunny_720p_h264.mov`, plus
  outputs saved there by hand, e.g. `bbb_20s.mp4` from Ex 5, used by Ex 6–10). `videos/` and all video extensions are in
  `.gitignore` and `.dockerignore`: **never commit or bake a video into an image.**
- `./videos` is mounted read-only at `/videos` in **both** containers
  (env `VIDEOS_DIR=/videos`); outputs go to the shared volume `/data`.
- Source videos are passed by plain file name only: `safe_video_path()` in the
  worker and `resolve_video()` in `services/ffmpeg_client.py` (same rules as
  `safe_path()`, plus a video extension). `GET /video/list` shows the names.
- Worker `/video/resize` (S2 Ex 2): even `width` 64..3840 / `height` 64..2160,
  `start` 0..86400 s, `duration` 1..30 s; H.264 veryfast + AAC MP4, `-fs 200MB`,
  ffmpeg timeout 90 s (`_run_ffmpeg(cmd, timeout=...)`), client HTTP timeout 120 s.
  The API returns the MP4 with `FileResponse` and deletes it in a background task.
- Worker `/video/chroma` (S2 Ex 3): same start/duration/name rules and limits as
  `/video/resize`; libx264 veryfast CRF 23 for every mode, `-an` (video only).
  `POST /video/chroma` returns the MP4; `POST /video/chroma/compare` runs the
  three modes one after the other and deletes each output once measured.
- Worker `/video/probe` (S2 Ex 4): no output file, ffprobe timeout 15 s, client HTTP
  timeout 30 s. `GET /video/info` summarises it with the pure functions in
  `services/video_info.py` (`summarize_probe`, `streams_of`; missing values → null).
  Reuse this operation for anything that only needs stream/format metadata.
- Worker `/video/bbb-container` (S2 Ex 5): ffprobe of the source (start + 20 ≤ duration,
  audio required), then fixed steps: x264 cut (no audio), AAC mono / MP3 stereo 96k / AC3
  (`BBB_AUDIO_TRACKS`), stream-copy mux. Temp files `bbb_<uuid>_*` in `/data`, always
  deleted. Track names go in `handler_name` (ffmpeg 5.1's mp4 muxer drops `title`).
  Client HTTP timeout 300 s; the API checks start/audio first via `probe_video`.
- Worker `/video/tracks` (S2 Ex 6): `ffprobe -show_streams`; returns `track_count` and
  `tracks` (`index`, `type`, `codec`; streams without a codec name are skipped).
  `GET /video/tracks`.
- Worker `/video/motion-vectors` (S2 Ex 7): input options `-export_side_data venc_params
  -flags2 +export_mvs` (without them codecview silently draws nothing), then
  `MOTION_VECTORS_FILTER` = `codecview=mv=pf+bf+bb:block=1` + downscale-only to fit 1280x720.
  `block=1` draws the decoder's 16x16 macroblock grid, not sub-partitions; ffmpeg 5.1's
  codecview has no `mb_type`, and `qp=1` draws nothing. Its real-ffmpeg test checks the
  overlay via PSNR against a plain re-encode. `/video/yuv-histogram` (S2 Ex 8):
  `scale=iw*2:ih*2,format=yuv420p,histogram=display_mode=2:levels_mode=0:components=7`
  (output is the 256x636 histogram only).
  Both: x264 veryfast CRF 23 yuv420p, audio kept, `-fs 200MB`, ffmpeg timeout 90 s.
  `POST /video/motion-vectors` and `POST /video/yuv-histogram` return the MP4 like Ex 2.
- Worker `/video/gop` (S2 Ex 9): `ffprobe -show_entries frame=pict_type,pkt_size
  -read_intervals start%+duration` on the source; returns `total_frames`, I/P/B `counts`,
  `gop_pattern_sample` (first 100 types) and `frames`. `GET /video/gop`.
- Worker `/video/gop-encode` (S2 Ex 9): x264 veryfast CRF 23 with `-g`/`-bf`, then the same
  frame probe on the output; adds average I/P/B sizes and `total_size_bytes`.
  `POST /video/gop-compare` takes `combinations` (JSON list of `{g, bf, label?}`, checked in
  the router), encodes them one after the other and deletes each output.
- Worker `/video/audio-tracks` (S2 Ex 10): `ffprobe -select_streams a`; returns
  `audio_track_count` and `audio_tracks` (index, codec, sample rate, channels, layout,
  bitrate). `GET /video/audio-tracks`.
- Probe-only operations use ffprobe timeout 15 s and client HTTP timeout 30 s.

## 6. Testing

- pytest + FastAPI `TestClient`, run inside the API container:
  `docker compose run --rm api pytest --cov=app --cov=services`
  (CI in `.github/workflows/tests.yml` adds `--cov-fail-under=70`). Coverage must stay ≥ 70 %.
- `tests/test_endpoints.py`: API tests; the FFmpeg client is mocked with
  `@patch("app.routers.<router>.get_ffmpeg_client")`.
- `tests/test_security.py`: P1 Ex 10 regression tests. Worker tests start the real
  `FFmpegHandler` in a thread with `DATA_DIR` = pytest `tmp_path` and replace
  `subprocess.run` with `FakeFFmpeg`, which records the command (assert on its
  arguments). `tests/test_s1.py`: S1 services.
- Every new endpoint gets tests (happy path, validation errors, generic error on
  worker failure) and every new worker operation gets a `FakeFFmpeg` test.
- Video test clips: tiny clips generated with ffmpeg `lavfi testsrc`
  (1–2 s, low resolution). Never use the full movie in tests. Since the API
  container (where pytest runs) has no ffmpeg, generate them in the ffmpeg
  container or mock the worker.

## 7. Workflow rules for the agent (keep each task fast)

- Log the user's prompt **verbatim** in `PROMPTS.md` under the right exercise.
- Rebuild only the image that changed (`docker compose build api` or `ffmpeg`).
  Run the targeted tests first (`pytest tests/<file>::<test>`), the full suite once at the end.
- When processing Big Buck Bunny, work on short segments (a few seconds, e.g.
  `-ss`/`-t`) unless the exercise needs more. Avoid any command that takes more than ~2 minutes.
- Propose a commit message and **wait for the user's OK** before committing.
- At the end of every exercise, in PROMPTS.md under that exercise's '### Agent log'
  subsection, add the link `- [Full Claude Code conversation for exercise N](docs/agent_logs/exNN_<short-name>_log.txt)`
  using the exercise number (two digits) and a short name for the exercise
  (e.g. ex03_chroma_log.txt). Tell the user the exact file name so they can save
  it with /export. Include that log file in the exercise's commit if it exists by
  the time the user approves the commit.
- Anything that must be written by a human (e.g. the Exercise 9 paragraph) is left
  as a placeholder like `_TODO (human): ..._`. Never write it.
- Don't change code that the task doesn't need.
