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

### `POST /video/chroma` (Exercise 3)

Re-encodes a segment of a video with another chroma subsampling and returns it as an MP4 download (H.264 x264 `veryfast` CRF 23 for every mode, **no audio**). x264 picks the profile from the pixel format: High 4:4:4 Predictive, High 4:2:2 or High.

| Query param | Default | Rules |
|-------------|---------|-------|
| `video` | (required) | plain file name from `/video/list` (400 for paths, 404 if missing) |
| `subsampling` | (required) | `4:4:4` (yuv444p), `4:2:2` (yuv422p), `4:2:0` (yuv420p); anything else → 422 |
| `start` | `0` | seconds into the video |
| `duration` | `10` | seconds, 1–30 |

```powershell
# 10 s of Big Buck Bunny in 4:2:2, saved to videos/ (gitignored)
curl.exe -X POST -o videos/bbb_chroma_422.mp4 "http://127.0.0.1:8000/video/chroma?video=big_buck_bunny_720p_h264.mov&subsampling=4:2:2&duration=10"
```

### `POST /video/chroma/compare` (Exercise 3)

Encodes the same segment in 4:4:4, 4:2:2 and 4:2:0 (same settings as above) and returns JSON: for each mode the `pix_fmt`, encoded size, bitrate, theoretical raw size (width × height × 3 / 2 / 1.5 bytes × frames) and both sizes as a ratio of 4:4:4. Query params: `video`, `start`, `duration` (as above). Results on Big Buck Bunny: [docs/ex03_chroma_comparison.md](docs/ex03_chroma_comparison.md).

```powershell
curl.exe -X POST "http://127.0.0.1:8000/video/chroma/compare?video=big_buck_bunny_720p_h264.mov&duration=10"
```

### `GET /video/info` (Exercise 4)

Reads a video with `ffprobe` (JSON output) and returns a clean summary. Query param: `video` (plain file name from `/video/list`; 400 for paths, 404 if missing). Values ffprobe does not report are `null`.

- **container**: format name, duration (s), file size (bytes), overall bitrate (kbit/s), number of streams
- **video** (first video stream): codec, profile, level (H.264 `31` → `"3.1"`), width, height, fps, pix_fmt, bitrate, number of frames, colour range/space/transfer/primaries
- **audio** (every audio stream): codec, profile, channels, channel layout, sample rate, bitrate

```powershell
curl.exe "http://127.0.0.1:8000/video/info?video=big_buck_bunny_720p_h264.mov"
```

Excerpt of the response on Big Buck Bunny (full: [docs/ex04_video_info_example.json](docs/ex04_video_info_example.json)):

```json
{
  "file": "big_buck_bunny_720p_h264.mov",
  "container": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration_s": 596.461667,
                "size_bytes": 416751190, "bit_rate_kbps": 5589.6, "nb_streams": 3},
  "video": {"codec": "h264", "profile": "Main", "level": "3.1", "width": 1280, "height": 720,
            "fps": 24.0, "pix_fmt": "yuv420p", "bit_rate_kbps": 5146.8, "nb_frames": 14315,
            "color_space": "bt709", "...": "..."},
  "audio": [{"codec": "aac", "profile": "LC", "channels": 6, "channel_layout": "5.1",
             "sample_rate_hz": 48000, "bit_rate_kbps": 437.6, "...": "..."}]
}
```

## Exercise status

| Exercise | Topic | Endpoint(s) | Status |
|----------|-------|-------------|--------|
| 1 | AI context file: [AI_CONTEXT.md](AI_CONTEXT.md), [with/without context comparison](docs/ex01_context_comparison.md) | `GET /version` (test task) | ✅ Done |
| 2 | Resolution change of Big Buck Bunny (H.264/AAC MP4) | `POST /video/resolution`, `GET /video/list` | ✅ Done |
| 3 | Chroma subsampling 4:4:4 / 4:2:2 / 4:2:0, [size comparison](docs/ex03_chroma_comparison.md) | `POST /video/chroma`, `POST /video/chroma/compare` | ✅ Done |
| 4 | Video info with ffprobe (codec, profile/level, bitrate, fps, pix_fmt…), [example response](docs/ex04_video_info_example.json) | `GET /video/info` | ✅ Done |
| 5 | | | ⬜ To do |
| 6 | | | ⬜ To do |
| 7 | | | ⬜ To do |
| 8 | | | ⬜ To do |
| 9 | | | ⬜ To do |
| 10 | | | ⬜ To do |
