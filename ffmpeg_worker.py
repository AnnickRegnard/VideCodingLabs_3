#!/usr/bin/env python3
"""Tiny FFmpeg HTTP worker for docker-compose Exercise 5.

Runs on port 8080 inside the ffmpeg container, executes FFmpeg commands
on files in the shared /data volume.
"""
import functools
import json
import logging
import re
import shlex
import subprocess
import sys
import tempfile
import time
import os
import uuid
import shutil
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import threading

# Shared volume path, read from the environment so the api and ffmpeg
# containers use the same setting (Ex 9, #16). Defaults to /data.
DATA_DIR = os.environ.get("SHARED_DATA_DIR", "/data")

# Request logging to stdout so `docker compose logs ffmpeg` keeps evidence of
# every request and ffmpeg command (Ex 10). /health is logged at DEBUG because
# the API and the healthcheck poll it constantly; set WORKER_LOG_LEVEL=DEBUG
# to see those too.
logging.basicConfig(
    stream=sys.stdout,
    level=os.environ.get("WORKER_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("ffmpeg_worker")

# Options added to every ffmpeg command (Ex 10, A):
# - inputs may only be read through the local "file" protocol (no http://,
#   tcp://, concat: ... so no SSRF and no reading through other protocols)
# - outputs are a single frame and at most 50 MB (no multi-GB video files)
#
# Ex 10, D: decoders also refuse pictures above MAX_INPUT_PIXELS (25 MP, the
# same limit the API uses), so one request cannot make ffmpeg allocate GBs.
MAX_INPUT_PIXELS = 25_000_000
INPUT_OPTS = ["-protocol_whitelist", "file", "-max_pixels", str(MAX_INPUT_PIXELS)]
MAX_OUTPUT_BYTES = 50 * 1024 * 1024
OUTPUT_LIMITS = ["-frames:v", "1", "-fs", str(MAX_OUTPUT_BYTES)]

# Request limits (Ex 10, D)
MAX_BODY_BYTES = 64 * 1024       # requests are small JSON objects
SOCKET_TIMEOUT_S = 10            # slow clients (slowloris) are dropped
FFMPEG_TIMEOUT_S = 30            # a 25 MP JPEG2000 encode takes ~8 s
MAX_CONCURRENT_FFMPEG = 4        # threads may queue, ffmpeg processes may not pile up
QUEUE_WAIT_S = 30                # wait for a free ffmpeg slot, then 503
_ffmpeg_slots = threading.BoundedSemaphore(MAX_CONCURRENT_FFMPEG)

# Allowed numeric ranges for the battle operations
JPEG_Q_MIN, JPEG_Q_MAX = 2, 31            # ffmpeg -q:v range for mjpeg
J2K_LEVEL_MIN, J2K_LEVEL_MAX = 1, 100_000  # libopenjpeg -compression_level

# Resize/chroma parameters (Ex 10, C). 16384 is ffmpeg's maximum picture
# side, so any larger downscale factor could only produce an empty image
# (the API already rejects scales larger than the image).
MAX_SCALE = 16384
PIX_FMT_BY_SUBSAMPLING = {
    "4:4:4": "yuv444p",
    "4:2:2": "yuv422p",
    "4:2:0": "yuv420p",
}

# S2 videos: source files are read from VIDEOS_DIR (./videos mounted
# read-only), outputs are written to DATA_DIR like every other operation.
VIDEOS_DIR = os.environ.get("VIDEOS_DIR", "/videos")
VIDEO_EXTENSIONS = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v")

# POST /video/resize (S2 Ex 2). Video outputs cannot use OUTPUT_LIMITS
# (-frames:v 1 is for images): they are capped by duration and file size
# instead, and ffmpeg gets a longer timeout than the image operations.
VIDEO_WIDTH_MIN, VIDEO_WIDTH_MAX = 64, 3840
VIDEO_HEIGHT_MIN, VIDEO_HEIGHT_MAX = 64, 2160
VIDEO_START_MAX_S = 86_400          # seek at most 24 h into the source
VIDEO_DURATION_MIN_S, VIDEO_DURATION_MAX_S = 1, 30
VIDEO_MAX_OUTPUT_BYTES = 200 * 1024 * 1024
# 30 s of 4K output with x264 veryfast on 2 CPUs stays well below this; the
# API client waits longer than this (VIDEO_HTTP_TIMEOUT_S in the client)
VIDEO_FFMPEG_TIMEOUT_S = 90

# POST /video/motion-vectors (S2 Ex 7): fixed filter graph, see
# _handle_video_motion_vectors. Motion vectors + macroblock grid drawn on the
# original frame, then scaled down only if larger than 1280x720.
MOTION_VECTORS_FILTER = (
    "codecview=mv=pf+bf+bb:block=1,"
    "scale=w='min(iw,1280)':h='min(ih,720)'"
    ":force_original_aspect_ratio=decrease:force_divisible_by=2"
)

# POST /video/chroma (S2 Ex 3): one fixed CRF and preset for every mode, so
# file sizes differ only because of the chroma subsampling. Subsampling names
# map to pix_fmts only through PIX_FMT_BY_SUBSAMPLING (whitelist above).
VIDEO_CHROMA_CRF = 23

# POST /video/probe (S2 Ex 4): ffprobe only reads headers, so it gets a short
# timeout. Its JSON is returned (without the file path) for the API to parse.
VIDEO_PROBE_TIMEOUT_S = 15

# POST /video/bbb-container (S2 Ex 5): a 20 s cut of the source packaged as
# one MP4 with the video + three audio tracks. Each step is a fixed command:
# (a) cut the video (re-encoded for an exact cut, no audio), (b) export the
# audio of the same 20 s three times, (c) mux everything with stream copy.
BBB_CUT_S = 20
# (temp file suffix, encoder options, track title). Source audio of BBB is
# AAC LC 5.1 at ~438 kb/s, so MP3 stereo 96k is a clearly lower bitrate.
# AC3 keeps the source channel layout (5.1 for BBB); 384k is the usual
# DVD bitrate for 5.1 AC3 (192k would be only 32 kb/s per channel).
BBB_AUDIO_TRACKS = (
    (".m4a", ["-c:a", "aac", "-ac", "1", "-b:a", "96k"], "AAC mono"),
    (".mp3", ["-c:a", "libmp3lame", "-ac", "2", "-b:a", "96k"], "MP3 stereo 96k"),
    (".ac3", ["-c:a", "ac3", "-b:a", "384k"], "AC3"),
)
# Audio-only encodes and the stream-copy mux of 20 s take a few seconds;
# the video cut uses VIDEO_FFMPEG_TIMEOUT_S. Worst case for the whole
# operation: 15 + 90 + 3 x 30 + 30 = 225 s (the API client waits longer).
BBB_STEP_TIMEOUT_S = 30

# GET /version: the version token from the first line of `ffmpeg -version`
# ("ffmpeg version 5.1.6-0+deb12u1 Copyright ..."). Only a short token made of
# these characters is ever sent back, never ffmpeg's raw output (Ex 10, H).
FFMPEG_VERSION_RE = re.compile(r"^ffmpeg version ([A-Za-z0-9.+~_:-]{1,64})(?=\s|$)")


def _plain_name_in(base_dir, name):
    """Map a plain file name to a path directly inside base_dir, or None.

    Only plain file names are accepted (Ex 10, B): no absolute paths, no
    directory parts, no '..', and the resolved path (symlinks followed)
    must still be inside base_dir.
    """
    if not isinstance(name, str) or not name or name in (".", ".."):
        return None
    if os.path.isabs(name) or "/" in name or "\\" in name or "\x00" in name:
        return None
    if name != os.path.basename(name):
        return None
    base = os.path.realpath(base_dir)
    path = os.path.realpath(os.path.join(base, name))
    if os.path.dirname(path) != base:
        return None
    return path


def safe_path(name):
    """Map a client-supplied file name to a path inside DATA_DIR, or None."""
    return _plain_name_in(DATA_DIR, name)


def safe_video_path(name):
    """Map a source video name to a path inside VIDEOS_DIR, or None (S2).

    Same rules as safe_path, plus the name must have a video extension.
    """
    if not isinstance(name, str) or not name.lower().endswith(VIDEO_EXTENSIONS):
        return None
    return _plain_name_in(VIDEOS_DIR, name)


def parse_metric(metric, stderr):
    """Average PSNR ("average:") or SSIM ("All:") from ffmpeg stderr; 0.0 if missing."""
    key = "average:" if metric == "psnr" else "All:"
    for line in stderr.splitlines():
        if f"Parsed_{metric}" in line and key in line:
            try:
                return float(line.split(key)[1].split()[0])
            except (IndexError, ValueError):
                pass
    return 0.0


def parse_ffmpeg_version(stdout):
    """Version token from `ffmpeg -version` output, or None if not recognised."""
    match = FFMPEG_VERSION_RE.match(stdout or "")
    return match.group(1) if match else None


def _logged(handler_method):
    """Log client IP, method, path, HTTP status and duration of a request.

    Wraps do_GET/do_POST without changing what they do: exceptions are
    logged and then re-raised, so error behaviour stays exactly the same.
    """
    @functools.wraps(handler_method)
    def wrapper(self):
        start = time.monotonic()
        self._status = None
        error = None
        try:
            return handler_method(self)
        except Exception as exc:
            error = exc
            raise
        finally:
            duration_ms = (time.monotonic() - start) * 1000
            path_only = urlparse(self.path).path
            level = logging.DEBUG if path_only == "/health" else logging.INFO
            logger.log(
                level,
                "request client=%s method=%s path=%r status=%s duration_ms=%.1f%s",
                self.client_address[0],
                self.command,
                self.path,
                self._status if self._status is not None else "-",
                duration_ms,
                f" exception={type(error).__name__}: {error}" if error else "",
            )
    return wrapper


class FFmpegHandler(BaseHTTPRequestHandler):
    """HTTP request handler for FFmpeg operations."""

    # socket timeout for every read/write on the connection (Ex 10, D):
    # a client that sends headers or body too slowly is disconnected
    timeout = SOCKET_TIMEOUT_S

    @_logged
    def do_GET(self):
        """Handle GET requests (health check, ffmpeg version)."""
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/health":
            self._send_json({"status": "ok"})
        elif path == "/version":
            self._handle_version()
        else:
            self._send_error(404, f"Unknown endpoint: {path}")

    @_logged
    def do_POST(self):
        """Handle POST requests for FFmpeg operations."""
        parsed = urlparse(self.path)
        path = parsed.path

        data = self._read_json_body()
        if data is None:
            return

        # Route to appropriate handler. Only fixed operations exist: the
        # generic /run endpoint (arbitrary ffmpeg arguments) was removed (Ex 10, A).
        if path == "/health":
            self._send_json({"status": "ok"})
        elif path == "/resize":
            self._handle_resize(data)
        elif path == "/chroma":
            self._handle_chroma(data)
        elif path == "/encode/jpeg":
            self._handle_encode_jpeg(data)
        elif path == "/encode/jpeg2000":
            self._handle_encode_jpeg2000(data)
        elif path == "/metrics":
            self._handle_metrics(data)
        elif path == "/video/resize":
            self._handle_video_resize(data)
        elif path == "/video/chroma":
            self._handle_video_chroma(data)
        elif path == "/video/probe":
            self._handle_video_probe(data)
        elif path == "/video/tracks":
            self._handle_video_tracks(data)
        elif path == "/video/motion-vectors":
            self._handle_video_motion_vectors(data)
        elif path == "/video/yuv-histogram":
            self._handle_video_yuv_histogram(data)
        elif path == "/video/gop":
            self._handle_video_gop(data)
        elif path == "/video/gop-encode":
            self._handle_video_gop_encode(data)
        elif path == "/video/audio-tracks":
            self._handle_video_audio_tracks(data)
        elif path == "/video/bbb-container":
            self._handle_video_bbb_container(data)
        else:
            self._send_error(404, f"Unknown endpoint: {path}")

    def _read_json_body(self):
        """Read and parse the JSON body; send 4xx and return None if invalid.

        Ex 10, D: Content-Length must be a number <= MAX_BODY_BYTES, the body
        must be UTF-8 JSON and its top level must be an object. Before, a
        missing/huge/negative length, bad UTF-8 or a JSON list crashed the
        handler and the connection was dropped without a response.
        """
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            self._send_error(411, "Content-Length required")
            return None
        try:
            length = int(raw_length)
        except ValueError:
            self._send_error(400, "Invalid Content-Length")
            return None
        if length < 0:
            self._send_error(400, "Invalid Content-Length")
            return None
        if length > MAX_BODY_BYTES:
            self.close_connection = True   # do not read the oversized body
            self._send_error(413, f"Body larger than {MAX_BODY_BYTES} bytes")
            return None
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_error(400, "Body must be UTF-8 JSON")
            return None
        if not isinstance(data, dict):
            self._send_error(400, "Body must be a JSON object")
            return None
        return data

    def _handle_resize(self, data):
        """Handle image resize request."""
        # scale must be a real int in a sane range (Ex 10, C): it is put into
        # the -vf filter string, so a raw string would allow filter injection
        scale = self._int_param({"scale": data.get("scale", 2)}, "scale", 1, MAX_SCALE)
        if scale is None:
            return

        paths = self._io_paths(data, "input_file", "output_file", (".png",))
        if paths is None:
            return
        input_path, output_path = paths

        # Run ffmpeg resize (scale is a validated int here)
        cmd = [
            "ffmpeg", "-y", *INPUT_OPTS, "-i", input_path,
            "-vf", f"scale=iw/{scale:d}:ih/{scale:d}",
            *OUTPUT_LIMITS, output_path
        ]

        result = self._run_ffmpeg(cmd)
        self._send_result(result)

    def _handle_chroma(self, data):
        """Handle chroma subsampling request."""
        subsampling = data.get("subsampling", "4:2:0")
        # Whitelist only (Ex 10, C): an unknown mode is a 400, not a silent
        # fallback to 4:2:0
        if not isinstance(subsampling, str) or subsampling not in PIX_FMT_BY_SUBSAMPLING:
            self._send_error(400, "subsampling must be one of "
                             + ", ".join(PIX_FMT_BY_SUBSAMPLING))
            return
        pix_fmt = PIX_FMT_BY_SUBSAMPLING[subsampling]

        paths = self._io_paths(data, "input_file", "output_file", (".png",))
        if paths is None:
            return
        input_path, output_path = paths

        # Run ffmpeg chroma subsampling
        cmd = [
            "ffmpeg", "-y", *INPUT_OPTS, "-i", input_path,
            "-pix_fmt", pix_fmt,
            *OUTPUT_LIMITS, output_path
        ]

        result = self._run_ffmpeg(cmd)
        self._send_result(result)

    # ------------------------------------------------------------
    # Fixed operations used by /battle (Ex 10, A). Each one accepts only
    # file names and validated numbers; the command is built here.
    # ------------------------------------------------------------

    def _int_param(self, data, name, low, high):
        """Return data[name] as an int in [low, high], or send 400 and return None."""
        value = data.get(name)
        # bool is a subclass of int in Python, so reject it explicitly
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            self._send_error(400, f"{name} must be an integer between {low} and {high}")
            return None
        return value

    def _io_paths(self, data, in_key, out_key, out_suffixes):
        """Resolve input/output paths; send 400/404 and return None on error."""
        input_file = data.get(in_key)
        output_file = data.get(out_key)
        if not isinstance(input_file, str) or not isinstance(output_file, str) \
                or not input_file or not output_file:
            self._send_error(400, f"Missing {in_key} or {out_key}")
            return None
        # The output format is fixed by the operation, never by the caller
        if not output_file.lower().endswith(out_suffixes):
            self._send_error(400, f"{out_key} must end with {' or '.join(out_suffixes)}")
            return None
        input_path = safe_path(input_file)
        output_path = safe_path(output_file)
        if input_path is None or output_path is None:
            self._send_error(400, "File names must be plain names inside the shared directory")
            return None
        if not os.path.isfile(input_path):
            self._send_error(404, f"Input file not found: {input_file}")
            return None
        return input_path, output_path

    def _handle_encode_jpeg(self, data):
        """Encode one image as JPEG with -q:v q (2 = best ... 31 = worst)."""
        q = self._int_param(data, "q", JPEG_Q_MIN, JPEG_Q_MAX)
        if q is None:
            return
        paths = self._io_paths(data, "input_file", "output_file", (".jpg", ".jpeg"))
        if paths is None:
            return
        input_path, output_path = paths
        cmd = ["ffmpeg", "-y", "-loglevel", "error", *INPUT_OPTS, "-i", input_path,
               "-q:v", str(q), "-update", "1", *OUTPUT_LIMITS, output_path]
        self._send_result(self._run_ffmpeg(cmd))

    def _handle_encode_jpeg2000(self, data):
        """Encode one image as JPEG2000 (libopenjpeg) at a compression level."""
        level = self._int_param(data, "compression_level", J2K_LEVEL_MIN, J2K_LEVEL_MAX)
        if level is None:
            return
        paths = self._io_paths(data, "input_file", "output_file", (".jp2",))
        if paths is None:
            return
        input_path, output_path = paths
        cmd = ["ffmpeg", "-y", "-loglevel", "error", *INPUT_OPTS, "-i", input_path,
               "-c:v", "libopenjpeg", "-compression_level", str(level),
               "-update", "1", *OUTPUT_LIMITS, output_path]
        self._send_result(self._run_ffmpeg(cmd))

    def _handle_metrics(self, data):
        """PSNR and SSIM of distorted_file against reference_file.

        Same filters and parsing as services/dwt.py / exercise9.py, but run
        and parsed here so the caller never supplies ffmpeg arguments.
        """
        values = {}
        for key in ("reference_file", "distorted_file"):
            name = data.get(key)
            if not isinstance(name, str) or not name:
                self._send_error(400, f"Missing {key}")
                return
            values[key] = safe_path(name)
            if values[key] is None:
                self._send_error(400, "File names must be plain names inside the shared directory")
                return
            if not os.path.isfile(values[key]):
                self._send_error(404, f"Input file not found: {name}")
                return
        metrics = {}
        for metric in ("psnr", "ssim"):
            cmd = ["ffmpeg", *INPUT_OPTS, "-i", values["distorted_file"],
                   *INPUT_OPTS, "-i", values["reference_file"],
                   "-lavfi", metric, "-f", "null", "-"]
            result = self._run_ffmpeg(cmd)
            if not result.get("success"):
                self._send_result(result)
                return
            metrics[metric] = parse_metric(metric, result.get("stderr", ""))
        self._send_json({"success": True, **metrics})

    def _handle_video_resize(self, data):
        """Change the resolution of a segment of a source video (S2 Ex 2).

        Input: a video name in VIDEOS_DIR; output: an .mp4 name in DATA_DIR.
        Only validated ints reach the command: width/height (even, so
        yuv420p H.264 can encode them), start and duration in seconds.
        """
        width = self._int_param(data, "width", VIDEO_WIDTH_MIN, VIDEO_WIDTH_MAX)
        if width is None:
            return
        height = self._int_param(data, "height", VIDEO_HEIGHT_MIN, VIDEO_HEIGHT_MAX)
        if height is None:
            return
        if width % 2 or height % 2:
            self._send_error(400, "width and height must be even")
            return
        start = self._int_param({"start": data.get("start", 0)}, "start",
                                0, VIDEO_START_MAX_S)
        if start is None:
            return
        duration = self._int_param({"duration": data.get("duration", 10)}, "duration",
                                   VIDEO_DURATION_MIN_S, VIDEO_DURATION_MAX_S)
        if duration is None:
            return

        input_name = data.get("input_video")
        output_name = data.get("output_file")
        if not isinstance(output_name, str) or not output_name.lower().endswith(".mp4"):
            self._send_error(400, "output_file must end with .mp4")
            return
        input_path = safe_video_path(input_name)
        output_path = safe_path(output_name)
        if input_path is None or output_path is None:
            self._send_error(400, "File names must be plain names inside the video/shared directory")
            return
        if not os.path.isfile(input_path):
            self._send_error(404, "Input video not found")
            return

        # -ss/-t before -i: fast input seeking, only the segment is decoded.
        # Only the first video and (if any) first audio stream are kept.
        # setsar=1: the output has exactly the requested pixel size and
        # square pixels (no stretching hidden in the sample aspect ratio).
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error", *INPUT_OPTS,
            "-ss", str(start), "-t", str(duration), "-i", input_path,
            "-map", "0:v:0", "-map", "0:a:0?",
            "-vf", f"scale={width:d}:{height:d},setsar=1",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            # no timecode (tmcd) data track copied over from .mov sources
            "-movflags", "+faststart", "-write_tmcd", "0",
            "-fs", str(VIDEO_MAX_OUTPUT_BYTES), output_path,
        ]
        self._send_result(self._run_ffmpeg(cmd, timeout=VIDEO_FFMPEG_TIMEOUT_S))

    def _handle_video_chroma(self, data):
        """Re-encode a segment of a source video with another chroma subsampling (S2 Ex 3).

        subsampling must be a key of PIX_FMT_BY_SUBSAMPLING (4:4:4, 4:2:2,
        4:2:0); start/duration/file names follow the /video/resize rules.
        Video only (-an), so the output size reflects the video stream alone.
        On success the output is probed and its pix_fmt, size, frame count
        and duration are returned (parsed values, never ffprobe's raw output).
        """
        subsampling = data.get("subsampling")
        # isinstance first: an unhashable JSON value (list, dict) cannot be a dict key
        pix_fmt = PIX_FMT_BY_SUBSAMPLING.get(subsampling) if isinstance(subsampling, str) else None
        if pix_fmt is None:
            self._send_error(400, "subsampling must be 4:4:4, 4:2:2 or 4:2:0")
            return
        start = self._int_param({"start": data.get("start", 0)}, "start",
                                0, VIDEO_START_MAX_S)
        if start is None:
            return
        duration = self._int_param({"duration": data.get("duration", 10)}, "duration",
                                   VIDEO_DURATION_MIN_S, VIDEO_DURATION_MAX_S)
        if duration is None:
            return
        output_name = data.get("output_file")
        if not isinstance(output_name, str) or not output_name.lower().endswith(".mp4"):
            self._send_error(400, "output_file must end with .mp4")
            return
        input_path = safe_video_path(data.get("input_video"))
        output_path = safe_path(output_name)
        if input_path is None or output_path is None:
            self._send_error(400, "File names must be plain names inside the video/shared directory")
            return
        if not os.path.isfile(input_path):
            self._send_error(404, "Input video not found")
            return

        # Same x264 settings for every mode (fixed CRF + veryfast). 4:4:4 and
        # 4:2:2 need the High 4:4:4 Predictive / High 4:2:2 profiles; x264
        # picks the profile from the pix_fmt automatically (yuv420p -> High),
        # so no -profile:v is passed.
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error", *INPUT_OPTS,
            "-ss", str(start), "-t", str(duration), "-i", input_path,
            "-map", "0:v:0", "-an",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(VIDEO_CHROMA_CRF),
            "-pix_fmt", pix_fmt,
            # no timecode (tmcd) data track copied over from .mov sources
            "-movflags", "+faststart", "-write_tmcd", "0",
            "-fs", str(VIDEO_MAX_OUTPUT_BYTES), output_path,
        ]
        result = self._run_ffmpeg(cmd, timeout=VIDEO_FFMPEG_TIMEOUT_S)
        if not result.get("success"):
            self._send_result(result)
            return
        info = self._probe_video(output_path)
        if info is None:
            self._send_result({"success": False, "error": "ffprobe of the output failed"})
            return
        self._send_json({"success": True, **info})

    def _handle_video_probe(self, data):
        """ffprobe a source video and return its format and streams (S2 Ex 4).

        Input: {"input_video": name} (a plain name in VIDEOS_DIR, same rules
        as /video/resize). Fixed command: ffprobe -show_format -show_streams
        as JSON, short timeout. The answer is {"success": true, "probe":
        {"format": {...}, "streams": [...]}}; format.filename (the path inside
        the container) is removed. Generic on purpose: the API picks what it
        needs (services/video_info.py), so later exercises (e.g. counting
        tracks) can reuse this operation.
        """
        input_path = safe_video_path(data.get("input_video"))
        if input_path is None:
            self._send_error(400, "input_video must be a plain video file name")
            return
        if not os.path.isfile(input_path):
            self._send_error(404, "Input video not found")
            return
        cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file",
               "-print_format", "json", "-show_format", "-show_streams", input_path]
        result = self._run_ffmpeg(cmd, timeout=VIDEO_PROBE_TIMEOUT_S)
        if not result.get("success"):
            self._send_result(result)
            return
        try:
            probe = json.loads(result.get("stdout") or "")
            fmt = probe.get("format", {})
            streams = probe.get("streams", [])
            if not isinstance(fmt, dict) or not isinstance(streams, list):
                raise ValueError("unexpected ffprobe JSON layout")
        except (ValueError, AttributeError):
            logger.warning("ffprobe output not recognised: %r",
                           (result.get("stdout") or "")[:200])
            self._send_result({"success": False, "error": "ffprobe output not recognised"})
            return
        fmt.pop("filename", None)   # never send container paths back (Ex 10, H)
        self._send_json({"success": True, "probe": {"format": fmt, "streams": streams}})

    def _handle_video_tracks(self, data):
        """Return track information for a source video (S2 Ex 6).

        Input: {"input_video": name} (a plain name in VIDEOS_DIR, same rules
        as /video/probe). Runs ffprobe -show_streams and returns a clean
        JSON with track_count and a list of tracks with index, type, codec.
        """
        input_path = safe_video_path(data.get("input_video"))
        if input_path is None:
            self._send_error(400, "input_video must be a plain video file name")
            return
        if not os.path.isfile(input_path):
            self._send_error(404, "Input video not found")
            return
        cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file",
               "-print_format", "json", "-show_streams", input_path]
        result = self._run_ffmpeg(cmd, timeout=VIDEO_PROBE_TIMEOUT_S)
        if not result.get("success"):
            self._send_result(result)
            return
        try:
            probe = json.loads(result.get("stdout") or "")
            streams = probe.get("streams", [])
            if not isinstance(streams, list):
                raise ValueError("unexpected ffprobe JSON layout")
        except (ValueError, AttributeError):
            logger.warning("ffprobe output not recognised: %r",
                           (result.get("stdout") or "")[:200])
            self._send_result({"success": False, "error": "ffprobe output not recognised"})
            return
        tracks = []
        for s in streams:
            if not isinstance(s, dict):
                continue
            index = s.get("index")
            codec_type = s.get("codec_type")
            codec_name = s.get("codec_name")
            if isinstance(index, int) and isinstance(codec_type, str) and isinstance(codec_name, str):
                tracks.append({"index": index, "type": codec_type, "codec": codec_name})
        self._send_json({"success": True, "track_count": len(tracks), "tracks": tracks})

    def _handle_video_motion_vectors(self, data):
        """Generate a video visualizing macroblocks and motion vectors (S2 Ex 7).

        Input: {"input_video": name in VIDEOS_DIR, "output_file": .mp4 name
        in DATA_DIR, "start": int seconds (default 0), "duration": int seconds (default 5, max 10)}.
        Uses the codecview filter to show macroblocks and motion vectors.
        """
        start = self._int_param({"start": data.get("start", 0)}, "start",
                                0, VIDEO_START_MAX_S)
        if start is None:
            return
        duration = self._int_param({"duration": data.get("duration", 5)}, "duration",
                                   1, 10)  # max 10 seconds for fast processing
        if duration is None:
            return
        output_name = data.get("output_file")
        if not isinstance(output_name, str) or not output_name.lower().endswith(".mp4"):
            self._send_error(400, "output_file must end with .mp4")
            return
        input_path = safe_video_path(data.get("input_video"))
        output_path = safe_path(output_name)
        if input_path is None or output_path is None:
            self._send_error(400, "File names must be plain names inside the video/shared directory")
            return
        if not os.path.isfile(input_path):
            self._send_error(404, "Input video not found")
            return

        # codecview only draws what the decoder exports, so two input options
        # are needed (without them the filter silently draws nothing):
        # - "-flags2 +export_mvs": export the motion vectors; mv=pf+bf+bb then
        #   draws those of P-frames (pf) and the forward (bf) / backward (bb)
        #   ones of B-frames.
        # - "-export_side_data venc_params": export the per-block coding
        #   parameters; block=1 then draws the block boundaries. ffmpeg 5.1's
        #   H.264 decoder exports one 16x16 block per macroblock, so this is
        #   the stream's macroblock grid, not the sub-partitions (16x8, 8x8...).
        # ("qp=1" is not used: in ffmpeg 5.1 it draws nothing, and with
        # venc_params it fails with "Function not implemented".)
        # codecview runs first, on the original frame, so the vectors and
        # blocks line up with it; then the frame is only scaled DOWN to fit
        # 1280x720 (never up), keeping the aspect ratio and even sizes.
        # Options: https://ffmpeg.org/ffmpeg-filters.html#codecview
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error", *INPUT_OPTS,
            "-export_side_data", "venc_params", "-flags2", "+export_mvs",
            "-ss", str(start), "-t", str(duration), "-i", input_path,
            "-vf", MOTION_VECTORS_FILTER,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", "-write_tmcd", "0",
            "-fs", str(VIDEO_MAX_OUTPUT_BYTES), output_path,
        ]
        self._send_result(self._run_ffmpeg(cmd, timeout=VIDEO_FFMPEG_TIMEOUT_S))

    def _handle_video_yuv_histogram(self, data):
        """Generate a video visualizing YUV histogram (S2 Ex 8).

        Input: {"input_video": name in VIDEOS_DIR, "output_file": .mp4 name
        in DATA_DIR, "start": int seconds (default 0), "duration": int seconds (default 5, max 10)}.
        Uses the histogram filter to display Y, U, V component histograms.
        """
        start = self._int_param({"start": data.get("start", 0)}, "start",
                                0, VIDEO_START_MAX_S)
        if start is None:
            return
        duration = self._int_param({"duration": data.get("duration", 5)}, "duration",
                                   1, 10)  # max 10 seconds for fast processing
        if duration is None:
            return
        output_name = data.get("output_file")
        if not isinstance(output_name, str) or not output_name.lower().endswith(".mp4"):
            self._send_error(400, "output_file must end with .mp4")
            return
        input_path = safe_video_path(data.get("input_video"))
        output_path = safe_path(output_name)
        if input_path is None or output_path is None:
            self._send_error(400, "File names must be plain names inside the video/shared directory")
            return
        if not os.path.isfile(input_path):
            self._send_error(404, "Input video not found")
            return

        # Use histogram filter to visualize YUV components
        # display_mode=2 (stack), levels_mode=0 (linear), components=7 (Y+U+V)
        # Need format filter before histogram to ensure compatible pixel format
        # The filter graph: scale for visibility, format, then histogram
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error", *INPUT_OPTS,
            "-ss", str(start), "-t", str(duration), "-i", input_path,
            "-vf", "scale=iw*2:ih*2,format=yuv420p,histogram=display_mode=2:levels_mode=0:components=7",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", "-write_tmcd", "0",
            "-fs", str(VIDEO_MAX_OUTPUT_BYTES), output_path,
        ]
        self._send_result(self._run_ffmpeg(cmd, timeout=VIDEO_FFMPEG_TIMEOUT_S))

    def _handle_video_gop(self, data):
        """Inspect GOP structure of a source video using ffprobe (S2 Ex 9).

        Input: {"input_video": name in VIDEOS_DIR, "start": int seconds (default 0),
        "duration": int seconds (default 3, max 10)}.
        Runs ffprobe -show_frames on the video segment and returns frame types,
        counts, and pattern.
        """
        start = self._int_param({"start": data.get("start", 0)}, "start",
                                0, VIDEO_START_MAX_S)
        if start is None:
            return
        duration = self._int_param({"duration": data.get("duration", 3)}, "duration",
                                   1, 10)  # max 10 seconds for fast processing
        if duration is None:
            return
        input_path = safe_video_path(data.get("input_video"))
        if input_path is None:
            self._send_error(400, "input_video must be a plain video file name")
            return
        if not os.path.isfile(input_path):
            self._send_error(404, "Input video not found")
            return

        # ffprobe with -show_frames to get pict_type and pkt_size for each frame
        cmd = [
            "ffprobe", "-v", "error", "-protocol_whitelist", "file",
            "-select_streams", "v:0",
            "-show_entries", "frame=pict_type,pkt_size",
            "-of", "json",
            "-read_intervals", f"{start}%+{duration}",
            input_path
        ]
        result = self._run_ffmpeg(cmd, timeout=VIDEO_PROBE_TIMEOUT_S)
        if not result.get("success"):
            self._send_result(result)
            return
        try:
            probe = json.loads(result.get("stdout") or "")
            frames = probe.get("frames", [])
            if not isinstance(frames, list):
                raise ValueError("unexpected ffprobe JSON layout")
        except (ValueError, AttributeError):
            logger.warning("ffprobe output not recognised: %r",
                           (result.get("stdout") or "")[:200])
            self._send_result({"success": False, "error": "ffprobe output not recognised"})
            return

        frame_infos = []
        counts = {"I": 0, "P": 0, "B": 0}
        pattern_chars = []
        for i, f in enumerate(frames):
            if not isinstance(f, dict):
                continue
            pict_type = f.get("pict_type")
            pkt_size = f.get("pkt_size")
            if pict_type not in ("I", "P", "B"):
                continue
            size = int(pkt_size) if isinstance(pkt_size, (int, str)) and str(pkt_size).isdigit() else 0
            frame_infos.append({"index": i, "pict_type": pict_type, "size_bytes": size})
            counts[pict_type] = counts.get(pict_type, 0) + 1
            pattern_chars.append(pict_type)

        gop_pattern = "".join(pattern_chars[:100])  # first 100 chars
        self._send_json({
            "success": True,
            "total_frames": len(frame_infos),
            "counts": counts,
            "gop_pattern_sample": gop_pattern,
            "frames": frame_infos
        })

    def _handle_video_gop_encode(self, data):
        """Encode a video segment with specific GOP parameters (S2 Ex 9).

        Input: {"input_video": name in VIDEOS_DIR, "output_file": .mp4 name
        in DATA_DIR, "start": int seconds (default 0), "duration": int seconds (default 3, max 10),
        "g": int (GOP size, 1-300), "bf": int (max B-frames, 0-16)}.
        Runs ffmpeg with libx264 using specified -g and -bf, then probes the result
        with ffprobe to return frame type analysis.
        """
        start = self._int_param({"start": data.get("start", 0)}, "start",
                                0, VIDEO_START_MAX_S)
        if start is None:
            return
        duration = self._int_param({"duration": data.get("duration", 3)}, "duration",
                                   1, 10)  # max 10 seconds for fast processing
        if duration is None:
            return
        g = self._int_param(data, "g", 1, 300)
        if g is None:
            return
        bf = self._int_param(data, "bf", 0, 16)
        if bf is None:
            return
        output_name = data.get("output_file")
        if not isinstance(output_name, str) or not output_name.lower().endswith(".mp4"):
            self._send_error(400, "output_file must end with .mp4")
            return
        input_path = safe_video_path(data.get("input_video"))
        output_path = safe_path(output_name)
        if input_path is None or output_path is None:
            self._send_error(400, "File names must be plain names inside the video/shared directory")
            return
        if not os.path.isfile(input_path):
            self._send_error(404, "Input video not found")
            return

        # Encode with specified GOP parameters
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error", *INPUT_OPTS,
            "-ss", str(start), "-t", str(duration), "-i", input_path,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-g", str(g), "-bf", str(bf),
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", "-write_tmcd", "0",
            "-fs", str(VIDEO_MAX_OUTPUT_BYTES), output_path,
        ]
        result = self._run_ffmpeg(cmd, timeout=VIDEO_FFMPEG_TIMEOUT_S)
        if not result.get("success"):
            self._send_result(result)
            return

        # Probe the encoded output to analyze GOP structure
        probe_cmd = [
            "ffprobe", "-v", "error", "-protocol_whitelist", "file",
            "-select_streams", "v:0",
            "-show_entries", "frame=pict_type,pkt_size",
            "-of", "json",
            output_path
        ]
        probe_result = self._run_ffmpeg(probe_cmd, timeout=VIDEO_PROBE_TIMEOUT_S)
        if not probe_result.get("success"):
            self._send_result(probe_result)
            return
        try:
            probe = json.loads(probe_result.get("stdout") or "")
            frames = probe.get("frames", [])
            if not isinstance(frames, list):
                raise ValueError("unexpected ffprobe JSON layout")
        except (ValueError, AttributeError):
            logger.warning("ffprobe output not recognised: %r",
                           (probe_result.get("stdout") or "")[:200])
            self._send_result({"success": False, "error": "ffprobe output not recognised"})
            return

        frame_infos = []
        counts = {"I": 0, "P": 0, "B": 0}
        sizes = {"I": [], "P": [], "B": []}
        pattern_chars = []
        for i, f in enumerate(frames):
            if not isinstance(f, dict):
                continue
            pict_type = f.get("pict_type")
            pkt_size = f.get("pkt_size")
            if pict_type not in ("I", "P", "B"):
                continue
            size = int(pkt_size) if isinstance(pkt_size, (int, str)) and str(pkt_size).isdigit() else 0
            frame_infos.append({"index": i, "pict_type": pict_type, "size_bytes": size})
            counts[pict_type] = counts.get(pict_type, 0) + 1
            sizes[pict_type].append(size)
            pattern_chars.append(pict_type)

        avg_sizes = {}
        for t in ("I", "P", "B"):
            if sizes[t]:
                avg_sizes[t] = sum(sizes[t]) / len(sizes[t])
            else:
                avg_sizes[t] = None

        gop_pattern = "".join(pattern_chars[:100])
        output_size = os.path.getsize(output_path) if os.path.isfile(output_path) else 0

        self._send_json({
            "success": True,
            "total_frames": len(frame_infos),
            "counts": counts,
            "gop_pattern_sample": gop_pattern,
            "avg_size_I": avg_sizes["I"],
            "avg_size_P": avg_sizes["P"],
            "avg_size_B": avg_sizes["B"],
            "total_size_bytes": output_size,
            "frames": frame_infos
        })

    def _handle_video_audio_tracks(self, data):
        """Return audio track information for a source video (S2 Ex 10).

        Input: {"input_video": name in VIDEOS_DIR}. Runs ffprobe -show_streams
        filtered to audio streams and returns a clean JSON with audio_track_count
        and list of audio tracks with index, codec, sample_rate, channels, layout, bitrate.
        """
        input_path = safe_video_path(data.get("input_video"))
        if input_path is None:
            self._send_error(400, "input_video must be a plain video file name")
            return
        if not os.path.isfile(input_path):
            self._send_error(404, "Input video not found")
            return

        # ffprobe with -select_streams a to get only audio streams
        cmd = [
            "ffprobe", "-v", "error", "-protocol_whitelist", "file",
            "-select_streams", "a",
            "-show_entries", "stream=index,codec_name,sample_rate,channels,channel_layout,bit_rate",
            "-of", "json",
            input_path
        ]
        result = self._run_ffmpeg(cmd, timeout=VIDEO_PROBE_TIMEOUT_S)
        if not result.get("success"):
            self._send_result(result)
            return
        try:
            probe = json.loads(result.get("stdout") or "")
            streams = probe.get("streams", [])
            if not isinstance(streams, list):
                raise ValueError("unexpected ffprobe JSON layout")
        except (ValueError, AttributeError):
            logger.warning("ffprobe output not recognised: %r",
                           (result.get("stdout") or "")[:200])
            self._send_result({"success": False, "error": "ffprobe output not recognised"})
            return

        audio_tracks = []
        for s in streams:
            if not isinstance(s, dict):
                continue
            index = s.get("index")
            codec_name = s.get("codec_name")
            sample_rate = s.get("sample_rate")
            channels = s.get("channels")
            channel_layout = s.get("channel_layout")
            bit_rate = s.get("bit_rate")
            if isinstance(index, int) and isinstance(codec_name, str):
                audio_tracks.append({
                    "index": index,
                    "codec": codec_name,
                    "sample_rate_hz": int(sample_rate) if isinstance(sample_rate, (int, str)) and str(sample_rate).isdigit() else None,
                    "channels": int(channels) if isinstance(channels, (int, str)) and str(channels).isdigit() else None,
                    "channel_layout": channel_layout if isinstance(channel_layout, str) else None,
                    "bit_rate_kbps": round(int(bit_rate) / 1000, 1) if isinstance(bit_rate, (int, str)) and str(bit_rate).isdigit() else None,
                })

        self._send_json({
            "success": True,
            "audio_track_count": len(audio_tracks),
            "audio_tracks": audio_tracks
        })

    def _handle_video_bbb_container(self, data):
        """Cut 20 s of a source video and package video + 3 audio tracks (S2 Ex 5).

        Input: {"input_video": name in VIDEOS_DIR, "output_file": .mp4 name
        in DATA_DIR, "start": int seconds (default 0)}. The source must have
        an audio stream and start + BBB_CUT_S must not exceed its duration
        (both read with a fixed ffprobe). Steps, each a fixed command:
          a) cut: [start, start + 20 s) re-encoded with libx264 veryfast
             (frame-exact cut), no audio
          b) export the audio of the same 20 s as AAC mono, MP3 stereo and AC3
          c) package: -map the video + the 3 audio files into one MP4 with
             stream copy, a name per audio track (handler_name), the first audio
             track default, +faststart
        The intermediate files get uuid names in DATA_DIR and are always
        deleted; only output_file is left (on success).
        """
        start = self._int_param({"start": data.get("start", 0)}, "start",
                                0, VIDEO_START_MAX_S)
        if start is None:
            return
        output_name = data.get("output_file")
        if not isinstance(output_name, str) or not output_name.lower().endswith(".mp4"):
            self._send_error(400, "output_file must end with .mp4")
            return
        input_path = safe_video_path(data.get("input_video"))
        output_path = safe_path(output_name)
        if input_path is None or output_path is None:
            self._send_error(400, "File names must be plain names inside the video/shared directory")
            return
        if not os.path.isfile(input_path):
            self._send_error(404, "Input video not found")
            return

        source = self._probe_duration_and_audio(input_path)
        if source is None:
            self._send_result({"success": False, "error": "ffprobe of the source failed"})
            return
        duration, has_audio = source
        cut_s = BBB_CUT_S
        if start + cut_s > duration:
            self._send_error(400, f"start + {cut_s} s exceeds the video duration")
            return
        if not has_audio:
            self._send_error(400, "The video has no audio stream")
            return

        # Unique intermediate names for this request (concurrent requests
        # never share files); safe_path gives their resolved paths in DATA_DIR
        run_id = uuid.uuid4().hex
        video_tmp = safe_path(f"bbb_{run_id}_video.mp4")
        audio_tmps = [safe_path(f"bbb_{run_id}_audio{i}{suffix}")
                      for i, (suffix, _, _) in enumerate(BBB_AUDIO_TRACKS)]
        try:
            result = self._bbb_container_steps(input_path, start, cut_s,
                                               video_tmp, audio_tmps, output_path)
        finally:
            for path in (video_tmp, *audio_tmps):
                try:
                    os.remove(path)
                except FileNotFoundError:
                    pass
        self._send_result(result)

    def _bbb_container_steps(self, input_path, start, cut_s, video_tmp, audio_tmps,
                             output_path):
        """Run steps a), b), c) of /video/bbb-container; return the last result.

        Stops at the first failing step. All values come from the worker
        (validated ints, resolved paths, the BBB_AUDIO_TRACKS constants).
        """
        # -ss/-t before -i: only the segment is decoded; with re-encoding
        # ffmpeg drops the frames before `start`, so the cut is exact
        segment = ["-ss", str(start), "-t", str(cut_s), "-i", input_path]
        limits = ["-fs", str(VIDEO_MAX_OUTPUT_BYTES)]

        # a) cut: first video stream only, no audio, no timecode track
        cmd = ["ffmpeg", "-y", "-loglevel", "error", *INPUT_OPTS, *segment,
               "-map", "0:v:0", "-an",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
               "-pix_fmt", "yuv420p", "-write_tmcd", "0", *limits, video_tmp]
        result = self._run_ffmpeg(cmd, timeout=VIDEO_FFMPEG_TIMEOUT_S)
        if not result.get("success"):
            return result

        # b) export the first audio stream of the same segment three times
        for (_, codec_opts, _), audio_tmp in zip(BBB_AUDIO_TRACKS, audio_tmps):
            cmd = ["ffmpeg", "-y", "-loglevel", "error", *INPUT_OPTS, *segment,
                   "-map", "0:a:0", "-vn", *codec_opts, *limits, audio_tmp]
            result = self._run_ffmpeg(cmd, timeout=BBB_STEP_TIMEOUT_S)
            if not result.get("success"):
                return result

        # c) package: stream copy (no re-encoding) of input 0's video and
        # inputs 1..3's audio, one name per audio track, only a:0 default.
        # The name goes in handler_name: ffmpeg 5.1's mp4 muxer silently
        # drops a per-stream "title" tag, but writes handler_name into the
        # track's hdlr box, which ffprobe and players (VLC, mpv) show.
        cmd = ["ffmpeg", "-y", "-loglevel", "error"]
        for path in (video_tmp, *audio_tmps):
            cmd += [*INPUT_OPTS, "-i", path]
        cmd += ["-map", "0:v:0"]
        for i in range(len(audio_tmps)):
            cmd += ["-map", f"{i + 1}:a:0"]
        cmd += ["-c", "copy"]
        for i, (_, _, title) in enumerate(BBB_AUDIO_TRACKS):
            cmd += [f"-metadata:s:a:{i}", f"handler_name={title}",
                    f"-disposition:a:{i}", "default" if i == 0 else "0"]
        cmd += ["-movflags", "+faststart", *limits, output_path]
        return self._run_ffmpeg(cmd, timeout=BBB_STEP_TIMEOUT_S)

    def _probe_duration_and_audio(self, path):
        """(duration in s, has an audio stream) of a source video, or None.

        Fixed ffprobe command on a path the worker resolved itself.
        """
        cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file",
               "-show_entries", "format=duration:stream=codec_type",
               "-of", "json", path]
        result = self._run_ffmpeg(cmd, timeout=VIDEO_PROBE_TIMEOUT_S)
        if not result.get("success"):
            return None
        try:
            probe = json.loads(result.get("stdout") or "")
            duration = float(probe["format"]["duration"])
            has_audio = any(isinstance(s, dict) and s.get("codec_type") == "audio"
                            for s in probe.get("streams", []))
        except (ValueError, KeyError, TypeError, AttributeError):
            logger.warning("ffprobe output not recognised: %r",
                           (result.get("stdout") or "")[:200])
            return None
        return duration, has_audio

    def _probe_video(self, path):
        """pix_fmt, width, height, frames, duration and size of a video, or None.

        Fixed ffprobe command on a path the worker resolved itself; it goes
        through _run_ffmpeg (timeout, concurrency limit, logging).
        -count_packets counts the video frames without decoding them.
        """
        cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file",
               "-select_streams", "v:0", "-count_packets",
               "-show_entries", "stream=pix_fmt,width,height,nb_read_packets:format=duration,size",
               "-of", "json", path]
        result = self._run_ffmpeg(cmd)
        if not result.get("success"):
            return None
        try:
            probe = json.loads(result.get("stdout") or "")
            stream = probe["streams"][0]
            info = {
                "pix_fmt": str(stream["pix_fmt"]),
                "width": int(stream["width"]),
                "height": int(stream["height"]),
                "frames": int(stream["nb_read_packets"]),
                "duration": float(probe["format"]["duration"]),
                "size_bytes": int(probe["format"]["size"]),
            }
        except (ValueError, KeyError, IndexError, TypeError):
            logger.warning("ffprobe output not recognised: %r",
                           (result.get("stdout") or "")[:200])
            return None
        # Only a whitelisted pix_fmt name is ever sent back
        if info["pix_fmt"] not in PIX_FMT_BY_SUBSAMPLING.values():
            logger.warning("unexpected pix_fmt from ffprobe: %r", info["pix_fmt"][:32])
            return None
        return info

    def _handle_version(self):
        """Report the installed ffmpeg version.

        Fixed command without any caller input. It goes through _run_ffmpeg,
        so it keeps the timeout and the concurrency limit of every other run.
        """
        result = self._run_ffmpeg(["ffmpeg", "-hide_banner", "-version"])
        version = parse_ffmpeg_version(result.get("stdout")) if result.get("success") else None
        if version is None:
            if result.get("success"):
                logger.warning("ffmpeg -version output not recognised: %r",
                               (result.get("stdout") or "")[:200])
                result = {"success": False, "error": "unrecognised -version output"}
            self._send_result(result)   # generic failure, details only in the log
            return
        self._send_json({"success": True, "ffmpeg_version": version})

    def _run_ffmpeg(self, cmd, timeout=FFMPEG_TIMEOUT_S):
        """Run ffmpeg command and return result dict.

        timeout: seconds before ffmpeg is killed (videos use a longer one).
        """
        # Log the exact command, its return code and duration (Ex 10).
        # shlex.join quotes each argument so the log line is unambiguous.
        start = time.monotonic()
        command_str = shlex.join(str(part) for part in cmd)
        # At most MAX_CONCURRENT_FFMPEG processes at once (Ex 10, D)
        if not _ffmpeg_slots.acquire(timeout=QUEUE_WAIT_S):
            logger.warning("ffmpeg client=%s returncode=BUSY command=%s",
                           self.client_address[0], command_str)
            return {"success": False, "error": "FFmpeg worker busy",
                    "command": " ".join(cmd)}
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                # errors="replace": undecodable ffmpeg output can no longer
                # raise UnicodeDecodeError in the handler (Ex 10, D)
                text=True, errors="replace",
                timeout=timeout,
                cwd=DATA_DIR
            )
            logger.info(
                "ffmpeg client=%s returncode=%s duration_ms=%.1f command=%s",
                self.client_address[0], result.returncode,
                (time.monotonic() - start) * 1000, command_str,
            )
            return {
                "success": result.returncode == 0,
                "returncode": result.returncode,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "command": " ".join(cmd)
            }
        except subprocess.TimeoutExpired:
            logger.warning(
                "ffmpeg client=%s returncode=TIMEOUT duration_ms=%.1f command=%s",
                self.client_address[0], (time.monotonic() - start) * 1000,
                command_str,
            )
            return {
                "success": False,
                "error": f"FFmpeg timeout ({timeout}s)",
                "command": " ".join(cmd)
            }
        except Exception as e:
            logger.warning(
                "ffmpeg client=%s returncode=ERROR duration_ms=%.1f error=%s: %s command=%s",
                self.client_address[0], (time.monotonic() - start) * 1000,
                type(e).__name__, e, command_str,
            )
            return {
                "success": False,
                "error": str(e),
                "command": " ".join(cmd)
            }
        finally:
            _ffmpeg_slots.release()

    def _send_json(self, data, status=200):
        """Send JSON response."""
        self._status = status  # remembered for the request log line (Ex 10)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode('utf-8'))

    def _send_result(self, result):
        """Send the outcome of one ffmpeg run WITHOUT its internals (Ex 10, H).

        stdout/stderr/command stay in the worker (the failure is logged with
        ffmpeg's last stderr lines); the client only learns success or a
        generic error. /metrics parses stderr itself before calling this.
        """
        if result.get("success"):
            self._send_json({"success": True})
            return
        logger.warning("ffmpeg failed client=%s error=%s stderr_tail=%r",
                       self.client_address[0], result.get("error", "-"),
                       (result.get("stderr") or "")[-500:])
        self._send_json({"success": False, "error": "FFmpeg operation failed"})

    def _send_error(self, status, message):
        """Send error response."""
        self._send_json({"success": False, "error": message}, status)

    def log_message(self, format, *args):
        """Suppress http.server's default stderr lines (replaced by _logged)."""
        pass


def run_server():
    """Run the HTTP server.

    ThreadingHTTPServer (Ex 10, D): one thread per connection, so a slow or
    long request no longer blocks /health and every other request.
    """
    server = ThreadingHTTPServer(("0.0.0.0", 8080), FFmpegHandler)
    server.daemon_threads = True
    logger.info("FFmpeg HTTP worker starting on port 8080 (data dir %s)", DATA_DIR)
    server.serve_forever()


if __name__ == "__main__":
    run_server()