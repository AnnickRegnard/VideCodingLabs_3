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

## Exercise 2

**Prompt(s):**

**Agent log:**

**Verification:**

**Manual fixes:**

## Exercise 3

**Prompt(s):**

**Agent log:**

**Verification:**

**Manual fixes:**

## Exercise 4

**Prompt(s):**

**Agent log:**

**Verification:**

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
