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

_To be filled in during the lab._

## Exercise status

| Exercise | Topic | Endpoint(s) | Status |
|----------|-------|-------------|--------|
| 1 | AI context file: [AI_CONTEXT.md](AI_CONTEXT.md), [with/without context comparison](docs/ex01_context_comparison.md) | `GET /version` (test task) | ✅ Done |
| 2 | | | ⬜ To do |
| 3 | | | ⬜ To do |
| 4 | | | ⬜ To do |
| 5 | | | ⬜ To do |
| 6 | | | ⬜ To do |
| 7 | | | ⬜ To do |
| 8 | | | ⬜ To do |
| 9 | | | ⬜ To do |
| 10 | | | ⬜ To do |
