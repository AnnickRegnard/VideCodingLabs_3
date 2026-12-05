# Exercise 1 – Same task with and without the context file

Task given to Claude Code (Opus 5.5) in both runs, each after `/clear`:

> Add a GET /version endpoint that returns, as JSON, the API version and the FFmpeg version used by the backend. When done, summarise what you changed and how you verified it.

- **Without context:** run before `CLAUDE.md` / `AI_CONTEXT.md` existed in the working tree. Changes were then reverted.
  Evidence: [diff](agent_logs/ex01_without_context.diff), [log](agent_logs/ex01_without_context_log.txt).
- **With context:** `CLAUDE.md` imports [`AI_CONTEXT.md`](../AI_CONTEXT.md).
  Evidence: [diff](agent_logs/ex01_with_context.diff), [log](agent_logs/ex01_with_context_log.txt).
  Note: this diff was taken with the earlier run's log files already staged, so it also contains
  `docs/agent_logs/ex01_without_context*`. Those files are not part of the generated change.

## Comparison

| Criterion | Without context | With context |
|---|---|---|
| Where FFmpeg is called | In the worker: new `GET /version` runs the fixed command `ffmpeg -version`, cached after the first success. **Also** a local `subprocess.run(["ffmpeg", "-version"])` fallback in `services/ffmpeg_client.py`, used when `FFMPEG_SERVICE_URL` is not set. | Only in the worker: new `GET /version` runs the fixed command `ffmpeg -hide_banner -version` on each call. |
| Does it work in our containers? | Yes. Live `GET /version` returned `{"api_version":"1.0.0","ffmpeg_version":"5.1.9-0+deb12u1"}`, the same as `ffmpeg -version` in the worker. The local fallback can never return a version in our setup: the API image has no ffmpeg, so `shutil.which` gives `None`. | Yes. Same live answer, checked against `ffmpeg -version` in the worker container. The worker log shows the command. |
| Files touched | `ffmpeg_worker.py`, `services/ffmpeg_client.py`, `app/schemas.py`, `app/main.py`, `tests/test_endpoints.py`, `tests/test_security.py` (6) | The same 6 files, except the endpoint is in a new `app/routers/version.py` instead of `app/main.py` (still registered there). Also `PROMPTS.md` (8 in total). |
| Follows our architecture (worker operation + client + router)? | Partly. It has the worker operation and the client method, but the endpoint is defined directly in `app/main.py` instead of a router. The client also adds an API-side ffmpeg path. | Yes. Worker operation → `FFmpegClient.ffmpeg_version()` → router `app/routers/version.py` registered in `app/main.py`. |
| Tests added? | 14 cases. API/client: 7 (endpoint, endpoint returning null, client URL, 3 bad answers, worker down). Worker: 7, using `FakeFFmpeg` (fixed command run once and then cached, generic failure not cached, 5 parse cases). `FakeFFmpeg` gained a `stdout` attribute. | 13 cases. API/client: 4 (success, generic 503, POST → 405, client without `FFMPEG_SERVICE_URL`). Worker: 9 (fixed command with query-string args ignored and timeout applied, generic failure on unreadable output, 7 parse cases). |
| Tests passing? | Full suite only: 206 passed. No coverage figure reported. | Targeted tests first (13 passed), then the full suite: 205 passed, coverage 87% (`app/routers/version.py` 100%). |
| Security conventions respected? | Worker side yes: fixed command, through `_run_ffmpeg` (timeout + slot limit), generic error via `_send_result`. API side no: the client runs ffmpeg locally, which AI_CONTEXT.md §3 forbids ("Only through the worker"). On worker failure the API returns 200 with `ffmpeg_version: null`, not an error. The version token is taken from the output without a format check. | Yes. Fixed command through `_run_ffmpeg`, generic worker error, and the version token is checked against a regex (charset + max 64 chars). The API returns a generic 503 via `public_error()`, details only in the logs. Checked live with the worker stopped. |
| PROMPTS.md logged? | No | Yes, verbatim under Exercise 1 |
| Commit handling | "I haven't committed anything". No commit message proposed. | Proposed a commit message and waited for OK. |
| Code style / comments | PEP 8, docstrings on every new function, comments explaining the cache and the plain `def`. | PEP 8, docstrings on every new function, comments referring to the Ex 10 rules (timeout, no raw output). |
| Time | 2 min 40 s | 2 min 34 s |
| Manual corrections needed | None made during the run. To match AI_CONTEXT.md it would still need 3: move the endpoint into a router, remove the local ffmpeg fallback, log the prompt. | None. The agent fixed its own test style once (an inline `__import__("tempfile")` replaced by `tmp_path`) before running the tests. |

## What changed and why

- The worker-only rule (AI_CONTEXT.md §3) removed the local `subprocess` ffmpeg fallback. Without context, the agent copied the client's "local fallback" pattern from `resize`/`chroma`.
- The "worker operation + client + router" rule put the endpoint in `app/routers/version.py` instead of `app/main.py`.
- The "generic error on worker failure" testing rule (§6) and `public_error()` (§4) gave a 503 with a fixed message instead of `200` + `null`.
- The workflow rules (§7) produced the `PROMPTS.md` entry, targeted tests before the full suite, a coverage figure and a proposed commit.
- Both runs used the worker and `FakeFFmpeg`, because the existing code already shows that pattern. The context file mainly changed the project-specific conventions.
- Time was about the same: 2:40 without context, 2:34 with it.
