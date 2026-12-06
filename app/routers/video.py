"""Video endpoints (S2 MPEG-4 lab).

GET  /video/list        names of the source videos in /videos
POST /video/resolution  re-encode a segment of a video at another resolution (Ex 2)
POST /video/chroma      re-encode a segment with 4:4:4 / 4:2:2 / 4:2:0 chroma (Ex 3)
POST /video/chroma/compare  sizes of the same segment in the three modes (Ex 3)
GET  /video/info        codec, profile/level, bitrate, fps, pix_fmt... via ffprobe (Ex 4)
POST /video/bbb-container  20 s cut + AAC mono / MP3 stereo / AC3 tracks in one MP4 (Ex 5)

Source videos are referenced by plain file name only and resolved inside
/videos (mounted read-only). FFmpeg runs only in the worker.
"""
import json
from enum import Enum
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.errors import public_error
from app.limits import image_job
from app.schemas import (ChromaCompareResponse, ChromaModeResult, VideoInfoResponse,
                         VideoListResponse, VideoTracksResponse, MotionVectorsResponse,
                         YUVHistogramResponse, GOPInfoResponse, GOPCompareParams,
                         GOPCompareResult, GOPCompareResponse, AudioTracksResponse)
from services.ffmpeg_client import get_ffmpeg_client, list_videos, resolve_video
from services.video_info import summarize_probe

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


# ============================================================
# S2 Ex 3: chroma subsampling
# ============================================================

class Subsampling(str, Enum):
    """Chroma subsampling modes (whitelist; the worker maps them to pix_fmts)."""
    s444 = "4:4:4"
    s422 = "4:2:2"
    s420 = "4:2:0"


# Raw (uncompressed, 8-bit) bytes per pixel as halves: Y + Cb + Cr samples.
# 4:4:4 = 1 + 1 + 1 = 3, 4:2:2 = 1 + 0.5 + 0.5 = 2, 4:2:0 = 1 + 0.25 + 0.25 = 1.5
RAW_HALF_BYTES_PER_PIXEL = {Subsampling.s444: 6, Subsampling.s422: 4, Subsampling.s420: 3}

# Encoder settings used by the worker's /video/chroma for every mode
CHROMA_ENCODER = "libx264 preset veryfast, CRF 23, no audio"


def _source_video(video: str) -> Path:
    """Resolve a source video name: 404 if missing, 400 if not a plain video name."""
    try:
        source = resolve_video(video)
    except FileNotFoundError:
        raise HTTPException(404, "Video not found")
    if source is None:
        raise HTTPException(400, "Invalid video name")
    return source


@router.post(
    "/chroma",
    response_class=FileResponse,
    responses={200: {"content": {"video/mp4": {}},
                     "description": "The re-encoded segment as an MP4 download"}},
)
@image_job
def change_chroma(
    video: str = Query(..., max_length=255,
                       description="Source video file name, see GET /video/list"),
    subsampling: Subsampling = Query(..., description="4:4:4, 4:2:2 or 4:2:0"),
    start: int = Query(0, ge=0, le=START_MAX_S, description="Start time in seconds"),
    duration: int = Query(10, ge=1, le=DURATION_MAX_S,
                          description="Segment length in seconds (max 30)"),
):
    """Change the chroma subsampling of a segment of a source video.

    The segment is encoded as H.264 (x264 veryfast, CRF 23, the same for
    every mode) in yuv444p / yuv422p / yuv420p, without audio, and returned
    as an MP4 download. The temporary file is deleted after it has been sent.
    """
    source = _source_video(video)
    try:
        output_path, _ = get_ffmpeg_client().chroma_video(
            source.name, subsampling.value, start, duration)
    except Exception as e:
        raise public_error(502, "Video processing failed", e)

    tag = subsampling.value.replace(":", "")
    return FileResponse(
        output_path,
        media_type="video/mp4",
        filename=f"{source.stem}_{tag}.mp4",
        background=BackgroundTask(_remove_file, output_path),
    )


@router.post("/chroma/compare", response_model=ChromaCompareResponse)
@image_job
def compare_chroma(
    video: str = Query(..., max_length=255,
                       description="Source video file name, see GET /video/list"),
    start: int = Query(0, ge=0, le=START_MAX_S, description="Start time in seconds"),
    duration: int = Query(10, ge=1, le=DURATION_MAX_S,
                          description="Segment length in seconds (max 30)"),
) -> ChromaCompareResponse:
    """Encode the same segment in 4:4:4, 4:2:2 and 4:2:0 and compare the sizes.

    For each mode: the output pix_fmt, encoded size and bitrate, and the
    theoretical raw size (width x height x 3 / 2 / 1.5 bytes x frames), plus
    both sizes as a ratio of the 4:4:4 one. The three encodes run one after
    the other; the temporary files are deleted once measured.
    """
    source = _source_video(video)
    client = get_ffmpeg_client()
    measured = []
    for mode in Subsampling:
        output_path = None
        try:
            output_path, info = client.chroma_video(source.name, mode.value, start, duration)
        except Exception as e:
            raise public_error(502, "Video processing failed", e)
        finally:
            if output_path is not None:
                _remove_file(output_path)
        measured.append((mode, info))

    first = measured[0][1]          # 4:4:4: the reference for the ratios
    width, height, frames = first["width"], first["height"], first["frames"]
    raw_444 = width * height * frames * RAW_HALF_BYTES_PER_PIXEL[Subsampling.s444] // 2
    modes = []
    for mode, info in measured:
        raw = info["width"] * info["height"] * info["frames"] \
            * RAW_HALF_BYTES_PER_PIXEL[mode] // 2
        seconds = info["duration"] or duration
        modes.append(ChromaModeResult(
            subsampling=mode.value,
            pix_fmt=info["pix_fmt"],
            encoded_size_bytes=info["size_bytes"],
            bitrate_kbps=round(info["size_bytes"] * 8 / seconds / 1000, 1),
            raw_size_bytes=raw,
            encoded_ratio_vs_444=round(info["size_bytes"] / first["size_bytes"], 3),
            raw_ratio_vs_444=round(raw / raw_444, 3),
        ))
    return ChromaCompareResponse(
        video=source.name, start=start, duration=duration,
        width=width, height=height, frames=frames,
        encoder=CHROMA_ENCODER, modes=modes,
    )


# ============================================================
# S2 Ex 4: video info (ffprobe)
# ============================================================

# Plain `def` (the worker call blocks); no @image_job: ffprobe only reads
# headers and the worker already caps concurrent ffmpeg/ffprobe processes
@router.get("/info", response_model=VideoInfoResponse)
def video_info(
    video: str = Query(..., max_length=255,
                       description="Source video file name, see GET /video/list"),
) -> VideoInfoResponse:
    """Container and stream information of a source video, read with ffprobe.

    Container: format, duration, size, overall bitrate, number of streams.
    Video (first stream): codec, profile, level, resolution, fps, pix_fmt,
    bitrate, frame count and colour info. Audio (every stream): codec,
    profile, channels, layout, sample rate, bitrate. Values ffprobe does not
    report are null.
    """
    source = _source_video(video)
    try:
        probe = get_ffmpeg_client().probe_video(source.name)
    except Exception as e:
        raise public_error(502, "Video probe failed", e)
    return VideoInfoResponse(file=source.name, **summarize_probe(probe))


# ============================================================
# S2 Ex 6: track counter
# ============================================================

@router.get("/tracks", response_model=VideoTracksResponse)
def video_tracks(
    video: str = Query(..., max_length=255,
                       description="Source video file name, see GET /video/list"),
) -> VideoTracksResponse:
    """Track information of a source video.

    Returns the total number of streams and a list of tracks with their
    index, type (video, audio, subtitle, data, etc.), and codec name.
    """
    source = _source_video(video)
    try:
        tracks_data = get_ffmpeg_client().get_video_tracks(source.name)
    except Exception as e:
        raise public_error(502, "Video tracks failed", e)
    return VideoTracksResponse(filename=source.name, **tracks_data)


# ============================================================
# S2 Ex 7: macroblocks and motion vectors
# ============================================================

# Max duration for motion vectors (keep it fast)
MV_DURATION_MAX_S = 10


@router.post(
    "/motion-vectors",
    response_class=FileResponse,
    responses={200: {"content": {"video/mp4": {}},
                     "description": "MP4 with macroblocks and motion vectors visualization"}},
)
@image_job
def video_motion_vectors(
    video: str = Query(..., max_length=255,
                       description="Source video file name, see GET /video/list"),
    start: int = Query(0, ge=0, le=START_MAX_S, description="Start time in seconds"),
    duration: int = Query(5, ge=1, le=MV_DURATION_MAX_S,
                          description="Segment length in seconds (max 10)"),
) -> FileResponse:
    """Generate a video visualizing macroblocks and motion vectors.

    The segment [start, start + duration) is processed with the codecview filter
    to show macroblock boundaries and motion vectors (forward/backward for P/B frames).
    The output is scaled 2x for better visibility and returned as an MP4 download.
    The temporary file is deleted after it has been sent.
    """
    source = _source_video(video)
    try:
        output_path = get_ffmpeg_client().motion_vectors_video(source.name, start, duration)
    except Exception as e:
        raise public_error(502, "Video motion vectors failed", e)

    return FileResponse(
        output_path,
        media_type="video/mp4",
        filename=f"{source.stem}_mv_{start}s_{duration}s.mp4",
        background=BackgroundTask(_remove_file, output_path),
    )


# ============================================================
# S2 Ex 8: YUV histogram
# ============================================================

# Max duration for YUV histogram (keep it fast)
YUV_HIST_DURATION_MAX_S = 10


@router.post(
    "/yuv-histogram",
    response_class=FileResponse,
    responses={200: {"content": {"video/mp4": {}},
                     "description": "MP4 with YUV histogram visualization (waveform mode, stacked)"}},
)
@image_job
def video_yuv_histogram(
    video: str = Query(..., max_length=255,
                       description="Source video file name, see GET /video/list"),
    start: int = Query(0, ge=0, le=START_MAX_S, description="Start time in seconds"),
    duration: int = Query(5, ge=1, le=YUV_HIST_DURATION_MAX_S,
                          description="Segment length in seconds (max 10)"),
) -> FileResponse:
    """Generate a video visualizing YUV histogram.

    The segment [start, start + duration) is processed with the histogram filter
    in waveform mode with stacked display to show Y, U, and V component waveforms.
    The output is scaled 2x for better visibility and returned as an MP4 download.
    The temporary file is deleted after it has been sent.
    """
    source = _source_video(video)
    try:
        output_path = get_ffmpeg_client().yuv_histogram_video(source.name, start, duration)
    except Exception as e:
        raise public_error(502, "Video YUV histogram failed", e)

    return FileResponse(
        output_path,
        media_type="video/mp4",
        filename=f"{source.stem}_yuv_hist_{start}s_{duration}s.mp4",
        background=BackgroundTask(_remove_file, output_path),
    )


# ============================================================
# S2 Ex 9: GOP explorer
# ============================================================

# Max duration for GOP analysis (keep it fast)
GOP_DURATION_MAX_S = 10


@router.get("/gop", response_model=GOPInfoResponse)
def video_gop(
    video: str = Query(..., max_length=255,
                       description="Source video file name, see GET /video/list"),
    start: int = Query(0, ge=0, le=START_MAX_S, description="Start time in seconds"),
    duration: int = Query(3, ge=1, le=GOP_DURATION_MAX_S,
                          description="Segment length in seconds (max 10)"),
) -> GOPInfoResponse:
    """Inspect GOP structure of a source video using ffprobe.

    Returns frame type breakdown (I/P/B counts), a pattern preview, and
    per-frame details (index, pict_type, size_bytes) for the segment.
    """
    source = _source_video(video)
    try:
        gop_data = get_ffmpeg_client().get_video_gop(source.name, start, duration)
    except Exception as e:
        raise public_error(502, "Video GOP analysis failed", e)
    return GOPInfoResponse(filename=source.name, **gop_data)


@router.post("/gop-compare", response_model=GOPCompareResponse)
@image_job
def video_gop_compare(
    video: str = Query(..., max_length=255,
                       description="Source video file name, see GET /video/list"),
    start: int = Query(0, ge=0, le=START_MAX_S, description="Start time in seconds"),
    duration: int = Query(3, ge=1, le=GOP_DURATION_MAX_S,
                          description="Segment length in seconds (max 10)"),
    combinations: str = Query(..., description="JSON list of [{\"g\": int, \"bf\": int, \"label\": str?}]"),
) -> GOPCompareResponse:
    """Encode the same segment with multiple GOP parameter combinations and compare.

    Input: `combinations` is a JSON array of objects with `g` (GOP size, 1-300),
    `bf` (max B-frames, 0-16), and optional `label`. For each combination,
    the segment is encoded with libx264 using those parameters, then analyzed
    for frame type counts, pattern, average frame sizes, and total size.
    """
    source = _source_video(video)
    try:
        combos = json.loads(combinations)
    except json.JSONDecodeError:
        raise HTTPException(400, "combinations must be valid JSON array")

    if not isinstance(combos, list) or len(combos) == 0:
        raise HTTPException(400, "combinations must be a non-empty array")

    # Validate each combination
    for combo in combos:
        if not isinstance(combo, dict) or "g" not in combo or "bf" not in combo:
            raise HTTPException(400, "each combination must have 'g' and 'bf'")
        g = combo.get("g")
        bf = combo.get("bf")
        if not isinstance(g, int) or not (1 <= g <= 300):
            raise HTTPException(400, "g must be integer 1-300")
        if not isinstance(bf, int) or not (0 <= bf <= 16):
            raise HTTPException(400, "bf must be integer 0-16")

    client = get_ffmpeg_client()
    results = []

    for combo in combos:
        g = combo["g"]
        bf = combo["bf"]
        label = combo.get("label")
        try:
            output_path, gop_result = client.gop_encode_video(source.name, g, bf, start, duration)
        except Exception as e:
            raise public_error(502, f"Video GOP encode failed for g={g}, bf={bf}", e)
        finally:
            # The client returns the path but we don't need to keep the file for comparison
            # It will be cleaned up by the client's _cleanup on error, but on success
            # we should remove it since we only need the analysis data
            if 'output_path' in locals() and output_path.exists():
                try:
                    output_path.unlink()
                except Exception:
                    pass

        result = GOPCompareResult(
            g=g,
            bf=bf,
            label=label,
            total_frames=gop_result["total_frames"],
            counts=gop_result["counts"],
            gop_pattern_sample=gop_result["gop_pattern_sample"],
            avg_size_I=gop_result.get("avg_size_I"),
            avg_size_P=gop_result.get("avg_size_P"),
            avg_size_B=gop_result.get("avg_size_B"),
            total_size_bytes=gop_result["total_size_bytes"],
            encoded_file=f"{source.stem}_gop_g{g}_bf{bf}.mp4",
        )
        results.append(result)

    return GOPCompareResponse(
        filename=source.name,
        start=start,
        duration=duration,
        results=results,
    )


# ============================================================
# S2 Ex 10: audio tracks
# ============================================================

@router.get("/audio-tracks", response_model=AudioTracksResponse)
def video_audio_tracks(
    video: str = Query(..., max_length=255,
                       description="Source video file name, see GET /video/list"),
) -> AudioTracksResponse:
    """Audio track information of a source video.

    Returns the number of audio tracks and a list of audio tracks with their
    index, codec, sample rate, channels, channel layout, and bitrate.
    """
    source = _source_video(video)
    try:
        audio_data = get_ffmpeg_client().get_video_audio_tracks(source.name)
    except Exception as e:
        raise public_error(502, "Video audio tracks failed", e)
    return AudioTracksResponse(filename=source.name, **audio_data)


# ============================================================
# S2 Ex 5: the BBB container (video + 3 audio tracks)
# ============================================================

# Must match BBB_CUT_S in ffmpeg_worker.py
BBB_CUT_S = 20


@router.post(
    "/bbb-container",
    response_class=FileResponse,
    responses={200: {"content": {"video/mp4": {}},
                     "description": "MP4 with 1 video + 3 audio tracks (AAC mono, "
                                    "MP3 stereo 96k, AC3)"}},
)
@image_job
def bbb_container(
    video: str = Query(..., max_length=255,
                       description="Source video file name, see GET /video/list"),
    start: int = Query(0, ge=0, le=START_MAX_S,
                       description="Start of the 20 s cut in seconds "
                                   "(start + 20 must not exceed the video duration)"),
):
    """Cut 20 s of a video and package it with three audio tracks in one MP4.

    The worker (fixed commands, see /video/bbb-container in ffmpeg_worker.py):
    a) cuts [start, start + 20 s) and re-encodes the video with x264 veryfast
    (exact cut, no audio); b) exports the audio of the same 20 s as AAC mono
    96k, MP3 stereo 96k and AC3; c) muxes the video and the three audio files
    into one MP4 with stream copy, a name per audio track and only the first
    audio track as default. Returned as a download; every temporary file is
    deleted.
    """
    source = _source_video(video)
    client = get_ffmpeg_client()

    # Check the range and the audio before the long job (the worker checks
    # both again); the duration comes from the existing probe operation
    try:
        summary = summarize_probe(client.probe_video(source.name))
    except Exception as e:
        raise public_error(502, "Video probe failed", e)
    duration = summary["container"]["duration_s"]
    if duration is None:
        raise public_error(502, "Video probe failed", RuntimeError("no duration"))
    if start + BBB_CUT_S > duration:
        raise HTTPException(400, f"start + {BBB_CUT_S} s must not exceed the video "
                                 f"duration ({duration:.1f} s)")
    if not summary["audio"]:
        raise HTTPException(400, "The video has no audio track")

    try:
        output_path = client.bbb_container(source.name, start)
    except Exception as e:
        raise public_error(502, "Video processing failed", e)

    return FileResponse(
        output_path,
        media_type="video/mp4",
        filename=f"{source.stem}_{start}s_20s_4tracks.mp4",
        background=BackgroundTask(_remove_file, output_path),
    )
