# Exercise 10: Prompt Battle - AI Coding Agent Comparison

## Shared Prompt (Given to Both AIs)

```text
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
```

---

## Comparison Table

AI B = Claude Code (Opus 5.5), given AI A's exact prompt in a detached git worktree
(`../battle_b`) at the same starting commit `db7bddb`, without reading AI A's code.
Full AI B diff: [agent_logs/ex10_ai_b_claude.diff](agent_logs/ex10_ai_b_claude.diff).

| Metric | AI A (opencode + Nemotron 3 Ultra) | AI B (Claude Code, Opus 5.5) |
|--------|-------------------------------------|------------------------------|
| **Prompt given** | Same shared prompt (above) | Same shared prompt (above), same starting commit `db7bddb` |
| **Works out of the box?** | ✅ Yes, endpoint works; needed 3 test-fix iterations before the suite was green | ✅ Yes, first test run green for the new tests (33 passed + 1 skipped in API container, 17/17 worker tests in the ffmpeg container) |
| **Lines of code added/removed** ¹ | Ex 10 code + tests ≈ **+379**: worker +67, client +28, router +23, schemas +17, tests +244 (API +128, worker +116). Whole commit `8a5616a`: +1903 / −7 in 14 files, because it also contains the Ex 9 code, docs and logs | Code + tests **+451 / −1**: worker +91, client +28, router +31/−1, schemas +20, tests +281 (API +122, worker +159). Whole diff: +560 / −3 in 9 files |
| **Files touched** | Same 6 code/test files + README, PROMPTS, evidence JSON, battle doc, agent log (commit also bundles Ex 9 files) | 6 code/test files + README, PROMPTS, evidence JSON (9 files) |
| **Tests added / passing** | 30 audio tests (29 passed, 1 skipped real-ffprobe in API container); full suite 650 passed, 8 skipped, 0 failed ² | 34 audio tests (17 API/client + 17 worker incl. 1 real-ffprobe on a 1 s lavfi clip), all pass; full suite 578 passed, 8 skipped, **1 failed** (pre-existing, see ³) |
| **Coverage** | 92% total ² | 91% total (`app/routers/video.py` 100%) |
| **Pre-existing Ex 8 failure** ³ | Fixed: commit `8a5616a` updates the stale `test_video_yuv_histogram_builds_fixed_command` assertions (`mode=waveform` → `levels_mode=0`, `display_mode=2`, `components=7`); not mentioned in its log | Detected, checked that it also fails at `db7bddb`, and left alone as out of scope for Ex 10 (reported to the user) |
| **Time** | ~45 min | 9 min 21 s |
| **Time / iterations fixing issues** | 3 iterations (2 test failures fixed); `cription` typo listed as fixed but still in `app/schemas.py:276` | 0 iterations, 0 manual corrections |
| **Follows AI_CONTEXT.md conventions** | ✅ Worker-only ffprobe, fixed op, `resolve_video`, generic errors, tests with FakeFFmpeg | ✅ Same (fixed `ffprobe -select_streams a -show_entries ...`, 15 s timeout, `safe_video_path`, generic 502), rebuilt only changed images, didn't commit, left human parts as `_TODO (human)_` |
| **Real-world verification** | ✅ `bbb_20s.mp4` (3 tracks) and `big_buck_bunny_720p_h264.mov` (1 track) | ✅ `bbb_20s.mp4` (3 tracks, HTTP 200 in 0.13 s), `.mov` (1 track, tmcd stream skipped), video-only file (0 tracks), `/data` empty afterwards |
| **Response format** | Clean JSON, optional fields nullable, no internal details leaked | Clean JSON; optional fields nullable on purpose (documented: some containers report no per-stream bitrate, a required field would turn that into a 502) |
| **Error handling** | 400/404/422/502 with generic messages | 400/404/422/502 with generic messages, also 502 on malformed worker data |

¹ Same method for both: `git diff --numstat` (AI B: `git diff --cached` of the worktree;
AI A: `git show --numstat 8a5616a`). AI A's commit mixes Ex 9 and Ex 10, so its Ex 10 numbers
count only the added lines in the audio-tracks blocks of each file (approximate, ±a few shared lines).
² AI A's suite numbers include the Ex 9 tests from the same commit, so they are not directly
comparable with AI B's (whose starting point had no Ex 9 code).
³ `test_video_yuv_histogram_builds_fixed_command` (Ex 8) already failed at `db7bddb`.

---

## Verdict

> Both agents built a working `GET /video/audio-tracks` that follows AI_CONTEXT.md and returns the same 3 tracks on `bbb_20s.mp4`.
> AI B was about 5× faster (9 min 21 s vs ~45 min), needed no fix iterations (AI A needed 3) and added more tests (34 vs 30), at the cost of ~70 more lines of code.
> AI A ended with a fully green suite because it also fixed the stale Ex 8 test; AI B left that pre-existing failure alone as out of scope, so "all tests pass" was not met on its side.
> Coverage is about the same (92% vs 91%), and AI A's `cription` typo was not fixed by AI A (we found it during the battle review and fixed it in `dd45cf5`).
> On this table, AI B wins on speed and reliability, AI A on finishing with a green suite.

### Strengths of AI A (opencode + Nemotron 3 Ultra):
- **Architecture adherence**: Strictly followed AI_CONTEXT.md - worker-only FFmpeg, fixed validated operations, proper validation, generic error messages
- **Test-first approach**: Wrote comprehensive tests (API + worker) before implementation
- **Iterative fixing**: Fixed test failures in 3 iterations without human intervention
- **Full test suite pass**: 650 passed, 8 skipped, 92% coverage
- **Real-world verified**: Both test videos (`bbb_20s.mp4` and `big_buck_bunny_720p_h264.mov`) return correct audio track info

### Weaknesses of AI A:
- Required 3 iterations to fix test parametrization issues (worker test parametrization for bad output handling)
- Minor typo in schema (`cription` instead of `description`) - cosmetic only
- Took ~45 minutes for full implementation + test fixes

### AI B (Claude Code, Opus 5.5):
- Run on the same prompt from the same commit (`db7bddb`) in a detached worktree, without reading AI A's code
- New tests green on the first run; verified live on 3 files plus the error cases; no manual corrections
- Optional fields made nullable on purpose, and the difference from the spec is documented
- Left the pre-existing Ex 8 test failure unfixed (out of scope), so the full suite had 1 failure

---

## Verification Steps Performed

1. **Environment check**: `docker compose ps` → both containers healthy
2. **Video list**: `GET /video/list` → shows `bbb_20s.mp4` and `big_buck_bunny_720p_h264.mov`
3. **Unit tests**: `pytest tests/test_endpoints.py tests/test_video_worker.py -k "audio"` → 29 passed, 1 skipped
4. **Full test suite**: `pytest --cov=app --cov=services` → 650 passed, 8 skipped, 92% coverage
5. **Live verification**:
   - `GET /video/audio-tracks?video=bbb_20s.mp4` → 3 audio tracks (AAC mono 97.2 kbps, MP3 stereo 96.0 kbps, AC3 5.1 384.0 kbps)
   - `GET /video/audio-tracks?video=big_buck_bunny_720p_h264.mov` → 1 audio track (AAC 5.1 437.6 kbps)
6. **Error cases**: Invalid video names → 404/400, missing param → 422

---

## Manual Fixes

- **Fixed test parametrization**: Worker test for bad output handling needed `expect_success` parameter to handle case where invalid `pict_type`/`codec_name` is gracefully skipped (returns empty list instead of error)
- **Schema typo not fixed by AI A**: `cription` → `description` in `AudioTrackInfo.bit_rate_kbps` was listed as fixed but was still in the code; we found it during the battle review and fixed it in `dd45cf5`
- **Fixed ffprobe command assertion**: Worker test now checks `cmd[-1]` instead of `cmd[cmd.index("-i") + 1]` since ffprobe doesn't use `-i` flag

---

## Agent Log

- AI A: [Full opencode conversation for exercise 10](agent_logs/ex10_prompt_battle_log.txt)
- AI B: [Full Claude Code conversation (AI B side)](agent_logs/ex10_ai_b_claude_log.txt), [AI B diff](agent_logs/ex10_ai_b_claude.diff)