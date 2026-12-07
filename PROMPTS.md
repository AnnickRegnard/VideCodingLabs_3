# PROMPTS – S2 MPEG-4 Lab

In S2 we work with an AI coding agent (Claude Code). For each exercise we write down the prompts we gave the agent, how we checked its work and what we fixed by hand. The full agent session logs are exported to [`docs/agent_logs/`](docs/agent_logs/).

## Exercise 1

**Prompt(s):**

````text
Exercise 1 of the S2 lab: write the context file for this repo.

Read the code first (app/, services/, ffmpeg_worker.py, tests/, Dockerfiles, docker-compose.yml, README.md, PROMPTS.md). Then create AI_CONTEXT.md, and a CLAUDE.md whose only content is a one-line explanation plus `@AI_CONTEXT.md`, so Claude Code loads it automatically.

AI_CONTEXT.md must be concise (aim for under 150 lines) and describe what the code ACTUALLY does, not what it should do:
1. Project: FastAPI "JPEG as a Service" from P1, now extended in S2 (MPEG-4 lab) with video endpoints. Python only, PEP8, commented code, cite copied sources in comments.
2. Architecture: API container + FFmpeg worker container, docker-compose network, shared volume. Short Mermaid-free description of the request flow.
3. How we call FFmpeg: ONLY through the worker. The API container has no ffmpeg binary. The worker exposes fixed, validated operations (list them), paths go through safe_path, there is no generic /run endpoint and there must never be one again. New FFmpeg features = a new fixed worker operation + a method in services/ffmpeg_client.py + an API router.
4. Security and limits already in place (upload size, pixel limits, timeouts, resource limits, generic error messages, non-root UID 1000): new endpoints must respect them.
5. Videos: Big Buck Bunny lives in ./videos on the host (gitignored, never committed). Convention for S2: mount ./videos read-only at /videos in both containers; outputs go to the shared volume.
6. Testing: pytest + FastAPI TestClient, run with `docker compose run --rm api pytest --cov=app --cov=services`, coverage must stay ≥ 70%, the FFmpeg client is mocked in API tests. Every new endpoint gets tests. For video tests, generate tiny clips with ffmpeg lavfi testsrc (1–2 s, low resolution); never use the full movie in tests.
7. Workflow rules for the agent in this lab (keep each task fast):
   - log my prompt verbatim in PROMPTS.md under the right exercise
   - rebuild only the image that changed; run the targeted tests first and the full suite once at the end
   - when processing Big Buck Bunny, work on short segments (a few seconds) unless the exercise needs more, and avoid any command that takes more than ~2 minutes
   - propose a commit message and wait for my OK before committing
   - things that must be written by a human (e.g. the exercise 9 paragraph) are left as a placeholder, never written by the AI.

Don't change any code. Show me both files, then wait for my OK to commit "docs(s2-ex1): add AI_CONTEXT.md and CLAUDE.md".
````

````text
OK, log the prompt and commit only the two files
````

Test task, given twice with the same wording, each time after `/clear`: first without the context file, then with `CLAUDE.md` + `AI_CONTEXT.md`:

````text
Add a GET /version endpoint that returns, as JSON, the API version and the FFmpeg version used by the backend. When done, summarise what you changed and how you verified it.
````

````text
Now write docs/ex01_context_comparison.md comparing the two runs of the same task, using docs/agent_logs/ex01_without_context.diff + ex01_without_context_log.txt versus ex01_with_context.diff + ex01_with_context_log.txt. Times: without context 2 min 40 secs, with context 2 min 34 secs.

Table: where FFmpeg is called (and does it actually work in our containers?), files touched, follows our architecture (worker operation + client + router)?, tests added?, tests passing?, security conventions respected?, PROMPTS.md logged?, code style/comments, time, number of manual corrections needed. Then a short "What changed and why" section (max 8 lines). Be factual: only what the diffs and logs show.

Then fill in PROMPTS.md → Exercise 1 (all my prompts verbatim, links to the four files in docs/agent_logs/, verification steps; leave Manual fixes for me), and add Exercise 1 to the README status table with a link to AI_CONTEXT.md and the comparison.

Run the full test suite once. Then propose two commits: "feat(api): GET /version via FFmpeg worker (generated with context)" for the endpoint + tests, and "docs(s2-ex1): context comparison and agent logs" for the rest. Wait for my OK.
````

**Agent log:**

- Without context: [ex01_without_context_log.txt](docs/agent_logs/ex01_without_context_log.txt), [ex01_without_context.diff](docs/agent_logs/ex01_without_context.diff)
- With context: [ex01_with_context_log.txt](docs/agent_logs/ex01_with_context_log.txt), [ex01_with_context.diff](docs/agent_logs/ex01_with_context.diff)
- Comparison of the two runs: [docs/ex01_context_comparison.md](docs/ex01_context_comparison.md)

**Verification:**

- Checked `AI_CONTEXT.md` against the code (worker operations, limits, test layout) and kept it under 150 lines; `CLAUDE.md` only imports it.
- Ran the same `GET /version` task without and with the context file and compared both diffs and logs ([comparison](docs/ex01_context_comparison.md)).
- With-context run: targeted tests (13 passed), then `docker compose run --rm api pytest --cov=app --cov=services`: 205 passed, coverage 87 %.
- Live check after `docker compose up -d`: `GET /version` → `{"api_version":"1.0.0","ffmpeg_version":"5.1.9-0+deb12u1"}`, same as `ffmpeg -version` in the worker container; `POST /version` → 405; with the ffmpeg container stopped → 503 `{"detail":"FFmpeg service not available"}`.

**Manual fixes / how I verified it:**

- **No code was fixed by hand.** I reviewed AI_CONTEXT.md before approving the commit and did not need to change it.
- **Fair comparison:** I ran the exact same task prompt twice, each time after `/clear`, so the only difference was the context file. Before the "without context" run there was no CLAUDE.md in the repo or in my user folder (`$HOME\.claude\CLAUDE.md` does not exist). The only CLAUDE.md now is the one in the repo root, which imports AI_CONTEXT.md.
- **Without context** (2 min 40 s): the endpoint returned the right version, but the agent added a local `subprocess.run(["ffmpeg", "-version"])` fallback in `services/ffmpeg_client.py` (see the diff, lines 139–168). That fallback can never work here, because the API image has no ffmpeg. It also put the endpoint directly in `app/main.py` instead of a router, returned `200` with `null` when the worker failed instead of an error, did not log the prompt in PROMPTS.md and did not propose a commit. Its changes were saved as a diff and log, then discarded with `git reset --hard`. I did not test this version myself; its working result comes from the agent's log.
- **With context** (2 min 34 s): the agent followed AI_CONTEXT.md. It added a worker operation, a client method and a separate router (`app/routers/version.py`), returned a generic 503 on worker failure, ran the targeted tests first and then the full suite, logged the prompt and proposed a commit. **Same time, but it took 3 fewer corrections to match our conventions.**
- **Note on the evidence:** the with-context diff also contains the without-context log files, because they were already in the folder when I saved it. They are not part of the generated change.
- **My own verification** after rebuilding with `docker compose up --build -d`:
  - `curl.exe http://127.0.0.1:8000/version` → `{"api_version":"1.0.0","ffmpeg_version":"5.1.9-0+deb12u1"}`
  - `docker compose run --rm api pytest --cov=app --cov=services` → **205 passed, 87% coverage**, `app/routers/version.py` 100%.
- **Conclusion:** the context file did not make the agent faster, but it made the result match our architecture and workflow without corrections. Most of what improved was project-specific (worker-only FFmpeg, routers, PROMPTS.md logging), not general coding quality.

## Exercise 2

**Prompt(s):**

````text
Exercise 2 of the S2 lab: Resolution. Statement: "Create an endpoint to change the resolution of Big Buck Bunny (FFmpeg in the backend). Free interpretation: output as you want." Follow AI_CONTEXT.md.

Design (keep it small and fast):
1. Video plumbing, done once and reused by later exercises: mount ./videos read-only at /videos in both containers in docker-compose.yml. The input video is referenced by file NAME only (e.g. big_buck_bunny_720p_h264.mov), resolved safely inside /videos (same approach as safe_path: no paths, no '..'), 404 if it doesn't exist. Add a small GET /video/list endpoint that lists the available video files, so I can see the exact names in /docs.
2. New fixed worker operation for resizing a video: input name, target width and height (validated: even numbers, sensible range e.g. 64–3840), start time and duration (default 0 and 10 s, max 30 s), H.264 output with a fast preset (veryfast) and AAC audio copied or re-encoded, written as MP4 to the shared volume. Subprocess timeout well under the worker's limit.
3. Client method in services/ffmpeg_client.py and an API endpoint POST /video/resolution with those parameters as query params (also accept presets like 360p/480p/720p/1080p if it's simple). Return the resulting MP4 as a file download (FileResponse) and delete the temp file afterwards (background task).
4. Tests: API tests with the client mocked (success, invalid size, unknown video, path tricks like ../), and a worker test using a tiny 1-second lavfi testsrc clip. Never use the full movie in tests.
5. Verify for real in compose: rebuild, call /video/list, then POST /video/resolution on Big Buck Bunny at 640x360 for 10 s; check the output resolution with ffprobe in the worker container and report file size and processing time. Save the output to videos/ (gitignored) so I can watch it.
6. Log my prompt verbatim in PROMPTS.md → Exercise 2, add the endpoint with a curl example (use curl.exe for PowerShell) to the README Endpoints section, update the status table, run the full test suite once, and propose the commit "feat(s2-ex2): POST /video/resolution + video mounts". Wait for my OK.

Time budget: this should take a few minutes. If any single command would take more than ~2 minutes, stop and tell me instead.
````

**Agent log:**

- [Full Claude Code conversation for exercise 2](docs/agent_logs/ex02_resolution_log.txt)

**Verification:**

- Targeted tests in the API container: `pytest tests/test_video_worker.py tests/test_endpoints.py -k "video or root"` → 64 passed, 1 skipped (the real-ffmpeg test; the API image has no ffmpeg).
- Worker tests with **real ffmpeg** on a 1-second 320x240 lavfi `testsrc` clip, run once in a throwaway ffmpeg container (pytest/requests installed with apt only for that run, image unchanged):
  `docker compose run --rm --no-deps --user root --entrypoint sh -e PYTHONPATH=/src -v "<repo>:/src:ro" ffmpeg -c "apt-get update && apt-get install -y python3-pytest python3-requests && cd /src && python3 -m pytest -p no:cacheprovider tests/test_video_worker.py"` → 25 passed (output probed as h264 128x96 + aac).
- Live in compose: `GET /video/list` → `big_buck_bunny_720p_h264.mov` (416,751,190 bytes); `POST /video/resolution?video=big_buck_bunny_720p_h264.mov&width=640&height=360&duration=10` → HTTP 200, **579,892 bytes, 0.98 s** total (ffmpeg 0.97 s in the worker log), saved as `videos/bbb_640x360.mp4`.
- `ffprobe` in the worker container: h264 640x360 SAR 1:1 + aac, duration 10.000 s. `/data` empty afterwards (temp file deleted).
- The first live run also had a `data` stream (timecode track copied from the `.mov`); fixed with `-write_tmcd 0` and re-checked.
- Error cases live: `video=../etc/passwd.mp4` → 400 `Invalid video name`; `video=nope.mov` → 404 `Video not found`.

## Exercise 3

**Prompt(s):**

````text
Exercise 3 of the S2 lab: Chroma subsampling. Statement: "Create an endpoint to change the chroma subsampling of a video. Compare file sizes: 4:4:4 vs 4:2:2 vs 4:2:0." Deliver: endpoint + prompt + size comparison. Follow AI_CONTEXT.md and reuse the video plumbing from exercise 2 (/videos mount, safe name resolution, start/duration limits).

1. New fixed worker operation: input video name, subsampling in a whitelist (4:4:4 → yuv444p, 4:2:2 → yuv422p, 4:2:0 → yuv420p), start and duration (default 0 and 10 s, max 30 s), libx264 with a FIXED CRF (e.g. 23) and preset veryfast for every mode, no audio (-an) so sizes only reflect video, MP4 output on the shared volume. Note in a comment that 4:4:4 and 4:2:2 need the High 4:4:4 / High 4:2:2 profiles, which x264 picks automatically.
2. API: POST /video/chroma (query params: video, subsampling, start, duration) returns the MP4 as a download, deleting the temp file afterwards. Also POST /video/chroma/compare (video, start, duration) that encodes the same segment in the three modes and returns JSON: for each mode, pix_fmt, encoded file size in bytes, bitrate, and the theoretical raw size (width × height × bytes per pixel × frames: 3 / 2 / 1.5), plus the ratios relative to 4:4:4.
3. Tests: API tests with the client mocked (each mode, invalid mode → 422, unknown video → 404), and a worker test on a 1-second lavfi testsrc clip that checks the output pix_fmt with ffprobe for each mode.
4. Verify for real in compose on Big Buck Bunny (10 s): call /video/chroma/compare, confirm each output's pix_fmt with ffprobe in the worker, and save the three outputs to videos/ (gitignored) so I can look at them. Report the timing.
5. Write docs/ex03_chroma_comparison.md: the command used, a table (mode, pix_fmt, encoded size, bitrate, theoretical raw size, ratio vs 4:4:4 for both), and a short factual note on the encoded ratios vs the raw 3 : 2 : 1.5 ratio. Leave a placeholder "## My interpretation" for me to write myself.
6. Log my prompt in PROMPTS.md → Exercise 3 (with the agent-log link per the rule), add both endpoints with curl.exe examples to the README, update the status table, run the full test suite once, and propose the commit "feat(s2-ex3): chroma subsampling endpoint + size comparison". Wait for my OK.

Time budget: a few minutes. If any single command would take more than ~2 minutes, stop and tell me.
````

**Agent log:**

- [Full Claude Code conversation for exercise 3](docs/agent_logs/ex03_chroma_log.txt)

**Verification:**

- Targeted tests in the API container: `pytest tests/test_video_worker.py tests/test_endpoints.py -k chroma` → 59 passed, 1 skipped (real-ffmpeg test). The first run caught a bug: a JSON list as `subsampling` crashed the worker's dict lookup (unhashable); fixed with an `isinstance(..., str)` check.
- Worker tests with **real ffmpeg** in a throwaway ffmpeg container (same command as Exercise 2) → 50 passed; on a 1-second 320x240 `testsrc` clip each mode is probed as h264, video only, with pix_fmt yuv444p / yuv422p / yuv420p.
- Live in compose: `POST /video/chroma/compare?video=big_buck_bunny_720p_h264.mov&duration=10` → HTTP 200 in **6.7 s** (encodes 2.57 / 2.16 / 1.76 s). Results in [docs/ex03_chroma_comparison.md](docs/ex03_chroma_comparison.md).
- The three outputs were downloaded with `POST /video/chroma` to `videos/bbb_chroma_444.mp4`, `_422.mp4`, `_420.mp4` (same byte sizes as the compare run); `ffprobe` in the worker: yuv444p High 4:4:4 Predictive, yuv422p High 4:2:2, yuv420p High, video stream only. `/data` empty afterwards.

## Exercise 4

**Prompt(s):**

````text
Exercise 4 of the S2 lab: Video info. Statement: "Create an endpoint that reads a video and returns at least 5 relevant data. Use ffprobe with JSON output: codec, profile/level, bitrate, fps, pix_fmt, duration…" Deliver: endpoint + an example JSON response. Follow AI_CONTEXT.md and reuse the /videos plumbing and safe name resolution.

1. New fixed worker operation "probe": runs `ffprobe -v error -print_format json -show_format -show_streams` on a video from /videos (by name only), with a short timeout, and returns the parsed JSON. Design it so exercise 6 (track counter) can reuse it.
2. Parsing in services/ (a pure function, easy to unit-test), returning a clean JSON:
   - container: format name, duration (s), file size (bytes), overall bitrate (kbit/s), number of streams
   - video stream: codec, profile, level (convert H.264 level 31 → "3.1"), width, height, fps (parse r_frame_rate/avg_frame_rate fractions safely, never with eval), pix_fmt, bitrate, number of frames if available, colour info if available
   - audio stream(s): codec, profile, channels, channel layout, sample rate, bitrate
   Missing fields → null, never crash.
3. API: GET /video/info?video=<name> returning that JSON. 404 for an unknown video, generic error if the worker fails.
4. Tests: unit tests for the parser with a canned ffprobe JSON (including missing fields and odd fractions like 0/0), API tests with the client mocked, and a worker test on a 1-second lavfi testsrc clip.
5. Verify for real in compose: call GET /video/info on big_buck_bunny_720p_h264.mov and compare 3–4 values against a manual `ffprobe` run in the worker container. Save the real response, pretty-printed, as docs/ex04_video_info_example.json, and the manual ffprobe output used for checking as docs/ex04_ffprobe_raw.json.
6. Log my prompt in PROMPTS.md → Exercise 4 (with the agent-log link), add the endpoint with a curl.exe example and a short excerpt of the response to the README, update the status table, run the full test suite once, and propose the commit "feat(s2-ex4): GET /video/info with ffprobe". Wait for my OK.

Time budget: a few minutes. If any single command would take more than ~2 minutes, stop and tell me.
````

**Agent log:**

- [Full Claude Code conversation for exercise 4](docs/agent_logs/ex04_video_info_log.txt)

**Verification:**

- Targeted tests in the API container: `pytest tests/test_video_info.py tests/test_video_worker.py tests/test_endpoints.py -k "info or probe"` → 74 passed, 1 skipped (real-ffprobe test; the API image has no ffmpeg).
- Worker tests with **real ffmpeg** in a throwaway ffmpeg container (same command as Exercise 2) → 66 passed; `/video/probe` on a 1-second 320x240 25 fps `testsrc` + sine clip is summarised as h264 320x240, 25 fps, 25 frames, yuv420p, aac 44.1 kHz mono, 2 streams, no path in the answer.
- Live in compose: `GET /video/info?video=big_buck_bunny_720p_h264.mov` → HTTP 200 in **0.15 s** (ffprobe 56 ms in the worker log). Saved as [docs/ex04_video_info_example.json](docs/ex04_video_info_example.json).
- Compared with a manual `ffprobe -v error -print_format json -show_format -show_streams` in the worker container ([docs/ex04_ffprobe_raw.json](docs/ex04_ffprobe_raw.json)): codec h264 / profile Main / level 31 → "3.1" ✔, avg_frame_rate 24/1 → 24.0 ✔, video bit_rate 5146764 → 5146.8 kbit/s ✔, nb_frames 14315 ✔, format bit_rate 5589645 → 5589.6 kbit/s ✔, 3 streams (video, tmcd data, audio) ✔, audio aac LC 6 ch "5.1" 48000 Hz ✔.
- Error cases live: `video=nope.mov` → 404 `Video not found`; `video=../etc/passwd.mp4` → 400 `Invalid video name`. `/data` empty (probe writes no file).

## Exercise 5

**Prompt(s):**

````text
Exercise 5 of the S2 lab: The BBB container. Statement: "Cut BBB into a 20 seconds video. Export its audio as AAC mono, as MP3 stereo with a lower bitrate, and as AC3. Package the video + the 3 audio tracks in a single .mp4 with FFmpeg." Deliver: endpoint + ffprobe output of the final MP4 showing 4 tracks. Follow AI_CONTEXT.md and reuse the /videos plumbing.

1. First check the source audio with the existing probe operation (codec, channels, bitrate), so "MP3 with a lower bitrate" is really lower than the source. Tell me the values.
2. New fixed worker operation, done in clear steps that mirror the statement (each a fixed ffmpeg command, all files on the shared volume with unique names, cleaned up at the end):
   a) cut: 20 s from a start time (default 0, validated so start + 20 ≤ video duration), video re-encoded with libx264 preset veryfast for an exact cut, no audio
   b) export audio from the same 20 s into three files: AAC mono (-ac 1, e.g. 96k), MP3 stereo (libmp3lame, -ac 2, bitrate lower than the source, e.g. 96k), AC3 (e.g. 192k)
   c) package: mux the cut video + the 3 audio files into one MP4 with -map, stream copy (no re-encoding), add a title per audio track ("AAC mono", "MP3 stereo 96k", "AC3"), only the first audio track marked default, and -movflags +faststart.
   Check that the MP4 muxer accepts MP3 and AC3 in this ffmpeg build; if not, tell me before working around it.
3. API: POST /video/bbb-container?video=<name>&start=<s> returning the final MP4 as a download, temp files deleted afterwards.
4. Tests: API tests with the client mocked (success, start out of range, unknown video), and a worker test on a 2-second lavfi testsrc + sine-audio clip that checks the output has exactly 4 streams (1 video + 3 audio with the right codecs and channel counts).
5. Verify for real in compose: call the endpoint on big_buck_bunny_720p_h264.mov and save the result on the host as videos/bbb_20s.mp4 (e.g. curl.exe -o). Then run ffprobe on it in the worker and save the output to docs/ex05_ffprobe_output.txt: first the normal `ffprobe -hide_banner` output (the stream list readable by a human), then a short `-show_entries stream=index,codec_type,codec_name,channels,bit_rate:stream_tags=title -of compact` summary. Also call GET /video/info on bbb_20s.mp4 and confirm duration ≈ 20 s and 4 streams.
6. Log my prompt in PROMPTS.md → Exercise 5 (with the agent-log link), add the endpoint with a curl.exe example to the README, update the status table, run the full test suite once, and propose the commit "feat(s2-ex5): BBB 20 s container with video + 3 audio tracks". Wait for my OK.

Time budget: a few minutes. If any single command would take more than ~2 minutes, stop and tell me.
````

**Agent log:**

- [Full Claude Code conversation for exercise 5](docs/agent_logs/ex05_bbb_container_log.txt)

**Verification:**

- Source audio (via `GET /video/info`, i.e. the existing `/video/probe` operation): **AAC LC, 6 channels (5.1), 48 kHz, 437.6 kbit/s** → MP3 stereo 96k is clearly lower. AAC mono 96k likewise.
- MP4 muxer of this build (ffmpeg 5.1.9, Debian bookworm): a test mux of h264 + aac + mp3 + ac3 into `.mp4` works, so no workaround was needed for the codecs.
- Deviation found while testing: ffmpeg 5.1's mp4 muxer **silently drops a per-stream `title` tag**, in mp4 and mov alike (also with `-movflags use_metadata_tags`). The track names are written as `handler_name` instead (stored in each track's `hdlr` box, shown by ffprobe and players such as VLC/mpv). The ffprobe summary therefore lists `stream_tags=handler_name` (plus `stream_disposition=default`) instead of `stream_tags=title`.
- AC3 keeps the source channel layout (5.1) at 384 kbit/s instead of the suggested 192k: 192k for 5.1 is only 32 kbit/s per channel (384k is the usual DVD rate for 5.1 AC3).
- Targeted tests in the API container: `pytest tests/test_video_worker.py tests/test_endpoints.py -k bbb` → 44 passed, 1 skipped (real-ffmpeg test).
- Worker tests with **real ffmpeg** in a throwaway ffmpeg container (same command as Exercise 2) → 87 passed. `test_bbb_container_real_ffmpeg`: 2-second 160x120 `testsrc` + stereo sine clip, cut length lowered to 1 s for the short clip → exactly 4 streams: h264 + aac 1 ch + mp3 2 ch + ac3 2 ch, names "AAC mono" / "MP3 stereo 96k" / "AC3", default only on the first audio track, only `out.mp4` left in the shared dir.
- Live in compose: `POST /video/bbb-container?video=big_buck_bunny_720p_h264.mov&start=0` → HTTP 200 in **4.3 s**, 4,778,655 bytes, saved as `videos/bbb_20s.mp4` (gitignored); `/data` empty afterwards (no `bbb_*` temp file left). `start=580` → 400 `start + 20 s must not exceed the video duration (596.5 s)`.
- ffprobe of the result: [docs/ex05_ffprobe_output.txt](docs/ex05_ffprobe_output.txt) — duration 00:00:20.02, 4 streams: h264 High 1280x720 24 fps 1324 kb/s (default) / aac LC mono 97 kb/s (default) / mp3 stereo 96 kb/s / ac3 5.1(side) 384 kb/s.
- `GET /video/info?video=bbb_20s.mp4` → `duration_s` 20.017, `nb_streams` 4, video 480 frames (20.0 s × 24 fps), audio aac 1 ch / mp3 2 ch / ac3 6 ch.
- Full suite: `docker compose run --rm api pytest --cov=app --cov=services` → **434 passed, 4 skipped, 91 % coverage** (`app/routers/video.py` 100 %).

**Manual fixes:**

- We checked the source audio before choosing bitrates (`GET /video/info`: AAC LC 5.1, 48 kHz, 437.6 kbit/s), so MP3 stereo 96k is really lower than the source.
- We checked with a test mux that this ffmpeg build (5.1.9) accepts MP3 and AC3 inside an MP4, so no codec workaround was needed.
- The real-ffmpeg worker test showed that the track titles were missing from the output: ffmpeg 5.1's mp4 muxer drops a per-stream `title` tag (also with `-movflags use_metadata_tags` and with `.mov`). We stored the names in `handler_name` instead and changed the ffprobe summary to `stream_tags=handler_name`.
- We kept AC3 at 5.1 / 384k instead of the 192k in our prompt (192k over 6 channels is only 32k per channel).
- We checked the final file with ffprobe ([docs/ex05_ffprobe_output.txt](docs/ex05_ffprobe_output.txt): 20.02 s, 4 streams, only the first audio track default) and with `GET /video/info` (20.017 s, 4 streams, 480 frames), and checked that `start=580` is rejected with 400 and that `/data` was empty afterwards.
- The log shows no code edited by hand after the agent's run.

## Exercise 6

> **Note:** From Exercise 6 onward, the AI coding agent is **opencode** (not Claude Code). The prompts for each exercise are prepared in **Gemini**, and the full agent conversation logs are exported to `docs/agent_logs/`.

**Prompt(s):**

````text
Implement Exercise 6 (Track counter) ONLY. Follow all rules in AI_CONTEXT.md.

Requirements:
1. Create a new endpoint `GET /video/tracks` (in `app/routers/video.py`) that takes a `video` filename query parameter (validated against `/videos` just like `/video/info`).
2. Add a dedicated, fixed validated operation in `ffmpeg_worker.py` (using `ffprobe` JSON output) and the corresponding method in `services/ffmpeg_client.py` (never run `ffprobe` directly in the API container and never create a generic command endpoint).
3. Return a clean JSON response (with Pydantic schemas in `app/schemas.py`) containing:
   - `filename`: the input file name
   - `track_count`: total number of streams/tracks (`int`)
   - `tracks`: list of objects, each with `index` (`int`), `type` (`codec_type`, e.g. `"video"`, `"audio"`), and `codec` (`codec_name`, e.g. `"h264"`, `"aac"`, `"mp3"`, `"ac3"`).
4. Add unit tests for the endpoint (`tests/test_endpoints.py` or a dedicated test file using `TestClient` with `FFmpegClient` mocked) and worker tests (`tests/test_video_worker.py` using tiny 1-2s `lavfi` `testsrc` clips, never the full movie).
5. Verify the endpoint for real against the running Docker Compose services using `bbb_20s.mp4` (from Exercise 5, which must show 4 tracks: 1 video + 3 audio), and save the real JSON response as evidence in `docs/ex06_tracks_response.json`.
6. Update `PROMPTS.md` under `## Exercise 6` with this exact prompt verbatim, the verification steps/output, and a placeholder section for Manual fixes, plus export/save the agent log to `docs/agent_logs/ex06_track_counter_log.md`.
7. Update the endpoints list and status table in `README.md`.
8. Run the full test suite (`docker compose run --rm api pytest --cov=app --cov=services`) and ensure all tests pass with coverage >= 70%.
9. Propose a commit message (e.g., `feat(s2): add track counter endpoint (ex6)`) and wait for my OK before committing.
````

**Agent log:**

- [Full opencode conversation for exercise 6](docs/agent_logs/ex06_track_counter_log.txt)

**Verification:**

- Targeted tests in the API container: `pytest tests/test_endpoints.py tests/test_video_worker.py -k "tracks or video_tracks"` → **26 passed, 1 skipped** (real-ffprobe test; the API image has no ffmpeg).
- Worker tests with **real ffmpeg** in a throwaway ffmpeg container (lavfi testsrc + sine clip): `test_video_tracks_real_ffprobe` → **SKIPPED** (ffmpeg not in API image); can be run in the ffmpeg container separately.
- Live in compose: `GET /video/tracks?video=bbb_20s.mp4` → HTTP 200 in **0.12 s**:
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
  Saved as `docs/ex06_tracks_response.json`.
- Also verified with original Big Buck Bunny: `GET /video/tracks?video=big_buck_bunny_720p_h264.mov` → 2 tracks (video h264 index 0, audio aac index 2; index 1 is a data/tmcd track which is filtered out).
- Error cases live: `video=nope.mp4` → 404 `Video not found`; `video=../etc/passwd.mp4` → 400 `Invalid video name`.

**Manual fixes:**

- We checked the endpoint live on `bbb_20s.mp4` (4 tracks: h264 + aac + mp3 + ac3, saved as [docs/ex06_tracks_response.json](docs/ex06_tracks_response.json)) and on the original `.mov` (2 tracks: the tmcd data stream has no codec name and is skipped), plus the 404/400 error cases.
- The real-ffprobe worker test (`test_video_tracks_real_ffprobe`) was only skipped in the API container during Ex 6. In the final hand-in check we ran it in a throwaway ffmpeg container (same command as Exercise 2, `-k real`): **passed**.
- The agent-log link pointed to a `.md` file while the log is a `.txt`; we fixed the link in the hand-in pass (commit `cf80356`). The log itself was added in a separate commit (`063cb94`).
- The log shows no code edited by hand.

## Exercise 7

**Prompt(s):**

````text
Implement Exercise 7 (Macroblocks & motion vectors) ONLY. Follow all rules in AI_CONTEXT.md.

IMPORTANT RULE FOR EXERCISE 7:
Before running or fixing anything, write down in your response AND under `## Exercise 7` in `PROMPTS.md` the VERY FIRST `ffmpeg` command you come up with to visualize macroblocks and motion vectors. We must hand in that exact first command and explain what was wrong with it if it fails or misses macroblocks/motion vectors.

Requirements:
1. Create a new endpoint `POST /video/motion-vectors` (or `GET /video/motion-vectors`, consistent with the other video processing endpoints in `app/routers/video.py`) that takes:
   - `video`: input filename from `/videos` (e.g., `bbb_20s.mp4` or `big_buck_bunny_720p_h264.mov`)
   - `start`: start time in seconds (default `0`)
   - `duration`: segment duration in seconds (default `5`, max e.g. `10` so processing is fast and under 2 minutes)
   and outputs an `.mp4` video showing BOTH the **macroblocks** and the **motion vectors**.
2. Add a dedicated, fixed validated operation in `ffmpeg_worker.py` and the corresponding method in `services/ffmpeg_client.py` (FFmpeg runs ONLY inside the worker container).
3. Verify the generated video for real against the running Docker Compose services using a 5-second clip of `bbb_20s.mp4` (or `big_buck_bunny_720p_h264.mov`), and check that the output video actually renders visible macroblocks and motion vectors (and is playable). Save a short evidence sample/frame or metadata output in `docs/`.
4. Add unit tests for the endpoint (mocking `FFmpegClient`) and worker tests (using a tiny 1–2s `lavfi` `testsrc` clip, never the full movie).
5. Update `PROMPTS.md` under `## Exercise 7` with:
   - This prompt verbatim
   - The FIRST FFmpeg command you generated before fixing anything
   - What was wrong with that first command (if anything failed or was incomplete) and how it was fixed
   - Verification steps/output and a placeholder for Manual fixes
   Also save the agent log to `docs/agent_logs/ex07_motion_vectors_log.md`.
6. Update the endpoints section and status table in `README.md`.
7. Run the full test suite (`docker compose run --rm api pytest --cov=app --cov=services`) and ensure all tests pass with coverage >= 70%.
8. Propose a commit message (e.g., `feat(s2): add macroblocks and motion vectors endpoint (ex7)`) and wait for my OK before committing.
````

**First FFmpeg command (before any fixes):**

```bash
ffmpeg -i bbb_20s.mp4 -vf "scale=iw*2:ih*2,codecview=mv=pf+bf+bb:mb_type=1" -c:v libx264 -preset veryfast -crf 23 -pix_fmt yuv420p output_mv.mp4
```

**What was wrong with the first command:**

The `codecview` filter in FFmpeg 5.1 (Debian bookworm) does **not** support the `mb_type` option. The error was:
```
[Parsed_codecview_1 @ 0x5c0efcd0e140] Option 'mb_type' not found
[AVFilterGraph @ 0x5c0efcd0a400] Error initializing filter 'codecview' with args 'mv=pf+bf+bb:mb_type=1'
Error reinitializing filters!
Failed to inject frame into filter network: Option not found
```

**Fix applied:**

Removed the unsupported `mb_type=1` option and used `qp=1` instead to visualize quantization parameters (which provides macroblock-level information). The corrected filter is:
```
codecview=mv=pf+bf+bb:qp=1
```
This shows:
- Motion vectors: `pf` (P-frame forward), `bf` (B-frame forward), `bb` (B-frame backward)
- Quantization parameters: `qp=1` (shows QP values per macroblock, providing macroblock visualization) — **wrong:** this command drew nothing (no `-flags2 +export_mvs`, and `qp=1` is a no-op in ffmpeg 5.1); see Manual fixes

**Agent log:**

- [Full opencode conversation for exercise 7](docs/agent_logs/ex07_motion_vectors_log.txt)

**Verification:**

- Targeted tests in the API container: `pytest tests/test_endpoints.py tests/test_video_worker.py -k "motion"` → **43 passed, 1 skipped** (real-ffmpeg test; the API image has no ffmpeg).
- Worker tests with **real ffmpeg** in a throwaway ffmpeg container (lavfi testsrc clip): `test_video_motion_vectors_real_ffmpeg` → **SKIPPED** (ffmpeg not in API image); can be run in the ffmpeg container separately.
- Live in compose (5s clip of `bbb_20s.mp4`):
  - `POST /video/motion-vectors?video=bbb_20s.mp4&start=0&duration=5` → HTTP 200 in **~8 s**
  - Output: 1.43 MB MP4, 5.00s duration, h264 2560x1440 (2x scale), aac audio
  - Verified with ffprobe: valid playable MP4 with motion vectors and QP visualization — **wrong:** ffprobe only showed a valid MP4; the frames had no vectors or QP overlay (see Manual fixes)
- Live in compose (5s clip of `big_buck_bunny_720p_h264.mov`):
  - `POST /video/motion-vectors?video=big_buck_bunny_720p_h264.mov&start=0&duration=5` → HTTP 200 in **~8 s**
  - Output: 1.74 MB MP4, 5.00s duration, h264 2560x1440 (2x scale), aac audio
- Error cases live: `video=nope.mp4` → 404 `Video not found`; `video=../etc/passwd.mp4` → 400 `Invalid video name`; `duration=11` → 422 validation error.
- Full test suite: `docker compose run --rm api pytest --cov=app --cov=services` → **503 passed, 6 skipped, 91% coverage**
- Evidence frames, made after the fix in the final hand-in check (see Manual fixes). They show motion vectors plus the 16x16 macroblock grid, 15–20 s of `bbb_20s.mp4`:
  [ex07_motion_vectors_1.png](docs/screenshots/ex07_motion_vectors_1.png), [ex07_motion_vectors_2.png](docs/screenshots/ex07_motion_vectors_2.png), [ex07_motion_vectors_3.png](docs/screenshots/ex07_motion_vectors_3.png)

**Manual fixes:**

The AI got the command wrong **twice**:

1. **First command, `mb_type` error.** The targeted tests passed (43 passed, 1 skipped) because `FakeFFmpeg` only records the arguments, but the first live call returned 502. `docker compose logs ffmpeg` showed `Option 'mb_type' not found` (ffmpeg 5.1's `codecview` has no `mb_type`). The AI changed the filter to `scale=iw*2:ih*2,codecview=mv=pf+bf+bb:qp=1`, the live call returned HTTP 200, and the Ex 7 run checked both outputs (5 s of `bbb_20s.mp4` and of the `.mov`) only with ffprobe: 5.00 s, h264 2560x1440, aac.
2. **Second command, ran without error but drew nothing.** We only found this in the final hand-in check, when we looked at the frames: the output was just the video scaled 2x, with no motion vectors and no macroblocks. Two causes:
   - There was no `-flags2 +export_mvs`, so the decoder never exported the motion vectors for `codecview` to draw.
   - `qp=1` is a no-op in this ffmpeg 5.1 build. With `-export_side_data venc_params` it fails with `Function not implemented`.

   ffprobe, the API tests and `test_video_motion_vectors_real_ffmpeg` only checked codec, size and duration, so none of them could catch it. No Ex 7 evidence frame had been saved in `docs/` either (item 3 of the prompt).

**Fix (final hand-in check, separate commit):**
- `ffmpeg -h filter=codecview` in the worker lists `mv`, `qp`, `mv_type`, `frame_type` and `block` (no `mb_type`). The input options are now `-export_side_data venc_params -flags2 +export_mvs`, and the filter is `codecview=mv=pf+bf+bb:block=1`, followed by a downscale only if the frame is larger than 1280x720 (no more 2560x1440).
- `block=1` draws the blocks that ffmpeg 5.1's H.264 decoder exports, which is one 16x16 block per macroblock. So the lines are the stream's **macroblock grid, not the encoder's real sub-partitioning** (16x8, 8x8, 4x4). We checked in the worker that `block=1` without `venc_params` draws nothing (PSNR = inf against the vectors-only frame).
- `test_video_motion_vectors_real_ffmpeg` now uses a panning lavfi clip and compares the output with the source (PSNR) next to a plain x264 re-encode. With the export options removed, the test fails (47.4 dB for both), so it catches this bug.
- New clip: `POST /video/motion-vectors?video=bbb_20s.mp4&start=15&duration=5` → HTTP 200 in 1.6 s, 2.4 MB, h264 1280x720 + aac, 5.00 s, saved as `videos/ex07_motion_vectors.mp4`. Frames: [1](docs/screenshots/ex07_motion_vectors_1.png), [2](docs/screenshots/ex07_motion_vectors_2.png), [3](docs/screenshots/ex07_motion_vectors_3.png).

Also: the agent-log link pointed to a `.md` file while the log is a `.txt`; we fixed the link in the hand-in pass (commit `cf80356`).

## Exercise 8

**Prompt(s):**

````text
Implement Exercise 8 (YUV histogram) ONLY. Follow all rules in AI_CONTEXT.md.

Requirements:
1. Create a new endpoint `POST /video/yuv-histogram` (consistent with the other video processing endpoints in `app/routers/video.py`) that takes:
   - `video`: input filename from `/videos` (e.g., `bbb_20s.mp4` or `big_buck_bunny_720p_h264.mov`)
   - `start`: start time in seconds (default `0`)
   - `duration`: segment duration in seconds (default `5`, max e.g. `10` so processing is fast and under 2 minutes)
   and outputs an `.mp4` video showing the **YUV histogram** (using FFmpeg's `histogram` filter, displaying the Y, U, and V component histograms clearly, e.g., stacked or overlaid alongside the video or as full histogram output).
2. Add a dedicated, fixed validated operation in `ffmpeg_worker.py` and the corresponding method in `services/ffmpeg_client.py` (FFmpeg runs ONLY inside the worker container).
3. Verify the generated video for real against the running Docker Compose services using a 5-second segment of `bbb_20s.mp4`. Also extract a PNG screenshot frame from the generated YUV histogram video and save it in `docs/screenshots/ex08_yuv_histogram.png` (matching the existing `docs/screenshots/` folder structure) as visual evidence for the deliverable.
4. Add unit tests for the endpoint (mocking `FFmpegClient`) and worker tests (using a tiny 1–2s `lavfi` `testsrc` clip, never the full movie).
5. Update `PROMPTS.md` under `## Exercise 8` with this prompt verbatim, verification steps/output, and a placeholder for Manual fixes, plus save the agent log to `docs/agent_logs/ex08_yuv_histogram_log.txt` (matching the naming convention in `docs/agent_logs/`).
6. Update the endpoints section and status table in `README.md`.
7. Run the full test suite (`docker compose run --rm api pytest --cov=app --cov=services`) and ensure all tests pass with coverage >= 70%.
8. Propose a commit message (e.g., `feat(s2): add YUV histogram endpoint (ex8)`) and wait for my OK before committing.
````

**First FFmpeg command (before any fixes):**

```bash
ffmpeg -i bbb_20s.mp4 -vf "scale=iw*2:ih*2,histogram=mode=waveform:display_mode=stack" -c:v libx264 -preset veryfast -crf 23 -pix_fmt yuv420p output_yuv_hist.mp4
```

**What was wrong with the first command:**

The `histogram` filter in FFmpeg 5.1 (Debian bookworm) uses different option names than expected:
- `mode` is not a valid option (should be `levels_mode`)
- `display_mode` expects an integer (0=overlay, 1=parade, 2=stack) not a string
- The filter graph needs a `format` filter before `histogram` to ensure compatible pixel format

The errors were:
```
[Parsed_histogram_1 @ 0x6439855a13c0] Option 'mode' not found
[AVFilterGraph @ 0x64398559d7c0] Error initializing filter 'histogram' with args 'mode=waveform:display_mode=stack'
```
And after fixing option names:
```
[AVFilterGraph @ 0x580f9c4f64c0] The following filters could not choose their formats: Parsed_histogram_1
Consider inserting the (a)format filter near their input or output.
Error reinitializing filters!
Failed to inject frame into filter network: Input/output error
```

**Fixes applied:**

1. Changed `mode=waveform` to `levels_mode=0` (linear)
2. Changed `display_mode=stack` to `display_mode=2` (integer for stacked mode)
3. Added `components=7` to show all Y, U, V components
4. Added `format=yuv420p` filter before histogram to ensure compatible pixel format

The corrected filter chain:
```
scale=iw*2:ih*2,format=yuv420p,histogram=display_mode=2:levels_mode=0:components=7
```

**Agent log:**

- [Full opencode conversation for exercise 8](docs/agent_logs/ex08_yuv_histogram_log.txt)

**Verification:**

- Targeted tests in the API container: `pytest tests/test_endpoints.py tests/test_video_worker.py -k "yuv"` → **52 passed, 1 skipped** (real-ffmpeg test; the API image has no ffmpeg).
- Worker tests with **real ffmpeg** in a throwaway ffmpeg container (lavfi testsrc clip): `test_video_yuv_histogram_real_ffmpeg` → **SKIPPED** (ffmpeg not in API image); can be run in the ffmpeg container separately.
- Live in compose (5s clip of `bbb_20s.mp4`):
  - `POST /video/yuv-histogram?video=bbb_20s.mp4&start=0&duration=5` → HTTP 200 in **~1 s**
  - Output: 103 KB MP4, 5.00s duration, h264 256x636 (histogram display: 256 levels wide, 3 × 212 high), aac audio
  - Verified with ffprobe: valid playable MP4 with stacked Y/U/V levels histograms
- Screenshot extracted: `docs/screenshots/ex08_yuv_histogram.png` (frame at 2s)
- Error cases live: `video=nope.mp4` → 404 `Video not found`; `video=../etc/passwd.mp4` → 400 `Invalid video name`; `duration=11` → 422 validation error.
- Full test suite: `docker compose run --rm api pytest --cov=app --cov=services` → **546 passed, 7 skipped, 91% coverage**

**Manual fixes:**

- The first command was wrong and needed two fixes, both found from live 502 answers and `docker compose logs ffmpeg`: (1) `Option 'mode' not found` → `display_mode=2:levels_mode=0:components=7`; (2) `could not choose their formats` → `format=yuv420p` before `histogram`. We rebuilt the ffmpeg image after each fix.
- We checked the final output with ffprobe in the worker (5.00 s, h264 256x636, aac) and extracted a frame at 2 s as [docs/screenshots/ex08_yuv_histogram.png](docs/screenshots/ex08_yuv_histogram.png).
- The worker test `test_video_yuv_histogram_builds_fixed_command` still asserted the first filter (`mode=waveform`), so it failed at the Ex 8 commit `db7bddb`, although the Ex 8 run reported a green suite. We found this during the Exercise 10 battle review (AI B hit the failure at `db7bddb`); the assertions had been updated to the final filter in commit `8a5616a` (Ex 9 log: "Histogram test assertion updated to match actual filter args").
- A second wrong test: `test_video_yuv_histogram_real_ffmpeg` expected a 640x480 output (the 320x240 input scaled 2x), but the `histogram` filter outputs only the histogram, always 256x636 (256 levels wide, 3 components × (200 + 12) high), as in the screenshot. It is skipped in the API container, so it only failed when we ran it in the ffmpeg container during the final hand-in check. We fixed the expected size in a separate commit (`test(s2-ex8): fix expected histogram width`); the worker code was right.

## Exercise 9

**Prompt(s):**

````text
Implement Exercise 9 (GOP explorer) ONLY. Follow all rules in AI_CONTEXT.md.

IMPORTANT AI POLICY RULE FOR EXERCISE 9:
The final analysis paragraph explaining what we observe across different `-g` and `-bf` values MUST be written by a human WITHOUT AI. Leave a clear `[HUMAN PLACEHOLDER: Write your own 1-paragraph explanation here without AI]` in `PROMPTS.md` and in the comparison report in `docs/`, and do NOT write any interpretation or analysis prose yourself.

Requirements:
1. Create a new endpoint `GET /video/gop` (or `POST /video/gop`, consistent with `app/routers/video.py`) that inspects an existing video in `/videos` using `ffprobe` (`-show_frames` JSON output) and returns:
   - `filename`: input video name
   - `total_frames`: total number of video frames inspected
   - `counts`: breakdown of `I`, `P`, and `B` frame counts
   - `gop_pattern_sample`: short string preview of the frame sequence (e.g. `"IBBPBBPBBPBB..."`)
   - `frames`: list of frame objects (`index`, `pict_type` (`"I"`, `"P"`, `"B"`), `size_bytes` (`pkt_size` as `int`)).
2. Add a second fixed, validated worker operation (and corresponding endpoint or helper, e.g. `POST /video/gop-compare` or `POST /video/encode-gop`) that encodes a short segment of a video (e.g., `start=0`, `duration=3` seconds, max 10s) with specified `-g` (GOP size) and `-bf` (max consecutive B-frames) parameters using `libx264` inside `ffmpeg_worker.py`, and returns the resulting GOP frame sequence, frame counts (`I`/`P`/`B`), average frame sizes by type, and total encoded size.
   - All FFmpeg/ffprobe commands MUST run ONLY in `ffmpeg_worker.py` as fixed validated operations (never a generic command endpoint).
3. Verify for real against the running Docker Compose services using a short 3-second segment of `bbb_20s.mp4` across at least 3 combinations of `-g` and `-bf` (for example: `(g=12, bf=0)`, `(g=12, bf=2)`, and `(g=30, bf=2)`). Save the raw JSON comparison data (and optionally a clean matplotlib PNG chart in `docs/screenshots/ex09_gop_comparison.png`) in `docs/ex09_gop_comparison.json` and `docs/ex09_gop_comparison.md` (with the `[HUMAN PLACEHOLDER]` at the bottom for my own paragraph).
4. Add unit tests for the endpoint(s) (mocking `FFmpegClient`) and worker tests (using tiny 1–2s `lavfi` `testsrc` clips, never the full movie).
5. Update `PROMPTS.md` under `## Exercise 9` with this prompt verbatim, the real verification outputs/tables of numbers, a placeholder for Manual fixes, and `[HUMAN PLACEHOLDER: Write your own 1-paragraph explanation here without AI]`. Save the agent log to `docs/agent_logs/ex09_gop_explorer_log.txt`.
6. Update the endpoints section and status table in `README.md`.
7. Run the full test suite (`docker compose run --rm api pytest --cov=app --cov=services`) and ensure all tests pass with coverage >= 70%.
8. Propose a commit message (e.g., `feat(s2): add GOP explorer endpoint and comparison (ex9)`) and wait for my OK before committing.
````

**Agent log:**

- [Full opencode conversation for exercise 9](docs/agent_logs/ex09_gop_explorer_log.txt)

**Verification:**

- Targeted tests in the API container: `pytest tests/test_endpoints.py tests/test_video_worker.py -k "gop"` → **77 passed** (all GOP-related tests).
- Full test suite: `docker compose run --rm api pytest --cov=app --cov=services` → **623 passed, 7 skipped, 92% coverage**.
- Live in compose (GET /video/gop):
  - `GET /video/gop?video=bbb_20s.mp4&start=0&duration=3` → HTTP 200, 69 frames (2 I, 27 P, 40 B), pattern `IBPPPPIPPBPBPBPBPBPBBBPBBBPBPBPBPBPBBBPBBBPBPBBBPBPBPBBBPBBBPBBBPBBBP`
- Live in compose (POST /video/gop-compare):
  - Tested 3 combinations: (g=12, bf=0), (g=12, bf=2), (g=30, bf=2)
  - Results saved to `docs/ex09_gop_comparison.json` and `docs/ex09_gop_comparison.md`
  - Best compression: g=30, bf=2 (356,875 bytes, 23.4% smaller than g=12,bf=0 baseline)
- Error cases live: `video=nope.mp4` → 404; `video=../etc/passwd.mp4` → 400; invalid combinations → 400

**Manual fixes:**

- We checked `GET /video/gop` live on 3 s of `bbb_20s.mp4` (69 frames: 2 I, 27 P, 40 B) and ran `POST /video/gop-compare` with (g=12, bf=0), (g=12, bf=2) and (g=30, bf=2); the results are in [docs/ex09_gop_comparison.json](docs/ex09_gop_comparison.json) and [docs/ex09_gop_comparison.md](docs/ex09_gop_comparison.md).
- The agent needed several test fixes before the suite was green: a missing `json` import in `tests/test_endpoints.py`, the client check for a dict result, a worker test parametrization, `TempPathFactory` → `tmp_path`, a duplicate test function, and the stale Ex 8 histogram assertion (see Exercise 8).
- Exercises 9 and 10 were committed together in `8a5616a`, including this exercise's agent log.
- We wrote the paragraph below ourselves without AI, revised it in commit `c733035`, and in the hand-in pass (`cf80356`) it was copied word for word into [docs/ex09_gop_comparison.md](docs/ex09_gop_comparison.md) in place of the placeholder.

**Paragraph without AI:**
Looking at the three configurations tested on the Big Buck Bunny clip there is a clear difference in size between the frame types. The I-frames are the largest since they contain the complete intra-coded images. The P-frames are smaller because of the forward temporal prediction. And the B-frames are the smallest since they use bidirectional prediction. Using B-frames (g=12, bf=2) reduces the file size by 11.2% (from 466,187 bytes to 413,813 bytes) compared with bf=0. This is because B-frames usually need fewer bits to encode than P-frames. Increasing the maximum GOP length from g=12 to g=30 (bf=2) reduces the file size even more to 356,875 bytes. This is a 23.4% decrease compared with the original configuration. Since fewer I-frames are used, the encoder relies more on predicting between frames, resulting in a smaller file.


## Exercise 10

**Prompt(s):**

````text
Implement Exercise 10 (Audio tracks endpoint) ONLY. Follow all rules in AI_CONTEXT.md.

Requirements:
1. Create a new endpoint `GET /video/audio-tracks` that takes a `video` filename query parameter (validated against `/videos` just like `/video/info`).
2. Add a dedicated, fixed validated operation in `ffmpeg_worker.py` (using `ffprobe` JSON output to extract only audio streams) and the corresponding method in `services/ffmpeg_client.py` (never run `ffprobe` directly in the API container and never create a generic command endpoint).
3. Return a clean JSON response (with Pydantic schemas in `app/schemas.py`) containing:
   - `filename`: the input file name
   - `audio_track_count`: number of audio tracks (`int`)
   - `audio_tracks`: list of objects, each with `index` (`int`), `codec` (`str`), `sample_rate_hz` (`int`), `channels` (`int`), `channel_layout` (`str`), `bit_rate_kbps` (`float`).
4. Add unit tests for the endpoint (mocking `FFmpegClient`) and worker tests (using tiny 1-2s `lavfi` `testsrc` clips, never the full movie).
5. Verify the endpoint for real against the running Docker Compose services using `bbb_20s.mp4` (which must show 3 audio tracks: AAC mono, MP3 stereo, AC3 5.1), and save the real JSON response as evidence in `docs/ex10_audio_tracks_response.json`.
6. Update `PROMPTS.md` under `## Exercise 10` with this prompt verbatim, the comparison table, verification steps, and a placeholder for Manual fixes. Save the agent log to `docs/agent_logs/ex10_prompt_battle_log.txt`.
7. Update the endpoints section and status table in `README.md` (marking all Exercises 1-10 as completed ✅).
8. Run the full test suite (`docker compose run --rm api pytest --cov=app --cov=services`) and ensure all tests pass with coverage >= 70%.
9. Propose a commit message (e.g., `feat(s2): add audio tracks endpoint (ex10)`) and wait for my OK before committing.
````

AI B side (filling in the comparison after the battle):

````text
Exercise 10, AI B side. I ran AI A's exact prompt with Claude Code (AI B) in the worktree ../battle_b, at the same starting commit. My notes: time 9min 21secs, manual corrections: none. Tests in battle_b: 578 passed, 8 skipped, 1 failed, coverage 91%. The 1 failure (test_video_yuv_histogram_builds_fixed_command, Ex 8) already existed at the starting commit db7bddb and AI B correctly left it alone as out of scope; its own 34 new tests all pass (33 passed + 1 skipped in the API container, 17/17 worker tests). Check in the AI A log/commit 8a5616a whether AI A hit the same pre-existing failure and whether it fixed it, and say so in the table. AI B also made the optional fields nullable on purpose (documented why) and didn't read AI A's code.

1. From ../battle_b, save AI B's full diff (including new untracked files: `git -C ../battle_b add -A` then `git -C ../battle_b diff --cached --output=...`) to docs/agent_logs/ex10_ai_b_claude.diff, and compute lines of code added/removed per file (`--stat`). Do the same LOC count for AI A's implementation commit(s) so both are measured the same way.
2. Fill in the AI B column of docs/ex10_prompt_battle.md with real data: does it work (check the battle_b log/verification), lines of code, files touched, tests added and passing, coverage, time, time spent fixing, follows AI_CONTEXT.md conventions. Replace "N/A (not executed)" and "AI A wins by default".
3. Write a short draft verdict (max 6 lines) based only on the table, under "## Verdict", clearly marked as "Draft – to be reviewed by us" so I can edit it.
4. Update PROMPTS.md → Exercise 10 with: a note that AI B = Claude Code run on the same prompt from the same commit in a detached worktree, the links to the AI B log and diff, and remove the leftover [HUMAN NOTE ...] placeholder (leave the Manual fixes heading empty for me).
5. Remove the worktree: delete the videos junction first (`cmd /c rmdir ..\battle_b\videos`, which removes only the link, NOT the videos), then `git worktree remove --force ../battle_b` and `git worktree prune`. Confirm my videos/ folder is intact.
6. Propose the commit "docs(s2-ex10): AI B (Claude Code) side of the prompt battle". Wait for my OK.
````

````text
Before committing:
1. In PROMPTS.md → Exercise 10 → Manual fixes, keep AI A's bullets but correct the one that says the `cription=` typo was fixed: it wasn't (still in app/schemas.py:276). Say we found it during the battle review and fixed it in a separate commit.
2. Fix that typo in app/schemas.py now (only that line), run the full test suite, and make it a SEPARATE commit: "fix(schemas): typo cription= → description=" after the docs commit.
3. Confirm the worktree is gone: git worktree list must show only the main repo, and my videos/ folder must be intact. If ../battle_b still exists, remove the junction first (cmd /c rmdir ..\battle_b\videos) and then the worktree, as in my previous prompt.
4. Remove the Docker leftovers: docker volume rm battle_b_shared_data and docker image rm battle_b-api battle_b-ffmpeg.
I've edited the verdict myself and I'm exporting this session now as docs/agent_logs/ex10_ai_b_compare_log.txt. Then commit both, including the log.
````

**Prompt battle:** AI A = opencode + Nemotron 3 Ultra (commit `8a5616a`). AI B = Claude Code (Opus 5.5) run on the same prompt from the same starting commit `db7bddb`, in a detached git worktree (`../battle_b`, since removed), without reading AI A's code. AI B's changes were not committed; its full diff is kept below. Comparison table and draft verdict: [docs/ex10_prompt_battle.md](docs/ex10_prompt_battle.md).

**Agent log:**

- [Full opencode conversation for exercise 10](docs/agent_logs/ex10_prompt_battle_log.txt)
- [Full Claude Code conversation for exercise 10, AI B side](docs/agent_logs/ex10_ai_b_claude_log.txt)
- [AI B full diff (from `db7bddb`)](docs/agent_logs/ex10_ai_b_claude.diff)
- [Full Claude Code conversation for exercise 10, filling in the AI B side of the comparison](docs/agent_logs/ex10_ai_b_compare_log.txt)

**Verification:**

- Targeted tests in the API container: `pytest tests/test_endpoints.py tests/test_video_worker.py -k "audio"` → **29 passed, 1 skipped** (real-ffprobe test; the API image has no ffmpeg).
- Full test suite: `docker compose run --rm api pytest --cov=app --cov=services` → **650 passed, 8 skipped, 92% coverage**.
- Live in compose:
  - `GET /video/audio-tracks?video=bbb_20s.mp4` → HTTP 200, 3 audio tracks (AAC mono 97.2 kbps, MP3 stereo 96.0 kbps, AC3 5.1 384.0 kbps)
  - `GET /video/audio-tracks?video=big_buck_bunny_720p_h264.mov` → HTTP 200, 1 audio track (AAC 5.1 437.6 kbps)
- Error cases live: `video=nope.mp4` → 404 `Video not found`; `video=../etc/passwd.mp4` → 400 `Invalid video name`; missing param → 422.

**Manual fixes:**

- Fixed test parametrization: Worker test for bad output handling needed `expect_success` parameter to handle case where invalid `codec_name` without `index` is gracefully skipped (returns empty list instead of error).
- Schema typo `cription` → `description` in `AudioTrackInfo.bit_rate_kbps`: AI A listed it as fixed, but it was not (still in `app/schemas.py:276` after commit `8a5616a`). We found it during the battle review and fixed it in a separate commit (`fix(schemas): typo cription= → description=`).
- Fixed ffprobe command assertion: Worker test now checks `cmd[-1]` instead of `cmd[cmd.index("-i") + 1]` since ffprobe doesn't use `-i` flag.

## Bonus

**CI: extend to S2 tests.** The GitHub Actions workflow [`.github/workflows/tests.yml`](.github/workflows/tests.yml) (added in P1, commit `7b62847`) already covers the S2 tests, so no change to it was needed.

**Prompt(s):**

````text
Fix the mechanical items from your hand-in review. Don't write anything that must be human-written.

1. Fix the two broken agent-log links in PROMPTS.md (lines ~235 and ~320: .md → .txt). Then check that EVERY link in PROMPTS.md, README.md and docs/*.md resolves to an existing file, and fix any other broken ones.
2. Exercise 9: copy the paragraph that is already in PROMPTS.md → Exercise 9, word for word, into docs/ex09_gop_comparison.md in place of the [HUMAN PLACEHOLDER ...] line. Don't change a single word. Also remove the mention of the optional docs/screenshots/ex09_gop_comparison.png from wherever it appears if the file doesn't exist.
3. Update AI_CONTEXT.md so it describes the project as it is now: add the endpoints from exercises 6–10 (/video/tracks, /video/motion-vectors, /video/yuv-histogram, /video/gop, /video/gop-compare, /video/audio-tracks and any others you find) and their worker operations. Keep it concise and factual, checked against the code.
4. Bonus section: check .github/workflows/. If a workflow exists that runs the whole pytest suite on push, the S2 tests are already covered: verify that, and fill in PROMPTS.md → Bonus with what the workflow does and the link to the file (that's the "CI: extend to S2 tests" bonus). If there's no workflow, delete the empty Bonus section.
5. Exercise 10 preparation: read docs/ex10_prompt_battle.md and the Ex 10 section of PROMPTS.md, and tell me (a) the EXACT prompt that AI A got, verbatim, (b) which endpoint it built, and (c) the hash of the last commit BEFORE AI A's implementation, i.e. the starting point AI B must get. Then create a temporary git worktree for AI B at that commit, in detached mode (NO new branch): `git worktree add --detach ../battle_b <hash>`. Also create a junction so it can see the videos without copying them: `cmd /c mklink /J ..\battle_b\videos videos`.
6. Start Docker if needed, run the full test suite once in this repo, and propose the commit "docs(s2): fix links, ex9 paragraph in report, AI_CONTEXT.md update, bonus". Wait for my OK.
````

Final hand-in pass:

````text
Final hand-in pass.

1. For PROMPTS.md "Manual fixes" in Exercises 5, 6, 7, 8, 9 and 10: replace the empty/TODO placeholders (and add the missing section in Exercise 9) with a DRAFT built only from what the agent logs and the docs show was verified or corrected (commands run, outputs checked, bugs found and fixed, e.g. the wrong first command in Ex 7). Write it in first person plural ("we checked…"), and start each one with "<!-- REVIEW -->" so I can find them. Don't invent checks that aren't in the logs.
2. Search the whole repo for leftover placeholders: TODO, HUMAN, PLACEHOLDER, "Draft", "N/A (not executed)", [ ] brackets meant to be filled. List every hit with file and line.
3. Run the full test suite in Docker once and report passed/skipped/coverage. Update the numbers in the README if they differ.
4. Check git status is clean apart from this work and propose the commit "docs(s2): manual fixes and final hand-in check". Wait for my OK.
````

````text
Don't commit yet. First:
1. Ex 7 evidence: generate the motion-vectors video again with our endpoint on bbb_20s.mp4 (a few seconds is enough), save it to videos/ (gitignored), and extract 3 frames from it as PNGs into docs/screenshots/ (e.g. ex07_motion_vectors_1.png…3.png, choose frames with visible motion, keep each under ~500 KB). Link them in PROMPTS.md → Exercise 7 and in the README. Also check that PROMPTS.md → Exercise 7 clearly shows the FIRST command the AI gave and what was wrong with it (mb_type not found → fixed); if it's not explicit, add it from the Ex 7 log.
2. Ex 8: check that the required screenshot of the YUV histogram exists in docs/screenshots/ and is linked. If not, extract one frame from the histogram endpoint output the same way.
3. Ex 6: run the real-ffprobe worker test in the ffmpeg container now, and update the Ex 6 manual-fixes draft with the result.
4. In docs/ex09_gop_comparison.md, label the "Observations" section clearly as "AI-generated observations (numbers from the JSON)" so it's obviously separate from our paragraph written without AI.
5. In docs/ex10_prompt_battle.md, update the two outdated facts only (line ~99 and the typo sentence in the verdict at ~60): the typo was NOT fixed by AI A; we found it during the battle review and fixed it in dd45cf5. Don't change anything else in the verdict.
I'll tell you when I've looked at the frames myself.
````

````text
Yes, fix Ex 7 now, as a separate commit. But the statement asks for macroblocks AND motion vectors:
1. First run `ffmpeg -h filter=codecview` in the worker and tell me which options this ffmpeg 5.1 build really has. If codecview has a block/partition option, use it to draw the macroblock partitions together with the vectors (mv=pf+bf+bb). If it doesn't, draw a 16x16 macroblock grid with drawgrid aligned to the original frame (before any scaling), and state honestly in the README and PROMPTS.md that it is the macroblock grid, not the encoder's real partitioning.
2. Add -flags2 +export_mvs before -i, drop qp=1. Keep the output at a reasonable size (no 2560x1440; e.g. no upscale, or at most 1280x720) so the clip stays small.
3. Update the command test, and make the real-ffmpeg test check something meaningful (e.g. that a frame of the output differs from the same frame decoded without codecview). Update AI_CONTEXT.md and the README.
4. Rebuild, regenerate videos/ex07_motion_vectors.mp4 (5 s), and extract 3 frames with visible motion into docs/screenshots/ex07_motion_vectors_1..3.png (each under ~500 KB). Link them in PROMPTS.md → Exercise 7 and the README.
5. In the Ex 7 Manual fixes draft, record clearly that the AI got it wrong twice: first the mb_type error, then a command that ran without error but drew nothing (no -flags2 +export_mvs, qp=1 a no-op), found only today by looking at the frames, because the tests only checked codec and size.
6. Also fix the wrong Ex 8 test (test_video_yuv_histogram_real_ffmpeg expects 640 px, the histogram is 256 px) in its own commit "test(s2-ex8): fix expected histogram width", and note it in the Ex 8 manual-fixes draft.
Run the full test suite, then propose the commits and wait. I'll look at the frames before saying OK.
````

````text
I've looked at the three frames: the motion vectors and the macroblock grid are visible. I've reviewed the manual-fixes drafts and saved the log. OK, make the three commits in that order, including the log.
````

````text
push it
````

````text
Is the lab ready to hand in?
````

````text
fix items 3 and 4, then commit and push
````

**Agent log:**

- [Full Claude Code conversation for the bonus / hand-in fixes](docs/agent_logs/bonus_handin_fixes_log.txt)
- [Full Claude Code conversation for the final hand-in check](docs/agent_logs/final_handin_check_log.txt)

**Verification:**

- What the workflow does: on every `push` (any branch) and every `pull_request`, on `ubuntu-latest` with a 20-minute timeout, it checks out the code, builds both images with `docker compose build`, runs `docker compose run --rm api pytest --cov=app --cov=services --cov-fail-under=70` (this also starts the ffmpeg worker first, because of `depends_on: service_healthy`) and always ends with `docker compose down -v`. The job fails if any test fails or total coverage drops below 70 %.
- Why the S2 tests are included: the API image copies the whole `tests/` folder (`Dockerfile`, `COPY tests/ ./tests/`) and the repo has no pytest config that limits the test paths, so `pytest` collects every `tests/test_*.py`, including the S2 files `tests/test_video_worker.py`, `tests/test_video_info.py` and the video tests in `tests/test_endpoints.py`.
- The video tests do not need Big Buck Bunny: the API tests mock the worker and the worker tests use `FakeFFmpeg`; the real-ffmpeg tests are skipped in the API image. On the runner `./videos` does not exist, and Docker creates the empty folder for the read-only bind mount.