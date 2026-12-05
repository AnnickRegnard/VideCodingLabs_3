"""Security regression tests for the Exercise 10 attacks.

Each test guards against hostile input to the API or the FFmpeg worker
(oversized uploads, decompression bombs, path traversal, argument injection
and similar) and gives the attack number(s) it covers in its docstring or comments.

Worker tests start the real FFmpegHandler on a free local port, in a thread,
with SHARED_DATA_DIR pointing at a pytest tmp dir. ffmpeg is not installed in
the API image where the tests run, so subprocess.run inside the worker module
is replaced by a fake that records the command and pretends ffmpeg succeeded.
"""
import socket
import subprocess
import time
import threading
from http.server import ThreadingHTTPServer

import pytest
import requests

import ffmpeg_worker


# ============================================================
# Worker fixture: real HTTP server + recorded ffmpeg commands
# ============================================================

class FakeFFmpeg:
    """Stand-in for subprocess.run: records commands, returns canned output."""

    def __init__(self):
        self.commands = []
        self.stderr = ""

    def __call__(self, cmd, **kwargs):
        self.commands.append(list(cmd))
        self.kwargs = kwargs
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr=self.stderr)


@pytest.fixture
def worker(tmp_path, monkeypatch):
    """Yield (base_url, fake_ffmpeg, data_dir) for a worker on a free port."""
    fake = FakeFFmpeg()
    monkeypatch.setattr(ffmpeg_worker, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(ffmpeg_worker.subprocess, "run", fake)
    server = ThreadingHTTPServer(("127.0.0.1", 0), ffmpeg_worker.FFmpegHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    (tmp_path / "in.png").write_bytes(b"\x89PNG fake")
    yield f"http://127.0.0.1:{server.server_address[1]}", fake, tmp_path
    server.shutdown()
    server.server_close()


def _post(base, path, payload):
    return requests.post(f"{base}{path}", json=payload, timeout=5)


# ============================================================
# Group A: generic /run replaced by fixed operations
# (#13 file read, #14 file write, #15 SSRF, #17 disk fill, #18 huge stdout)
# ============================================================

def test_run_endpoint_removed(worker):
    """#13/#14/#15/#17/#18: arbitrary ffmpeg arguments are no longer accepted."""
    base, fake, _ = worker
    r = _post(base, "/run", {"args": ["-i", "/etc/passwd", "-f", "rawvideo", "-"]})
    assert r.status_code == 404
    assert fake.commands == []


def test_encode_jpeg_builds_fixed_command(worker):
    """The worker builds the command; only q and file names come from the caller."""
    base, fake, data_dir = worker
    r = _post(base, "/encode/jpeg", {"input_file": "in.png", "output_file": "o.jpg", "q": 5})
    assert r.status_code == 200 and r.json()["success"] is True
    cmd = fake.commands[0]
    assert cmd[cmd.index("-q:v") + 1] == "5"
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"      # #15
    assert cmd[cmd.index("-frames:v") + 1] == "1"                   # #17/#18
    assert cmd[cmd.index("-fs") + 1] == str(ffmpeg_worker.MAX_OUTPUT_BYTES)
    assert cmd[-1] == str(data_dir / "o.jpg")


@pytest.mark.parametrize("q", [1, 32, "5", 2.5, True, None])
def test_encode_jpeg_rejects_bad_quality(worker, q):
    base, fake, _ = worker
    r = _post(base, "/encode/jpeg", {"input_file": "in.png", "output_file": "o.jpg", "q": q})
    assert r.status_code == 400
    assert fake.commands == []


def test_encode_jpeg_rejects_other_output_formats(worker):
    """#17/#18: the caller cannot pick a raw video container as output."""
    base, fake, _ = worker
    r = _post(base, "/encode/jpeg", {"input_file": "in.png", "output_file": "fill.avi", "q": 5})
    assert r.status_code == 400
    assert fake.commands == []


def test_encode_jpeg2000_level_validated(worker):
    base, fake, _ = worker
    ok = _post(base, "/encode/jpeg2000",
               {"input_file": "in.png", "output_file": "o.jp2", "compression_level": 12})
    assert ok.status_code == 200
    assert "libopenjpeg" in fake.commands[0]
    bad = _post(base, "/encode/jpeg2000",
                {"input_file": "in.png", "output_file": "o.jp2", "compression_level": 0})
    assert bad.status_code == 400
    assert len(fake.commands) == 1


def test_metrics_parses_psnr_and_ssim(worker):
    base, fake, data_dir = worker
    (data_dir / "d.jpg").write_bytes(b"x")
    fake.stderr = ("[Parsed_psnr_0 @ 0x1] PSNR y:40 u:41 v:42 average:35.55 min:30 max:40\n"
                   "[Parsed_ssim_0 @ 0x2] SSIM Y:0.9 U:0.9 V:0.9 All:0.9422 (12.4)\n")
    r = _post(base, "/metrics", {"reference_file": "in.png", "distorted_file": "d.jpg"})
    assert r.status_code == 200
    assert r.json()["psnr"] == pytest.approx(35.55)
    assert r.json()["ssim"] == pytest.approx(0.9422)
    for cmd in fake.commands:
        assert cmd.count("-protocol_whitelist") == 2   # both inputs restricted


def test_parse_metric_missing_returns_zero():
    assert ffmpeg_worker.parse_metric("psnr", "no metric here") == 0.0


# ============================================================
# Group B: every path confined to the shared directory
# (#10 path escape / existence oracle, #11 writes outside /data)
# ============================================================

BAD_NAMES = ["/etc/passwd", "../etc/passwd", "../../tmp/x.png", "sub/x.png",
             "..", ".", "", "a\\b.png", "/tmp/ex10_pwn.png", "x\x00.png"]


@pytest.mark.parametrize("name", BAD_NAMES)
def test_safe_path_rejects(name, tmp_path, monkeypatch):
    monkeypatch.setattr(ffmpeg_worker, "DATA_DIR", str(tmp_path))
    assert ffmpeg_worker.safe_path(name) is None


def test_safe_path_accepts_plain_name(tmp_path, monkeypatch):
    monkeypatch.setattr(ffmpeg_worker, "DATA_DIR", str(tmp_path))
    assert ffmpeg_worker.safe_path("in.png") == str((tmp_path / "in.png").resolve())


def test_safe_path_rejects_symlink_escape(tmp_path, monkeypatch):
    """A symlink planted in the shared dir must not lead outside it."""
    monkeypatch.setattr(ffmpeg_worker, "DATA_DIR", str(tmp_path))
    (tmp_path / "link.png").symlink_to("/etc/passwd")
    assert ffmpeg_worker.safe_path("link.png") is None


@pytest.mark.parametrize("endpoint,payload", [
    ("/resize", {"input_file": "/etc/passwd", "output_file": "o.png", "scale": 2}),
    ("/chroma", {"input_file": "../etc/hostname", "output_file": "o.png"}),
    ("/chroma", {"input_file": "in.png", "output_file": "/tmp/ex10_pwn.png"}),
    ("/resize", {"input_file": "in.png", "output_file": "../tmp/x.png", "scale": 2}),
    ("/encode/jpeg", {"input_file": "in.png", "output_file": "../o.jpg", "q": 5}),
    ("/encode/jpeg2000", {"input_file": "/etc/passwd", "output_file": "o.jp2",
                          "compression_level": 5}),
    ("/metrics", {"reference_file": "/etc/passwd", "distorted_file": "in.png"}),
])
def test_endpoints_reject_paths_outside_shared_dir(worker, endpoint, payload):
    """#10/#11: no endpoint runs ffmpeg on a path outside the shared dir."""
    base, fake, _ = worker
    r = _post(base, endpoint, payload)
    assert r.status_code == 400
    assert fake.commands == []


def test_no_existence_oracle(worker):
    """#10: existing and missing system files get the same answer."""
    base, _, _ = worker
    existing = _post(base, "/resize", {"input_file": "/etc/passwd", "output_file": "o.png"})
    missing = _post(base, "/resize", {"input_file": "/etc/nope", "output_file": "o.png"})
    assert existing.status_code == missing.status_code == 400
    assert existing.json() == missing.json()


# ============================================================
# Group C: resize/chroma parameters validated
# (#12 filter injection through `scale`, #23 silent chroma fallback)
# ============================================================

INJECTION = "1:ih/1,sendcmd=f=/etc/passwd,metadata=mode=add:key=k:value='"


@pytest.mark.parametrize("scale", [INJECTION, "2", 0, -1, 2.5, True, None,
                                   ffmpeg_worker.MAX_SCALE + 1, [2]])
def test_resize_rejects_bad_scale(worker, scale):
    """#12: only an int in range reaches the -vf filter string."""
    base, fake, _ = worker
    r = _post(base, "/resize", {"input_file": "in.png", "output_file": "o.png", "scale": scale})
    assert r.status_code == 400
    assert fake.commands == []


def test_resize_valid_scale_builds_plain_filter(worker):
    base, fake, _ = worker
    r = _post(base, "/resize", {"input_file": "in.png", "output_file": "o.png", "scale": 4})
    assert r.status_code == 200
    cmd = fake.commands[0]
    assert cmd[cmd.index("-vf") + 1] == "scale=iw/4:ih/4"


def test_resize_default_scale_is_two(worker):
    base, fake, _ = worker
    r = _post(base, "/resize", {"input_file": "in.png", "output_file": "o.png"})
    assert r.status_code == 200
    assert "scale=iw/2:ih/2" in fake.commands[0]


@pytest.mark.parametrize("mode", ["4:1:1", "yuv444p", "", 420, None])
def test_chroma_rejects_unknown_mode(worker, mode):
    """#23: no silent fallback to 4:2:0 for an unknown mode."""
    base, fake, _ = worker
    r = _post(base, "/chroma", {"input_file": "in.png", "output_file": "o.png",
                                "subsampling": mode})
    assert r.status_code == 400
    assert fake.commands == []


@pytest.mark.parametrize("mode,pix_fmt", [("4:4:4", "yuv444p"), ("4:2:2", "yuv422p"),
                                          ("4:2:0", "yuv420p")])
def test_chroma_valid_modes(worker, mode, pix_fmt):
    base, fake, _ = worker
    r = _post(base, "/chroma", {"input_file": "in.png", "output_file": "o.png",
                                "subsampling": mode})
    assert r.status_code == 200
    cmd = fake.commands[0]
    assert cmd[cmd.index("-pix_fmt") + 1] == pix_fmt


# ============================================================
# Group D: threaded server, body limits, timeouts
# (#16 long request blocks the worker, #19 malformed bodies, #20 slowloris)
# ============================================================

def _raw_request(base, raw, timeout=5):
    """Send raw bytes to the worker and return the status line ('' if none)."""
    host, port = base.replace("http://", "").split(":")
    with socket.create_connection((host, int(port)), timeout=timeout) as sock:
        sock.sendall(raw)
        data = b""
        try:
            while b"\r\n" not in data:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
        except socket.timeout:
            pass
    return data.split(b"\r\n", 1)[0].decode("latin-1")


def _post_raw(base, body, length=None, extra=b""):
    length = len(body) if length is None else length
    head = (b"POST /resize HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
            + (b"Content-Length: " + str(length).encode() + b"\r\n" if length != "none" else b"")
            + extra + b"\r\n")
    return _raw_request(base, head + body)


@pytest.mark.parametrize("body,expected", [
    (b"\xff\xfe\x00 not utf-8", "400"),          # #19 non-UTF-8
    (b"[1, 2, 3]", "400"),                       # #19 JSON list, not an object
    (b'"just a string"', "400"),
    (b"{not json", "400"),
    (b'{"input_file": 5, "output_file": ["x"], "scale": 2}', "400"),   # wrong types
])
def test_malformed_bodies_get_400_json(worker, body, expected):
    """#19: malformed bodies get an HTTP answer instead of a dropped connection."""
    base, fake, _ = worker
    assert expected in _post_raw(base, body)
    assert fake.commands == []


def test_body_size_limits(worker):
    """#19: missing, invalid, negative and oversized Content-Length."""
    base, fake, _ = worker
    assert " 411 " in _post_raw(base, b"{}", length="none")
    assert " 400 " in _post_raw(base, b"{}", length="abc")
    assert " 400 " in _post_raw(base, b"{}", length=-5)
    # Claims 10 GB but sends nothing: must be refused without reading
    assert " 413 " in _post_raw(base, b"", length=10 * 1024 ** 3)
    assert fake.commands == []


def test_threaded_server_answers_while_a_client_stalls(worker, monkeypatch):
    """#16/#20: one stalled connection no longer blocks other requests."""
    base, _, _ = worker
    host, port = base.replace("http://", "").split(":")
    stalled = socket.create_connection((host, int(port)))
    try:
        # Half a request: headers promise a body that never arrives
        stalled.sendall(b"POST /resize HTTP/1.1\r\nHost: x\r\nContent-Length: 50\r\n\r\n{")
        start = time.monotonic()
        r = requests.get(f"{base}/health", timeout=3)
        assert r.status_code == 200
        assert time.monotonic() - start < 1.0
    finally:
        stalled.close()


def test_slow_client_is_disconnected(worker, monkeypatch):
    """#20: the socket timeout closes a connection that never finishes."""
    base, _, _ = worker
    monkeypatch.setattr(ffmpeg_worker.FFmpegHandler, "timeout", 1)
    host, port = base.replace("http://", "").split(":")
    with socket.create_connection((host, int(port)), timeout=5) as sock:
        sock.sendall(b"POST /resize HTTP/1.1\r\nHost: x\r\n")   # headers never end
        start = time.monotonic()
        assert sock.recv(1024) == b""        # server closed the connection
        assert time.monotonic() - start < 4


def test_ffmpeg_runs_with_timeout_and_pixel_cap(worker):
    """#16: every ffmpeg run has a timeout and a decoder pixel limit."""
    base, fake, _ = worker
    r = _post(base, "/resize", {"input_file": "in.png", "output_file": "o.png", "scale": 2})
    assert r.status_code == 200
    assert fake.kwargs["timeout"] == ffmpeg_worker.FFMPEG_TIMEOUT_S
    cmd = fake.commands[0]
    assert cmd[cmd.index("-max_pixels") + 1] == str(ffmpeg_worker.MAX_INPUT_PIXELS)


def test_ffmpeg_timeout_reported(worker, monkeypatch):
    base, _, _ = worker

    def too_slow(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(ffmpeg_worker.subprocess, "run", too_slow)
    r = _post(base, "/resize", {"input_file": "in.png", "output_file": "o.png", "scale": 2})
    assert r.json()["success"] is False
    # the slot is released again after a timeout
    assert ffmpeg_worker._ffmpeg_slots.acquire(timeout=0.1)
    ffmpeg_worker._ffmpeg_slots.release()


# ============================================================
# Group E: API upload size and pixel limits
# (#1 200 MB upload, #3 decompression bomb, #8 image smaller than 8x8)
# ============================================================

import io                                    # noqa: E402  (grouped per section)
import struct                                # noqa: E402
import zlib                                  # noqa: E402

from fastapi import HTTPException, UploadFile   # noqa: E402
from fastapi.testclient import TestClient       # noqa: E402
from PIL import Image                           # noqa: E402

from app import limits                          # noqa: E402
from app.main import app                        # noqa: E402

api = TestClient(app)


def _png_header_only(width, height):
    """PNG that declares width x height but holds one row: a decompression bomb."""
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(b"\x00" * (width + 1))) + chunk(b"IEND", b""))


def _png(width, height):
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (120, 60, 30)).save(buf, "PNG")
    return buf.getvalue()


UPLOAD_ENDPOINTS = [("/image/resize", {"scale": 2}), ("/image/chroma", {}),
                    ("/jpeg/encode", {}), ("/battle", {"target_size_bytes": 5000})]


@pytest.mark.parametrize("endpoint,params", UPLOAD_ENDPOINTS)
def test_upload_over_20_mb_is_413(endpoint, params):
    """#1: a too-large upload is refused (from Content-Length, before parsing)."""
    big = b"\x00" * (limits.MAX_REQUEST_BYTES + 1)
    r = api.post(endpoint, params=params, files={"file": ("big.png", big, "image/png")})
    assert r.status_code == 413


def test_chunked_upload_over_limit_is_413():
    """#1: a body without Content-Length is counted while it streams in."""
    def body():
        yield b"--x\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.png\"\r\n\r\n"
        chunk = b"\x00" * (1024 * 1024)
        for _ in range(limits.MAX_REQUEST_BYTES // len(chunk) + 2):
            yield chunk
    r = api.post("/image/resize", content=body(),
                 headers={"content-type": "multipart/form-data; boundary=x"})
    assert r.status_code == 413


def test_open_upload_image_checks_spooled_size():
    """#1: the loader refuses a big file without reading it."""
    upload = UploadFile(io.BytesIO(b"\x00" * 16), size=limits.MAX_UPLOAD_BYTES + 1)
    with pytest.raises(HTTPException) as info:
        limits.open_upload_image(upload)
    assert info.value.status_code == 413


@pytest.mark.parametrize("endpoint,params", UPLOAD_ENDPOINTS)
@pytest.mark.parametrize("width,height", [(5001, 5000), (50000, 50000), (13000, 13000)])
def test_decompression_bomb_refused(endpoint, params, width, height):
    """#3: images over 25 MP are refused before any pixel is decoded."""
    r = api.post(endpoint, params=params,
                 files={"file": ("bomb.png", _png_header_only(width, height), "image/png")})
    assert r.status_code == 400
    assert "too large" in r.json()["detail"].lower()


def test_pillow_limit_lowered_and_over_limit_refused():
    """#3: Pillow's limit is lowered; anything that would only WARN is refused.

    app/limits.py also turns DecompressionBombWarning into an error at import,
    but pytest resets warning filters around collection, so the test checks
    the behaviour: open_upload_image refuses every image above the limit
    itself (the explicit width x height check).
    """
    assert Image.MAX_IMAGE_PIXELS == limits.MAX_IMAGE_PIXELS
    one_over = _png_header_only(5001, 5000)          # 25,005,000 pixels
    assert 5001 * 5000 > limits.MAX_IMAGE_PIXELS
    with pytest.raises(HTTPException) as info:
        limits.open_upload_image(UploadFile(io.BytesIO(one_over)))
    assert info.value.status_code == 400


def test_image_just_under_limit_still_opens():
    img = limits.open_upload_image(UploadFile(io.BytesIO(_png_header_only(5000, 5000))))
    assert img.size == (5000, 5000)


@pytest.mark.parametrize("size", [(7, 7), (1, 1), (64, 7), (7, 64)])
def test_jpeg_encode_tiny_image_is_400(size):
    """#8: smaller than one 8x8 block -> 400, not 500."""
    r = api.post("/jpeg/encode", files={"file": ("t.png", _png(*size), "image/png")})
    assert r.status_code == 400
    assert "8x8" in r.json()["detail"]


def test_jpeg_encode_8x8_still_works():
    r = api.post("/jpeg/encode", files={"file": ("t.png", _png(8, 8), "image/png")})
    assert r.status_code == 200


# ============================================================
# Group F: bounded /color/rgb-to-yuv payload
# (#24 1,000,000 pixels in one JSON body)
# ============================================================

from app.schemas import MAX_PIXELS_PER_REQUEST   # noqa: E402

PIXEL = {"r": 1, "g": 2, "b": 3}


def test_rgb_to_yuv_max_pixels_still_works():
    r = api.post("/color/rgb-to-yuv", json={"pixels": [PIXEL] * MAX_PIXELS_PER_REQUEST})
    assert r.status_code == 200
    assert len(r.json()["pixels"]) == MAX_PIXELS_PER_REQUEST


def test_rgb_to_yuv_one_pixel_too_many_is_422():
    """#24: the list length is validated (Pydantic max_length)."""
    r = api.post("/color/rgb-to-yuv", json={"pixels": [PIXEL] * (MAX_PIXELS_PER_REQUEST + 1)})
    assert r.status_code == 422


@pytest.mark.parametrize("count", [100_000, 700_000])
def test_rgb_to_yuv_large_body_is_413_before_parsing(count):
    """#24: bodies over 512 KB never reach the JSON parser."""
    r = api.post("/color/rgb-to-yuv", json={"pixels": [PIXEL] * count})
    assert r.status_code == 413


def test_single_pixel_object_still_accepted():
    r = api.post("/color/rgb-to-yuv", json={"pixels": {"r": 255, "g": 128, "b": 0}})
    assert r.status_code == 200
    assert r.json()["pixels"] == [{"y": 146, "u": 53, "v": 193}]


def test_body_limit_applies_per_path():
    """The 512 KB JSON limit is only for /color; uploads keep 21 MB."""
    middleware = limits.BodySizeLimitMiddleware(None, default=limits.MAX_REQUEST_BYTES,
                                                limits={"/color/": limits.MAX_JSON_BODY_BYTES})
    assert middleware._limit_for("/color/rgb-to-yuv") == limits.MAX_JSON_BODY_BYTES
    assert middleware._limit_for("/image/resize") == limits.MAX_REQUEST_BYTES


# ============================================================
# Group G: event loop kept free + battles isolated
# (#4 one large photo on /jpeg/encode, #25 100 concurrent encodes,
#  #27 concurrent battles racing on the shared dir)
# ============================================================

import asyncio                                       # noqa: E402
import concurrent.futures as cf                      # noqa: E402

import numpy as np                                   # noqa: E402

from app.routers import battle as battle_router      # noqa: E402
from app.routers import color as color_router        # noqa: E402
from app.routers import image as image_router        # noqa: E402
from app.routers import jpeg as jpeg_router          # noqa: E402
from services.ffmpeg_client import FFmpegClient      # noqa: E402


@pytest.mark.parametrize("route", [battle_router.battle, color_router.rgb_to_yuv,
                                   image_router.resize_image,
                                   image_router.chroma_subsampling, jpeg_router.jpeg_encode])
def test_heavy_routes_are_sync(route):
    """#4/#25: sync routes run in the threadpool, not on the event loop."""
    assert not asyncio.iscoroutinefunction(route)


def test_health_answers_while_jpeg_encode_runs(monkeypatch):
    """#4: a slow /jpeg/encode no longer blocks /health."""
    def slow_minijpeg(img, quality):
        time.sleep(2)
        return img, 1
    monkeypatch.setattr(jpeg_router, "MiniJPEG", slow_minijpeg)
    with cf.ThreadPoolExecutor(1) as pool:
        future = pool.submit(api.post, "/jpeg/encode",
                             files={"file": ("t.png", _png(16, 16), "image/png")})
        time.sleep(0.3)                      # the encode is now running
        start = time.monotonic()
        assert api.get("/health").status_code == 200
        assert time.monotonic() - start < 1.0
        assert future.result(timeout=10).status_code == 200


def test_jpeg_encode_pixel_cap():
    """#4: /jpeg/encode refuses images over its own (smaller) limit."""
    side = int(limits.MAX_JPEG_ENCODE_PIXELS ** 0.5) + 1
    r = api.post("/jpeg/encode",
                 files={"file": ("b.png", _png_header_only(side, side), "image/png")})
    assert r.status_code == 400
    assert "/jpeg/encode" in r.json()["detail"]


def test_busy_server_answers_503(monkeypatch):
    """#25: when every image slot is taken, requests get 503 instead of piling up."""
    monkeypatch.setattr(limits, "IMAGE_JOB_WAIT_S", 0.1)
    taken = [limits._image_jobs.acquire(timeout=1) for _ in range(limits.MAX_CONCURRENT_IMAGE_JOBS)]
    try:
        assert all(taken)
        r = api.post("/image/resize", params={"scale": 2},
                     files={"file": ("t.png", _png(16, 16), "image/png")})
        assert r.status_code == 503
    finally:
        for _ in taken:
            limits._image_jobs.release()


class _FakeWorkerClient(FFmpegClient):
    """FFmpegClient whose worker calls happen in a local dir, slowly.

    Encoded size depends on the INPUT file's size, so a battle that reads
    another battle's baseline gets a different (wrong) answer, and any
    missing input file raises, as the real worker would (404).
    """

    def is_available(self):
        return True

    def _worker_op(self, endpoint, payload):
        time.sleep(0.002)
        d = self.shared_data_dir
        if endpoint == "/metrics":
            for key in ("reference_file", "distorted_file"):
                if not (d / payload[key]).exists():
                    raise RuntimeError(f"missing {payload[key]}")
            return {"success": True, "psnr": 30.0, "ssim": 0.9}
        src = d / payload["input_file"]
        if not src.exists():
            raise RuntimeError(f"missing {payload['input_file']}")
        knob = payload.get("q") or payload.get("compression_level")
        (d / payload["output_file"]).write_bytes(b"x" * (src.stat().st_size // knob))
        return {"success": True}


def _battle_image(seed):
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, size=(32 + 8 * seed, 32, 3), dtype=np.uint8)


def test_parallel_battles_are_isolated(tmp_path):
    """#27: 8 battles at once give the same answers as one at a time."""
    client = _FakeWorkerClient(shared_data_dir=str(tmp_path))
    images = [_battle_image(i) for i in range(8)]
    expected = [client.battle(img, 3000) for img in images]
    assert list(tmp_path.iterdir()) == []
    with cf.ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda img: client.battle(img, 3000), images))
    assert results == expected
    assert list(tmp_path.iterdir()) == []      # every battle cleaned up its own files


def test_battle_cleanup_leaves_other_files_alone(tmp_path):
    """#27: cleanup deletes only this battle's files, never by glob."""
    others = ["battle_baseline_deadbeef.png", "battle_jpeg_q5_deadbeef.jpg",
              "battle_j2k_l3_deadbeef.jp2", "battle_0123_baseline.png"]
    for name in others:
        (tmp_path / name).write_bytes(b"someone else's file")
    _FakeWorkerClient(shared_data_dir=str(tmp_path)).battle(_battle_image(1), 3000)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(others)


# ============================================================
# Group H: generic error messages
# (#28 internal details in error messages)
# ============================================================

from unittest.mock import MagicMock, patch           # noqa: E402

INTERNAL_MARKERS = ["/data/", "/etc/", "/tmp/", "Errno", "stderr", "command",
                    "cannot identify", "Traceback", "-protocol_whitelist"]


def _assert_no_internals(text):
    found = [m for m in INTERNAL_MARKERS if m in text]
    assert not found, f"internal details leaked: {found}: {text[:200]}"


@pytest.mark.parametrize("endpoint,params", UPLOAD_ENDPOINTS)
@pytest.mark.parametrize("payload", [b"not an image", b"\xff\xd8\xff\xe0 truncated jpeg", b""])
def test_invalid_upload_gets_generic_message(endpoint, params, payload):
    """#28: Pillow's error text is logged, not returned."""
    r = api.post(endpoint, params=params, files={"file": ("x.png", payload, "image/png")})
    assert r.status_code == 400
    assert r.json()["detail"] == "Invalid image file"


def test_battle_failure_hides_worker_stderr():
    """#28: ffmpeg stderr / paths from a failed battle never reach the client."""
    secret = ("FFmpeg operation /encode/jpeg failed: /data/battle_x.png: "
              "[Errno 2] No such file; command=ffmpeg -protocol_whitelist file")
    fake = MagicMock()
    fake.is_available.return_value = True
    fake.battle.side_effect = RuntimeError(secret)
    with patch("app.routers.battle.get_ffmpeg_client", return_value=fake):
        r = api.post("/battle", params={"target_size_bytes": 5000},
                     files={"file": ("t.png", _png(16, 16), "image/png")})
    assert r.status_code == 500
    _assert_no_internals(r.text)


def test_resize_failure_hides_details():
    fake = MagicMock()
    fake.resize.side_effect = RuntimeError("FFmpeg resize failed: /data/resize_in_x.png Errno 13")
    with patch("app.routers.image.get_ffmpeg_client", return_value=fake):
        r = api.post("/image/resize", params={"scale": 2},
                     files={"file": ("t.png", _png(16, 16), "image/png")})
    assert r.status_code == 500
    assert r.json()["detail"] == "Resize failed"


def test_422_does_not_echo_input():
    """#28: validation errors keep location and reason, not the whole input."""
    r = api.post("/color/rgb-to-yuv", json={"pixels": [PIXEL] * (MAX_PIXELS_PER_REQUEST + 1)})
    assert r.status_code == 422
    assert len(r.content) < 2000
    assert all("input" not in err for err in r.json()["detail"])


def test_worker_failure_response_has_no_stderr_or_command(worker, monkeypatch):
    """#28: the worker logs ffmpeg's stderr but only answers success/failure."""
    base, _, _ = worker

    def failing(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="",
                                           stderr="/data/in.png: Invalid data found")
    monkeypatch.setattr(ffmpeg_worker.subprocess, "run", failing)
    r = _post(base, "/encode/jpeg", {"input_file": "in.png", "output_file": "o.jpg", "q": 5})
    assert r.json() == {"success": False, "error": "FFmpeg operation failed"}


def test_worker_success_response_is_minimal(worker):
    base, _, _ = worker
    r = _post(base, "/resize", {"input_file": "in.png", "output_file": "o.png", "scale": 2})
    assert r.json() == {"success": True}


# ============================================================
# GET /version: fixed command, only the parsed version is returned
# ============================================================

FFMPEG_VERSION_OUTPUT = ("ffmpeg version 5.1.6-0+deb12u1 Copyright (c) 2000-2024 the FFmpeg developers\n"
                         "built with gcc 12 (Debian 12.2.0-14)\nconfiguration: --prefix=/usr\n")


def test_version_runs_fixed_command(worker, monkeypatch):
    base, fake, _ = worker

    def fake_run(cmd, **kwargs):
        fake(cmd, **kwargs)
        return subprocess.CompletedProcess(cmd, 0, stdout=FFMPEG_VERSION_OUTPUT, stderr="")

    monkeypatch.setattr(ffmpeg_worker.subprocess, "run", fake_run)
    r = requests.get(f"{base}/version?args=-i%20/etc/passwd", timeout=5)
    assert r.status_code == 200
    # only the version token, never the build configuration or the command
    assert r.json() == {"success": True, "ffmpeg_version": "5.1.6-0+deb12u1"}
    assert fake.commands == [["ffmpeg", "-hide_banner", "-version"]]
    assert fake.kwargs["timeout"] == ffmpeg_worker.FFMPEG_TIMEOUT_S


def test_version_unrecognised_output_is_generic_failure(worker):
    """FakeFFmpeg's empty stdout cannot be parsed: generic error, no output."""
    base, _, _ = worker
    r = requests.get(f"{base}/version", timeout=5)
    assert r.json() == {"success": False, "error": "FFmpeg operation failed"}


@pytest.mark.parametrize("stdout, expected", [
    (FFMPEG_VERSION_OUTPUT, "5.1.6-0+deb12u1"),
    ("ffmpeg version n7.1 Copyright", "n7.1"),
    ("ffmpeg version <script> x", None),
    ("ffmpeg version " + "9" * 65, None),
    ("something else", None),
    ("", None),
    (None, None),
])
def test_parse_ffmpeg_version(stdout, expected):
    assert ffmpeg_worker.parse_ffmpeg_version(stdout) == expected
