"""Version endpoint: API version and the FFmpeg version of the worker."""
from fastapi import APIRouter, Request

from app.errors import public_error
from app.schemas import VersionResponse
from services.ffmpeg_client import get_ffmpeg_client

router = APIRouter(prefix="/version", tags=["version"])


# Plain `def`: the worker call blocks, so FastAPI runs it in the threadpool
@router.get("", response_model=VersionResponse)
def version(request: Request) -> VersionResponse:
    """Return the API version and the FFmpeg version used by the backend.

    The API image has no ffmpeg binary, so the FFmpeg version is asked from
    the worker (fixed operation GET /version). If the worker cannot answer,
    the client gets a generic 503; details are only logged.
    """
    try:
        ffmpeg_version = get_ffmpeg_client().ffmpeg_version()
    except Exception as e:
        raise public_error(503, "FFmpeg service not available", e)
    # request.app.version is the `version=` given to FastAPI() in app/main.py
    return VersionResponse(api_version=request.app.version,
                           ffmpeg_version=ffmpeg_version)
