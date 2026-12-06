"""Video endpoints (S2 MPEG-4 lab).

GET  /video/list        names of the source videos in /videos
POST /video/resolution  re-encode a segment of a video at another resolution (Ex 2)

Source videos are referenced by plain file name only and resolved inside
/videos (mounted read-only). FFmpeg runs only in the worker.
"""
from enum import Enum
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.errors import public_error
from app.limits import image_job
from app.schemas import VideoListResponse
from services.ffmpeg_client import get_ffmpeg_client, list_videos, resolve_video

router = APIRouter(prefix="/video", tags=["video"])

# Same limits as the worker's /video/resize operation (ffmpeg_worker.py)
WIDTH_MIN, WIDTH_MAX = 64, 3840
HEIGHT_MIN, HEIGHT_MAX = 64, 2160
START_MAX_S = 86_400
DURATION_MAX_S = 30


class ResolutionPreset(str, Enum):
    """Common 16:9 resolutions (854 instead of 853.3 so the width is even)."""
    p360 = "360p"
    p480 = "480p"
    p720 = "720p"
    p1080 = "1080p"


PRESET_SIZES = {
    ResolutionPreset.p360: (640, 360),
    ResolutionPreset.p480: (854, 480),
    ResolutionPreset.p720: (1280, 720),
    ResolutionPreset.p1080: (1920, 1080),
}


def _remove_file(path: Path) -> None:
    """Background task: delete the temporary output once it has been sent."""
    path.unlink(missing_ok=True)


@router.get("/list", response_model=VideoListResponse)
def video_list() -> VideoListResponse:
    """List the source videos that can be passed as `video` to other endpoints."""
    return VideoListResponse(videos=list_videos())


def _target_size(preset: Optional[ResolutionPreset], width: Optional[int],
                 height: Optional[int]) -> tuple:
    """Width and height from either a preset or explicit values (400 otherwise)."""
    if preset is not None:
        if width is not None or height is not None:
            raise HTTPException(400, "Give either preset or width and height, not both")
        return PRESET_SIZES[preset]
    if width is None or height is None:
        raise HTTPException(400, "Give a preset or both width and height")
    if width % 2 or height % 2:
        # H.264 in yuv420p needs even dimensions
        raise HTTPException(400, "width and height must be even numbers")
    return width, height


# Plain `def`: the worker call blocks for seconds, so FastAPI runs it in the
# threadpool; @image_job caps concurrent heavy jobs like the image routes
@router.post(
    "/resolution",
    response_class=FileResponse,
    responses={200: {"content": {"video/mp4": {}},
                     "description": "The re-encoded segment as an MP4 download"}},
)
@image_job
def change_resolution(
    video: str = Query(..., max_length=255,
                       description="Source video file name, see GET /video/list"),
    preset: Optional[ResolutionPreset] = Query(
        None, description="360p, 480p, 720p or 1080p (instead of width/height)"),
    width: Optional[int] = Query(None, ge=WIDTH_MIN, le=WIDTH_MAX,
                                 description="Output width in pixels (even)"),
    height: Optional[int] = Query(None, ge=HEIGHT_MIN, le=HEIGHT_MAX,
                                  description="Output height in pixels (even)"),
    start: int = Query(0, ge=0, le=START_MAX_S, description="Start time in seconds"),
    duration: int = Query(10, ge=1, le=DURATION_MAX_S,
                          description="Segment length in seconds (max 30)"),
):
    """Change the resolution of a segment of a source video.

    The segment [start, start + duration) is scaled to exactly width x height,
    encoded as H.264 (x264 veryfast, CRF 23) + AAC audio and returned as an
    MP4 download. The temporary file is deleted after it has been sent.
    """
    out_width, out_height = _target_size(preset, width, height)

    try:
        source = resolve_video(video)
    except FileNotFoundError:
        raise HTTPException(404, "Video not found")
    if source is None:
        raise HTTPException(400, "Invalid video name")

    try:
        output_path = get_ffmpeg_client().resize_video(
            source.name, out_width, out_height, start, duration)
    except Exception as e:
        raise public_error(502, "Video processing failed", e)

    return FileResponse(
        output_path,
        media_type="video/mp4",
        filename=f"{source.stem}_{out_width}x{out_height}.mp4",
        background=BackgroundTask(_remove_file, output_path),
    )
