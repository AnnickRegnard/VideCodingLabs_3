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

**Manual fixes:**

### Manual fixes / how I verified it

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

**Manual fixes:**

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

**Manual fixes:**

## Exercise 5

**Prompt(s):**

**Agent log:**

**Verification:**

**Manual fixes:**

## Exercise 6

**Prompt(s):**

**Agent log:**

**Verification:**

**Manual fixes:**

## Exercise 7

**Prompt(s):**

**Agent log:**

**Verification:**

**Manual fixes:**

## Exercise 8

**Prompt(s):**

**Agent log:**

**Verification:**

**Manual fixes:**

## Exercise 9

**Prompt(s):**

**Agent log:**

**Verification:**

**Manual fixes:**

## Exercise 10

**Prompt(s):**

**Agent log:**

**Verification:**

**Manual fixes:**

## Bonus

**Prompt(s):**

**Agent log:**

**Verification:**

**Manual fixes:**
