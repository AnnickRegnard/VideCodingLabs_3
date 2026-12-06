"""Tests for the worker's video operations (S2 Ex 2, 3, 4).

Like tests/test_security.py, the real FFmpegHandler is started in a thread
with DATA_DIR (and here VIDEOS_DIR) pointing at pytest tmp dirs.

- Most tests replace subprocess.run with FakeFFmpeg and assert on the
  command the worker builds and on the validation.
- test_video_resize_real_ffmpeg runs real ffmpeg on a tiny 1-second lavfi
  testsrc clip. It is skipped where ffmpeg is not installed (the API image);
  it needs only pytest, requests and ffmpeg_worker, so it can be run in the
  ffmpeg image (see PROMPTS.md, Exercise 2).
"""
import json
import shutil
import subprocess
import threading
from http.server import ThreadingHTTPServer

import pytest
import requests

import ffmpeg_worker


class FakeFFmpeg:
    """Stand-in for subprocess.run: records commands and kwargs, pretends success."""

    def __init__(self):
        self.commands = []
        self.kwargs = []

    def __call__(self, cmd, **kwargs):
        self.commands.append(list(cmd))
        self.kwargs.append(kwargs)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")


def _start_worker(tmp_path, monkeypatch):
    """Point the worker at tmp dirs and start it; return (server, base_url, videos, data)."""
    videos_dir = tmp_path / "videos"
    data_dir = tmp_path / "data"
    videos_dir.mkdir()
    data_dir.mkdir()
    monkeypatch.setattr(ffmpeg_worker, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(ffmpeg_worker, "VIDEOS_DIR", str(videos_dir))
    server = ThreadingHTTPServer(("127.0.0.1", 0), ffmpeg_worker.FFmpegHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}", videos_dir, data_dir


@pytest.fixture
def worker(tmp_path, monkeypatch):
    """Yield (base_url, fake_ffmpeg, videos_dir, data_dir) with ffmpeg faked."""
    fake = FakeFFmpeg()
    monkeypatch.setattr(ffmpeg_worker.subprocess, "run", fake)
    server, base, videos_dir, data_dir = _start_worker(tmp_path, monkeypatch)
    (videos_dir / "clip.mov").write_bytes(b"fake video")
    (tmp_path / "outside.mp4").write_bytes(b"outside /videos")
    yield base, fake, videos_dir, data_dir
    server.shutdown()
    server.server_close()


def _resize(base, **overrides):
    payload = {"input_video": "clip.mov", "output_file": "out.mp4",
               "width": 640, "height": 360, **overrides}
    payload = {k: v for k, v in payload.items() if v is not None}
    return requests.post(f"{base}/video/resize", json=payload, timeout=5)


def test_video_resize_builds_fixed_command(worker):
    """Only names and validated ints reach the command; video limits applied."""
    base, fake, videos_dir, data_dir = worker
    r = _resize(base, start=12, duration=5)
    assert r.status_code == 200 and r.json() == {"success": True}
    cmd = fake.commands[0]
    assert cmd[cmd.index("-i") + 1] == str((videos_dir / "clip.mov").resolve())
    assert cmd[-1] == str((data_dir / "out.mp4").resolve())
    assert cmd[cmd.index("-ss") + 1] == "12"
    assert cmd[cmd.index("-t") + 1] == "5"
    assert cmd[cmd.index("-vf") + 1] == "scale=640:360,setsar=1"
    assert cmd[cmd.index("-c:v") + 1] == "libx264"
    assert cmd[cmd.index("-preset") + 1] == "veryfast"
    assert cmd[cmd.index("-c:a") + 1] == "aac"
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
    assert cmd[cmd.index("-fs") + 1] == str(ffmpeg_worker.VIDEO_MAX_OUTPUT_BYTES)
    assert "-frames:v" not in cmd          # image-only limit not used for video
    assert fake.kwargs[0]["timeout"] == ffmpeg_worker.VIDEO_FFMPEG_TIMEOUT_S


def test_video_resize_defaults(worker):
    """start defaults to 0 and duration to 10 s."""
    base, fake, _, _ = worker
    assert _resize(base).status_code == 200
    cmd = fake.commands[0]
    assert (cmd[cmd.index("-ss") + 1], cmd[cmd.index("-t") + 1]) == ("0", "10")


@pytest.mark.parametrize("overrides", [
    {"width": 641}, {"height": 359},                 # odd
    {"width": 62}, {"width": 3842},                  # out of range
    {"height": 2162},
    {"width": "640"}, {"width": True}, {"width": 640.0},  # not a real int
    {"width": "640:360,drawtext=text=x"},            # filter injection attempt
    {"duration": 31}, {"duration": 0}, {"start": -1},
    {"output_file": "out.mkv"}, {"output_file": "../out.mp4"},
    {"output_file": "/tmp/out.mp4"}, {"output_file": None},
    {"input_video": "../outside.mp4"}, {"input_video": "/etc/passwd"},
    {"input_video": "clip.txt"}, {"input_video": None},
])
def test_video_resize_rejects_bad_input(worker, overrides):
    """Every invalid parameter is a 400 and ffmpeg never runs."""
    base, fake, _, _ = worker
    r = _resize(base, **overrides)
    assert r.status_code == 400
    assert fake.commands == []


def test_video_resize_symlink_escape(worker):
    """A symlink in /videos pointing outside it is refused."""
    base, fake, videos_dir, _ = worker
    (videos_dir / "link.mp4").symlink_to(videos_dir.parent / "outside.mp4")
    assert _resize(base, input_video="link.mp4").status_code == 400
    assert fake.commands == []


def test_video_resize_missing_input(worker):
    """A valid name that does not exist: 404 without echoing paths."""
    base, fake, _, _ = worker
    r = _resize(base, input_video="missing.mp4")
    assert r.status_code == 404
    assert "/" not in r.json()["error"]
    assert fake.commands == []


# ============================================================
# Real ffmpeg on a tiny lavfi testsrc clip (never the full movie)
# ============================================================

@pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
                    reason="ffmpeg is only installed in the ffmpeg image")
def test_video_resize_real_ffmpeg(tmp_path, monkeypatch):
    """1-second 320x240 testsrc + tone -> /video/resize 128x96 -> ffprobe."""
    server, base, videos_dir, data_dir = _start_worker(tmp_path, monkeypatch)
    try:
        clip = videos_dir / "testsrc.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=25",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
             "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-shortest", str(clip)],
            check=True, timeout=30)

        r = _resize(base, input_video="testsrc.mp4", width=128, height=96, duration=1)
        assert r.status_code == 200 and r.json() == {"success": True}

        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type,codec_name,width,height", "-of", "json",
             str(data_dir / "out.mp4")],
            capture_output=True, text=True, check=True, timeout=30)
        streams = {s["codec_type"]: s for s in json.loads(probe.stdout)["streams"]}
        assert streams["video"]["codec_name"] == "h264"
        assert (streams["video"]["width"], streams["video"]["height"]) == (128, 96)
        assert streams["audio"]["codec_name"] == "aac"
    finally:
        server.shutdown()
        server.server_close()


# ============================================================
# /video/chroma (S2 Ex 3)
# ============================================================

class FakeFFmpegWithProbe(FakeFFmpeg):
    """FakeFFmpeg that also answers the worker's ffprobe of the output."""

    def __init__(self, probe_stdout):
        super().__init__()
        self.probe_stdout = probe_stdout

    def __call__(self, cmd, **kwargs):
        super().__call__(cmd, **kwargs)
        stdout = self.probe_stdout if cmd[0] == "ffprobe" else ""
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")


def _probe_json(pix_fmt="yuv422p"):
    return json.dumps({
        "streams": [{"pix_fmt": pix_fmt, "width": 320, "height": 240,
                     "nb_read_packets": "25"}],
        "format": {"duration": "1.000000", "size": "12345"},
    })


@pytest.fixture
def chroma_worker(tmp_path, monkeypatch):
    """Like `worker`, but the fake also answers ffprobe with a yuv422p probe."""
    fake = FakeFFmpegWithProbe(_probe_json())
    monkeypatch.setattr(ffmpeg_worker.subprocess, "run", fake)
    server, base, videos_dir, data_dir = _start_worker(tmp_path, monkeypatch)
    (videos_dir / "clip.mov").write_bytes(b"fake video")
    yield base, fake, videos_dir, data_dir
    server.shutdown()
    server.server_close()


def _chroma(base, **overrides):
    payload = {"input_video": "clip.mov", "output_file": "out.mp4",
               "subsampling": "4:2:2", **overrides}
    payload = {k: v for k, v in payload.items() if v is not None}
    return requests.post(f"{base}/video/chroma", json=payload, timeout=5)


def test_video_chroma_builds_fixed_command(chroma_worker):
    """Whitelisted pix_fmt, fixed CRF/preset, no audio; then a fixed ffprobe."""
    base, fake, videos_dir, data_dir = chroma_worker
    r = _chroma(base, start=7, duration=2)
    assert r.status_code == 200
    assert r.json() == {"success": True, "pix_fmt": "yuv422p", "width": 320,
                        "height": 240, "frames": 25, "duration": 1.0,
                        "size_bytes": 12345}
    cmd, probe = fake.commands
    assert cmd[0] == "ffmpeg"
    assert cmd[cmd.index("-i") + 1] == str((videos_dir / "clip.mov").resolve())
    assert cmd[-1] == str((data_dir / "out.mp4").resolve())
    assert (cmd[cmd.index("-ss") + 1], cmd[cmd.index("-t") + 1]) == ("7", "2")
    assert cmd[cmd.index("-pix_fmt") + 1] == "yuv422p"
    assert cmd[cmd.index("-c:v") + 1] == "libx264"
    assert cmd[cmd.index("-preset") + 1] == "veryfast"
    assert cmd[cmd.index("-crf") + 1] == str(ffmpeg_worker.VIDEO_CHROMA_CRF)
    assert "-an" in cmd and "-c:a" not in cmd
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
    assert cmd[cmd.index("-fs") + 1] == str(ffmpeg_worker.VIDEO_MAX_OUTPUT_BYTES)
    assert "-frames:v" not in cmd
    assert fake.kwargs[0]["timeout"] == ffmpeg_worker.VIDEO_FFMPEG_TIMEOUT_S
    assert probe[0] == "ffprobe" and probe[-1] == str((data_dir / "out.mp4").resolve())


@pytest.mark.parametrize("mode,pix_fmt", [("4:4:4", "yuv444p"), ("4:2:2", "yuv422p"),
                                          ("4:2:0", "yuv420p")])
def test_video_chroma_pix_fmt_mapping(chroma_worker, mode, pix_fmt):
    """Each whitelisted mode maps to its pix_fmt; defaults start 0, duration 10."""
    base, fake, _, _ = chroma_worker
    fake.probe_stdout = _probe_json(pix_fmt)
    r = _chroma(base, subsampling=mode)
    assert r.status_code == 200 and r.json()["pix_fmt"] == pix_fmt
    cmd = fake.commands[0]
    assert cmd[cmd.index("-pix_fmt") + 1] == pix_fmt
    assert (cmd[cmd.index("-ss") + 1], cmd[cmd.index("-t") + 1]) == ("0", "10")


@pytest.mark.parametrize("overrides", [
    {"subsampling": "4:1:1"}, {"subsampling": "yuv420p"}, {"subsampling": None},
    {"subsampling": "4:2:0,format=gray"}, {"subsampling": ["4:2:0"]},
    {"duration": 31}, {"duration": 0}, {"start": -1}, {"start": "0"},
    {"output_file": "out.mkv"}, {"output_file": "../out.mp4"}, {"output_file": None},
    {"input_video": "../outside.mp4"}, {"input_video": "clip.txt"},
    {"input_video": None},
])
def test_video_chroma_rejects_bad_input(chroma_worker, overrides):
    """Every invalid parameter is a 400 and ffmpeg never runs."""
    base, fake, _, _ = chroma_worker
    assert _chroma(base, **overrides).status_code == 400
    assert fake.commands == []


def test_video_chroma_missing_input(chroma_worker):
    """A valid name that does not exist: 404 without echoing paths."""
    base, fake, _, _ = chroma_worker
    r = _chroma(base, input_video="missing.mp4")
    assert r.status_code == 404 and "/" not in r.json()["error"]
    assert fake.commands == []


@pytest.mark.parametrize("probe_stdout", ["", "not json", json.dumps({"streams": []}),
                                          _probe_json("gray; rm -rf /")])
def test_video_chroma_bad_probe_is_generic_failure(chroma_worker, probe_stdout):
    """Unusable ffprobe output: generic failure, nothing of it is echoed."""
    base, fake, _, _ = chroma_worker
    fake.probe_stdout = probe_stdout
    r = _chroma(base)
    assert r.json() == {"success": False, "error": "FFmpeg operation failed"}


@pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
                    reason="ffmpeg is only installed in the ffmpeg image")
def test_video_chroma_real_ffmpeg(tmp_path, monkeypatch):
    """1-second 320x240 testsrc -> /video/chroma in each mode -> ffprobe pix_fmt."""
    server, base, videos_dir, data_dir = _start_worker(tmp_path, monkeypatch)
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=25",
             "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
             str(videos_dir / "testsrc.mp4")],
            check=True, timeout=30)
        for mode, pix_fmt in ffmpeg_worker.PIX_FMT_BY_SUBSAMPLING.items():
            out = f"out_{pix_fmt}.mp4"
            r = _chroma(base, input_video="testsrc.mp4", output_file=out,
                        subsampling=mode, duration=1)
            body = r.json()
            assert r.status_code == 200 and body["success"]
            assert (body["pix_fmt"], body["width"], body["height"]) == (pix_fmt, 320, 240)
            assert body["frames"] == 25
            assert body["size_bytes"] == (data_dir / out).stat().st_size

            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries",
                 "stream=codec_type,codec_name,pix_fmt", "-of", "json",
                 str(data_dir / out)],
                capture_output=True, text=True, check=True, timeout=30)
            streams = json.loads(probe.stdout)["streams"]
            assert [s["codec_type"] for s in streams] == ["video"]   # no audio
            assert streams[0]["codec_name"] == "h264"
            assert streams[0]["pix_fmt"] == pix_fmt
    finally:
        server.shutdown()
        server.server_close()


# ============================================================
# /video/probe (S2 Ex 4)
# ============================================================

FAKE_PROBE_STDOUT = json.dumps({
    "streams": [{"index": 0, "codec_type": "video", "codec_name": "h264"}],
    "format": {"filename": "/videos/clip.mov", "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
               "nb_streams": 1},
})


def _probe(base, **overrides):
    payload = {"input_video": "clip.mov", **overrides}
    payload = {k: v for k, v in payload.items() if v is not None}
    return requests.post(f"{base}/video/probe", json=payload, timeout=5)


def test_video_probe_fixed_command(chroma_worker):
    """Fixed ffprobe command, short timeout; the JSON comes back without the path."""
    base, fake, videos_dir, _ = chroma_worker
    fake.probe_stdout = FAKE_PROBE_STDOUT
    r = _probe(base)
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["probe"]["streams"][0]["codec_name"] == "h264"
    assert body["probe"]["format"]["format_name"] == "mov,mp4,m4a,3gp,3g2,mj2"
    assert "filename" not in body["probe"]["format"]
    assert "/videos" not in r.text
    (cmd,) = fake.commands
    assert cmd == ["ffprobe", "-v", "error", "-protocol_whitelist", "file",
                   "-print_format", "json", "-show_format", "-show_streams",
                   str((videos_dir / "clip.mov").resolve())]
    assert fake.kwargs[0]["timeout"] == ffmpeg_worker.VIDEO_PROBE_TIMEOUT_S


@pytest.mark.parametrize("overrides", [
    {"input_video": None}, {"input_video": "../outside.mp4"},
    {"input_video": "/etc/passwd"}, {"input_video": "clip.txt"},
    {"input_video": ["clip.mov"]}, {"input_video": "-show_data.mov/x"},
])
def test_video_probe_rejects_bad_input(chroma_worker, overrides):
    """Invalid names are a 400 and ffprobe never runs."""
    base, fake, _, _ = chroma_worker
    assert _probe(base, **overrides).status_code == 400
    assert fake.commands == []


def test_video_probe_missing_input(chroma_worker):
    """A valid name that does not exist: 404 without echoing paths."""
    base, fake, _, _ = chroma_worker
    r = _probe(base, input_video="missing.mp4")
    assert r.status_code == 404 and "/" not in r.json()["error"]
    assert fake.commands == []


@pytest.mark.parametrize("stdout", ["", "not json", "[1, 2]", "null",
                                    json.dumps({"streams": "x"}),
                                    json.dumps({"format": []})])
def test_video_probe_bad_output_is_generic_failure(chroma_worker, stdout):
    """Unusable ffprobe output: generic failure, nothing of it echoed."""
    base, fake, _, _ = chroma_worker
    fake.probe_stdout = stdout
    assert _probe(base).json() == {"success": False, "error": "FFmpeg operation failed"}


def test_video_probe_ffprobe_failure_is_generic(worker, monkeypatch):
    """ffprobe exits non-zero: generic failure, no stderr in the answer."""
    base, _, _, _ = worker
    monkeypatch.setattr(ffmpeg_worker.subprocess, "run", lambda cmd, **kw: (
        subprocess.CompletedProcess(cmd, 1, stdout="", stderr="/videos/clip.mov: Invalid data")))
    r = _probe(base)
    assert r.json() == {"success": False, "error": "FFmpeg operation failed"}


@pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
                    reason="ffmpeg is only installed in the ffmpeg image")
def test_video_probe_real_ffprobe(tmp_path, monkeypatch):
    """1-second 320x240 25 fps testsrc + tone -> /video/probe -> summary."""
    # Load services/video_info.py by path: importing the services package
    # would pull in numpy/Pillow, which the ffmpeg image does not have
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "video_info", Path(__file__).resolve().parent.parent / "services" / "video_info.py")
    video_info = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(video_info)
    summarize_probe = video_info.summarize_probe
    server, base, videos_dir, _ = _start_worker(tmp_path, monkeypatch)
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=25",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=1:sample_rate=44100",
             "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-shortest", str(videos_dir / "testsrc.mp4")],
            check=True, timeout=30)
        r = _probe(base, input_video="testsrc.mp4")
        assert r.status_code == 200 and r.json()["success"]
        assert str(tmp_path) not in r.text            # no path leaked
        info = summarize_probe(r.json()["probe"])
        assert info["container"]["nb_streams"] == 2
        assert info["container"]["size_bytes"] == (videos_dir / "testsrc.mp4").stat().st_size
        assert 0.9 <= info["container"]["duration_s"] <= 1.1
        video = info["video"]
        assert (video["codec"], video["width"], video["height"]) == ("h264", 320, 240)
        assert (video["fps"], video["pix_fmt"], video["nb_frames"]) == (25.0, "yuv420p", 25)
        assert video["profile"] and video["level"]
        (audio,) = info["audio"]
        assert (audio["codec"], audio["sample_rate_hz"], audio["channels"]) == ("aac", 44100, 1)
    finally:
        server.shutdown()
        server.server_close()
