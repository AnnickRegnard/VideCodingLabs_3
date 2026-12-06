# S2 – MPEG-4 Lab

This repository holds our work for the S2 MPEG-4 lab of the Video Coding course. It builds on our Practice 1 API, ["JPEG as a Service"](https://github.com/AnnickRegnard/VideCodingLabs_2): the FastAPI service and the FFmpeg worker container are reused, and each S2 feature is added as a new endpoint. The prompts we gave the AI coding agent are in [PROMPTS.md](PROMPTS.md).

## How to run

Requires Docker with Docker Compose v2.

```bash
# Build and start the API and the FFmpeg worker
docker compose up --build -d

# Interactive API docs (Swagger UI)
# http://localhost:8000/docs

# Run the test suite inside the API container
docker compose run --rm api pytest --cov=app --cov=services -v

# Stop everything
docker compose down
```

## Test video (Big Buck Bunny)

Put the Big Buck Bunny file in `videos/`. It is in `.gitignore`, along with every `*.mp4`, so videos are **never committed**. Everyone downloads their own copy.

## Endpoints

Source videos are mounted read-only at `/videos` in both containers (`./videos` on the host) and are referenced by **file name only**. Outputs are written to the shared volume and deleted after they are sent.

### `GET /video/list`

Lists the video files in `videos/`, with the exact names to use as `video`.

```powershell
curl.exe http://127.0.0.1:8000/video/list
# {"videos":[{"name":"big_buck_bunny_720p_h264.mov","size_bytes":416751190}]}
```

### `POST /video/resolution` (Exercise 2)

Re-encodes a segment of a video at another resolution and returns it as an MP4 download (H.264 x264 `veryfast` CRF 23 + AAC 128 kb/s, square pixels).

| Query param | Default | Rules |
|-------------|---------|-------|
| `video` | (required) | plain file name from `/video/list` (400 for paths, 404 if missing) |
| `preset` | – | `360p` (640x360), `480p` (854x480), `720p` (1280x720), `1080p` (1920x1080) |
| `width`, `height` | – | instead of `preset`: even numbers, width 64–3840, height 64–2160 |
| `start` | `0` | seconds into the video |
| `duration` | `10` | seconds, 1–30 |

```powershell
# 10 s of Big Buck Bunny at 640x360, saved to videos/ (gitignored)
curl.exe -X POST -o videos/bbb_640x360.mp4 "http://127.0.0.1:8000/video/resolution?video=big_buck_bunny_720p_h264.mov&width=640&height=360&duration=10"

# Same with a preset, 5 s starting at 1 min
curl.exe -X POST -o videos/bbb_480p.mp4 "http://127.0.0.1:8000/video/resolution?video=big_buck_bunny_720p_h264.mov&preset=480p&start=60&duration=5"
```

## Exercise status

| Exercise | Topic | Endpoint(s) | Status |
|----------|-------|-------------|--------|
| 1 | AI context file: [AI_CONTEXT.md](AI_CONTEXT.md), [with/without context comparison](docs/ex01_context_comparison.md) | `GET /version` (test task) | ✅ Done |
| 2 | Resolution change of Big Buck Bunny (H.264/AAC MP4) | `POST /video/resolution`, `GET /video/list` | ✅ Done |
| 3 | | | ⬜ To do |
| 4 | | | ⬜ To do |
| 5 | | | ⬜ To do |
| 6 | | | ⬜ To do |
| 7 | | | ⬜ To do |
| 8 | | | ⬜ To do |
| 9 | | | ⬜ To do |
| 10 | | | ⬜ To do |
