"""FastAPI application for Practice 1: JPEG as a Service.

This module creates the FastAPI app with all endpoints registered.
"""
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app.errors import validation_error_handler
from app.limits import BodySizeLimitMiddleware, MAX_JSON_BODY_BYTES, MAX_REQUEST_BYTES
# Import routers
from app.routers import color, image, jpeg, battle, version, video

# Create the FastAPI application with title "practice1"
app = FastAPI(
    title="practice1",
    description="JPEG as a Service - Video Coding Practice 1",
    version="1.0.0"
)

# 422 answers without echoing the invalid input back (Ex 10, H)
app.add_exception_handler(RequestValidationError, validation_error_handler)

# Refuse request bodies larger than an image upload may be (Ex 10, E), and
# JSON bodies for the pixel conversion larger than 512 KB (Ex 10, F)
app.add_middleware(BodySizeLimitMiddleware, default=MAX_REQUEST_BYTES,
                   limits={"/color/": MAX_JSON_BODY_BYTES})

# Register routers
app.include_router(color.router)
app.include_router(image.router)
app.include_router(jpeg.router)
app.include_router(battle.router)
app.include_router(version.router)
app.include_router(video.router)


@app.get("/health", tags=["health"])
async def health_check() -> dict:
    """Health check endpoint.

    Returns:
        dict: A JSON response with status "ok".
    """
    return {"status": "ok"}


@app.get("/", tags=["root"])
async def root() -> dict:
    """Root endpoint with API information."""
    return {
        "message": "JPEG as a Service - Practice 1",
        "docs": "/docs",
        "health": "/health",
        "version": "/version",
        "endpoints": {
            "color": "/color/rgb-to-yuv",
            "resize": "/image/resize",
            "chroma": "/image/chroma",
            "jpeg_encode": "/jpeg/encode",
            "battle": "/battle",
            "video_list": "/video/list",
            "video_resolution": "/video/resolution"
        }
    }