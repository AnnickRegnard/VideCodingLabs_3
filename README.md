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

### `POST /video/bbb-container` (Exercise 5)

Cuts 20 s of a video and packages it with three audio tracks in one MP4, returned as a download. The worker runs fixed ffmpeg commands, one per step of the statement; its intermediate files get unique names on the shared volume and are always deleted:

1. **cut**: `[start, start + 20 s)`, video re-encoded with x264 `veryfast` CRF 23 (frame-exact cut), no audio
2. **export audio** of the same 20 s: AAC mono 96 kb/s, MP3 stereo 96 kb/s (`libmp3lame`, lower than BBB's 5.1 AAC at ~438 kb/s), AC3 384 kb/s (keeps the source channel layout, 5.1 for BBB)
3. **package**: `-map` the video + the 3 audio files into one MP4 with stream copy (no re-encoding), track names "AAC mono", "MP3 stereo 96k", "AC3", only the first audio track marked default, `-movflags +faststart`

The track names are stored as `handler_name`: ffmpeg 5.1's MP4 muxer drops a per-stream `title` tag.

| Query param | Default | Rules |
|-------------|---------|-------|
| `video` | (required) | plain file name from `/video/list` (400 for paths, 404 if missing); must have an audio track (400 otherwise) |
| `start` | `0` | seconds; `start + 20` must not exceed the video duration (400 otherwise) |

```powershell
# 20 s of Big Buck Bunny with 1 video + 3 audio tracks, saved to videos/ (gitignored)
curl.exe -X POST -o videos/bbb_20s.mp4 "http://127.0.0.1:8000/video/bbb-container?video=big_buck_bunny_720p_h264.mov&start=0"
```

ffprobe of the result (full output: [docs/ex05_ffprobe_output.txt](docs/ex05_ffprobe_output.txt)):

```text
stream|index=0|codec_name=h264|codec_type=video|bit_rate=1324220|disposition:default=1|tag:handler_name=Apple Video Media Handler
stream|index=1|codec_name=aac|codec_type=audio|channels=1|bit_rate=97180|disposition:default=1|tag:handler_name=AAC mono
stream|index=2|codec_name=mp3|codec_type=audio|channels=2|bit_rate=96000|disposition:default=0|tag:handler_name=MP3 stereo 96k
stream|index=3|codec_name=ac3|codec_type=audio|channels=6|bit_rate=384000|disposition:default=0|tag:handler_name=AC3|side_data|
```

### `GET /video/tracks` (Exercise 6)

Returns the track/stream information of a source video. Query param: `video` (plain file name from `/video/list`; 400 for paths, 404 if missing).

- **filename**: the input file name
- **track_count**: total number of streams/tracks
- **tracks**: list of objects with `index` (stream index), `type` (codec_type: video, audio, subtitle, data, etc.), `codec` (codec name)

```powershell
curl.exe "http://127.0.0.1:8000/video/tracks?video=bbb_20s.mp4"
```

Response on `bbb_20s.mp4` (full: [docs/ex06_tracks_response.json](docs/ex06_tracks_response.json)):

```json
{
  "filename": "bbb_20s.mp4",
  "track_count": 4,
  "tracks": [
    {"index": 0, "type": "video", "codec": "h264"},
    {"index": 1, "type": "audio", "codec": "aac"},
    {"index": 2, "type": "audio", "codec": "mp3"},
    {"index": 3, "type": "audio", "codec": "ac3"}
  ]
}
```

### `POST /video/motion-vectors` (Exercise 7)

Generates a video visualizing macroblocks and motion vectors using the `codecview` filter. Query params: `video` (plain file name from `/video/list`), `start` (seconds, default 0), `duration` (seconds, default 5, max 10).

- **Input**: source video segment
- **Input**: decoded with `-flags2 +export_mvs` (motion vectors) and `-export_side_data venc_params` (block data). Without these, `codecview` has nothing to draw and the output is just the video.
- **Processing**: `codecview=mv=pf+bf+bb:block=1` on the original frame. Arrows show the motion vectors (P-frames forward, B-frames forward and backward). Lines show the macroblock grid. Then the frame is scaled down only if it's larger than 1280x720.
- **Macroblocks, honestly**: `block=1` draws the blocks exported by ffmpeg 5.1's H.264 decoder, which is one 16x16 block per macroblock. So it's the stream's **macroblock grid**, not the encoder's real sub-partitioning (16x8, 8x8, 4x4). This codecview has no `mb_type` option, and `qp=1` draws nothing.
- **Output**: MP4 download (h264, yuv420p, playable)

```powershell
curl.exe -X POST -o videos/ex07_motion_vectors.mp4 "http://127.0.0.1:8000/video/motion-vectors?video=bbb_20s.mp4&start=15&duration=5"
```

Output: HTTP 200 in 1.6 s, 2.4 MB, h264 1280x720 + aac, 5.00 s. Frames from it (15–20 s of `bbb_20s.mp4`, the bird scene):

| | |
|---|---|
| [![frame 1](docs/screenshots/ex07_motion_vectors_1.png)](docs/screenshots/ex07_motion_vectors_1.png) | [![frame 2](docs/screenshots/ex07_motion_vectors_2.png)](docs/screenshots/ex07_motion_vectors_2.png) |
| [![frame 3](docs/screenshots/ex07_motion_vectors_3.png)](docs/screenshots/ex07_motion_vectors_3.png) | |

### `POST /video/yuv-histogram` (Exercise 8)

Generates a video visualizing the YUV histogram using the `histogram` filter: levels histograms (linear scale) of the Y, U and V components, stacked. Query params: `video` (plain file name from `/video/list`), `start` (seconds, default 0), `duration` (seconds, default 5, max 10).

- **Input**: source video segment
- **Processing**: `scale=iw*2:ih*2,format=yuv420p,histogram=display_mode=2:levels_mode=0:components=7`. The output is only the histogram, always 256x636 (256 levels wide, 3 stacked components); the 2x scale before it does not change that size.
- **Output**: MP4 download (h264, yuv420p, playable)

```powershell
curl.exe -X POST -o videos/yuv_histogram.mp4 "http://127.0.0.1:8000/video/yuv-histogram?video=bbb_20s.mp4&start=0&duration=5"
```

Output verified with ffprobe: 5s duration, h264 256x636 (histogram display), aac audio. Screenshot: [docs/screenshots/ex08_yuv_histogram.png](docs/screenshots/ex08_yuv_histogram.png).

### `GET /video/gop` and `POST /video/gop-compare` (Exercise 9)

Inspect GOP structure of a source video using ffprobe (`-show_frames`), and compare GOP parameters by encoding the same segment with different `-g` (GOP size) and `-bf` (max B-frames) values.

**GET /video/gop** - Query params: `video` (file name from `/video/list`), `start` (default 0), `duration` (default 3, max 10).

Returns: `filename`, `total_frames`, `counts` (I/P/B), `gop_pattern_sample`, `frames` (list of index, pict_type, size_bytes).

```powershell
curl.exe "http://127.0.0.1:8000/video/gop?video=bbb_20s.mp4&start=0&duration=3"
```

**POST /video/gop-compare** - Query params: `video`, `start`, `duration`, `combinations` (JSON array of objects with `g` and `bf`, optional `label`).

Returns: comparison of each combination with frame counts, pattern, average frame sizes by type, total encoded size.

```powershell
$combos = '[{"g":12,"bf":0},{"g":12,"bf":2},{"g":30,"bf":2}]'
curl.exe -X POST "http://127.0.0.1:8000/video/gop-compare?video=bbb_20s.mp4&start=0&duration=3&combinations=$combos"
```

Results on 3s segment of `bbb_20s.mp4`:
| g | bf | I-frames | P-frames | B-frames | Total size | vs baseline (g=12,bf=0) |
|---|----|----------|----------|----------|------------|-------------------------|
| 12 | 0 | 11 | 61 | 0 | 466,187 B | baseline |
| 12 | 2 | 7 | 33 | 32 | 413,813 B | -11.2% |
| 30 | 2 | 4 | 33 | 35 | 356,875 B | -23.4% |

Full comparison data: [docs/ex09_gop_comparison.json](docs/ex09_gop_comparison.json), analysis: [docs/ex09_gop_comparison.md](docs/ex09_gop_comparison.md).

### `GET /video/audio-tracks` (Exercise 10)

Returns audio track information for a source video. Query param: `video` (plain file name from `/video/list`; 400 for paths, 404 if missing).

Returns:
- **filename**: source video file name
- **audio_track_count**: number of audio tracks
- **audio_tracks**: list of objects with `index` (stream index), `codec` (codec name), `sample_rate_hz` (sample rate in Hz), `channels` (number of channels), `channel_layout` (layout string), `bit_rate_kbps` (bitrate in kbit/s)

```powershell
curl.exe "http://127.0.0.1:8000/video/audio-tracks?video=bbb_20s.mp4"
```

Response on `bbb_20s.mp4` (full: [docs/ex10_audio_tracks_response.json](docs/ex10_audio_tracks_response.json)):

```json
{
  "filename": "bbb_20s.mp4",
  "audio_track_count": 3,
  "audio_tracks": [
    {"index": 1, "codec": "aac", "sample_rate_hz": 48000, "channels": 1, "channel_layout": "mono", "bit_rate_kbps": 97.2},
    {"index": 2, "codec": "mp3", "sample_rate_hz": 48000, "channels": 2, "channel_layout": "stereo", "bit_rate_kbps": 96.0},
    {"index": 3, "codec": "ac3", "sample_rate_hz": 48000, "channels": 6, "channel_layout": "5.1(side)", "bit_rate_kbps": 384.0}
  ]
}
```

## Exercise status

| Exercise | Topic | Endpoint(s) | Status |
|----------|-------|-------------|--------|
| 1 | AI context file: [AI_CONTEXT.md](AI_CONTEXT.md), [with/without context comparison](docs/ex01_context_comparison.md) | `GET /version` (test task) | ✅ Done |
| 2 | Resolution change of Big Buck Bunny (H.264/AAC MP4) | `POST /video/resolution`, `GET /video/list` | ✅ Done |
| 3 | Chroma subsampling 4:4:4 / 4:2:2 / 4:2:0, [size comparison](docs/ex03_chroma_comparison.md) | `POST /video/chroma`, `POST /video/chroma/compare` | ✅ Done |
| 4 | Video info with ffprobe (codec, profile/level, bitrate, fps, pix_fmt…), [example response](docs/ex04_video_info_example.json) | `GET /video/info` | ✅ Done |
| 5 | BBB container: 20 s cut + AAC mono / MP3 stereo / AC3 tracks in one MP4, [ffprobe output](docs/ex05_ffprobe_output.txt) | `POST /video/bbb-container` | ✅ Done |
| 6 | Track counter: list all streams with index, type, codec, [response](docs/ex06_tracks_response.json) | `GET /video/tracks` | ✅ Done |
| 7 | Macroblocks & motion vectors: codecview (mv + 16x16 macroblock grid, exported MVs), [frames](#post-video-motion-vectors-exercise-7) | `POST /video/motion-vectors` | ✅ Done |
| 8 | YUV histogram: histogram filter (Y/U/V levels, stacked), [screenshot](docs/screenshots/ex08_yuv_histogram.png) | `POST /video/yuv-histogram` | ✅ Done |
| 9 | GOP explorer: ffprobe frame analysis + libx264 GOP comparison, [data](docs/ex09_gop_comparison.json) [analysis](docs/ex09_gop_comparison.md) | `GET /video/gop`, `POST /video/gop-compare` | ✅ Done |
| 10 | Audio tracks: list audio streams with codec, sample rate, channels, layout, bitrate, [response](docs/ex10_audio_tracks_response.json) | `GET /video/audio-tracks` | ✅ Done |
