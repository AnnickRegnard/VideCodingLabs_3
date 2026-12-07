"""Tests for the worker's video operations (S2 Ex 2, 3, 4, 5).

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
import re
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


# ============================================================
# /video/tracks (S2 Ex 6)
# ============================================================

FAKE_TRACKS_STDOUT = json.dumps({
    "streams": [
        {"index": 0, "codec_type": "video", "codec_name": "h264"},
        {"index": 1, "codec_type": "audio", "codec_name": "aac"},
        {"index": 2, "codec_type": "audio", "codec_name": "mp3"},
        {"index": 3, "codec_type": "audio", "codec_name": "ac3"},
    ]
})

FAKE_TRACKS_EMPTY_STDOUT = json.dumps({"streams": []})


def _tracks(base, **overrides):
    payload = {"input_video": "clip.mov", **overrides}
    payload = {k: v for k, v in payload.items() if v is not None}
    return requests.post(f"{base}/video/tracks", json=payload, timeout=5)


def test_video_tracks_fixed_command(chroma_worker):
    """Fixed ffprobe command, short timeout; returns track_count and list of tracks."""
    base, fake, videos_dir, _ = chroma_worker
    fake.probe_stdout = FAKE_TRACKS_STDOUT
    r = _tracks(base)
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["track_count"] == 4
    assert body["tracks"] == [
        {"index": 0, "type": "video", "codec": "h264"},
        {"index": 1, "type": "audio", "codec": "aac"},
        {"index": 2, "type": "audio", "codec": "mp3"},
        {"index": 3, "type": "audio", "codec": "ac3"},
    ]
    (cmd,) = fake.commands
    assert cmd == ["ffprobe", "-v", "error", "-protocol_whitelist", "file",
                   "-print_format", "json", "-show_streams",
                   str((videos_dir / "clip.mov").resolve())]
    assert fake.kwargs[0]["timeout"] == ffmpeg_worker.VIDEO_PROBE_TIMEOUT_S


@pytest.mark.parametrize("overrides", [
    {"input_video": None}, {"input_video": "../outside.mp4"},
    {"input_video": "/etc/passwd"}, {"input_video": "clip.txt"},
    {"input_video": ["clip.mov"]}, {"input_video": "-show_data.mov/x"},
])
def test_video_tracks_rejects_bad_input(chroma_worker, overrides):
    """Invalid names are a 400 and ffprobe never runs."""
    base, fake, _, _ = chroma_worker
    assert _tracks(base, **overrides).status_code == 400
    assert fake.commands == []


def test_video_tracks_missing_input(chroma_worker):
    """A valid name that does not exist: 404 without echoing paths."""
    base, fake, _, _ = chroma_worker
    r = _tracks(base, input_video="missing.mov")
    assert r.status_code == 404 and "/" not in r.json()["error"]
    assert fake.commands == []


@pytest.mark.parametrize("stdout", ["", "not json", "[1, 2]", "null",
                                    json.dumps({"streams": "x"})])
def test_video_tracks_bad_output_is_generic_failure(chroma_worker, stdout):
    """Unusable ffprobe output: generic failure, nothing of it echoed."""
    base, fake, _, _ = chroma_worker
    fake.probe_stdout = stdout
    assert _tracks(base).json() == {"success": False, "error": "FFmpeg operation failed"}


@pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
                    reason="ffmpeg is only installed in the ffmpeg image")
def test_video_tracks_real_ffprobe(tmp_path, monkeypatch):
    """1-second 320x240 25 fps testsrc + tone -> /video/tracks -> 2 tracks (1 video, 1 audio)."""
    server, base, videos_dir, _ = _start_worker(tmp_path, monkeypatch)
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=25",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=1:sample_rate=44100",
             "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-shortest", str(videos_dir / "testsrc.mp4")],
            check=True, timeout=30)
        r = _tracks(base, input_video="testsrc.mp4")
        assert r.status_code == 200 and r.json()["success"]
        assert str(tmp_path) not in r.text            # no path leaked
        body = r.json()
        assert body["track_count"] == 2
        assert len(body["tracks"]) == 2
        # First track is video
        assert body["tracks"][0]["index"] == 0
        assert body["tracks"][0]["type"] == "video"
        assert body["tracks"][0]["codec"] == "h264"
        # Second track is audio
        assert body["tracks"][1]["index"] == 1
        assert body["tracks"][1]["type"] == "audio"
        assert body["tracks"][1]["codec"] == "aac"
    finally:
        server.shutdown()
        server.server_close()


# ============================================================
# /video/motion-vectors (S2 Ex 7)
# ============================================================

FAKE_MV_STDOUT = ""  # No stdout expected for video encoding


def _mv(base, **overrides):
    payload = {"input_video": "clip.mov", "output_file": "out.mp4", **overrides}
    payload = {k: v for k, v in payload.items() if v is not None}
    return requests.post(f"{base}/video/motion-vectors", json=payload, timeout=5)


def test_video_motion_vectors_builds_fixed_command(chroma_worker):
    """Fixed ffmpeg command with codecview filter; validates start/duration/output."""
    base, fake, videos_dir, data_dir = chroma_worker
    r = _mv(base, start=3, duration=4)
    assert r.status_code == 200 and r.json() == {"success": True}
    (cmd,) = fake.commands
    assert cmd[0] == "ffmpeg"
    assert cmd[cmd.index("-i") + 1] == str((videos_dir / "clip.mov").resolve())
    assert cmd[-1] == str((data_dir / "out.mp4").resolve())
    assert (cmd[cmd.index("-ss") + 1], cmd[cmd.index("-t") + 1]) == ("3", "4")
    # Input options that make the decoder export what codecview draws; they
    # must come before -i, otherwise the filter silently draws nothing.
    i = cmd.index("-i")
    assert cmd[cmd.index("-flags2") + 1] == "+export_mvs" and cmd.index("-flags2") < i
    assert cmd[cmd.index("-export_side_data") + 1] == "venc_params"
    assert cmd.index("-export_side_data") < i
    # Fixed filter: vectors + macroblock grid on the original frame, then
    # only a downscale to fit 1280x720 (no upscale, no qp=1)
    vf = cmd[cmd.index("-vf") + 1]
    assert vf == ffmpeg_worker.MOTION_VECTORS_FILTER
    assert vf.startswith("codecview=mv=pf+bf+bb:block=1,scale=")
    assert "min(iw,1280)" in vf and "min(ih,720)" in vf
    assert "qp=1" not in vf and "iw*2" not in vf
    assert cmd[cmd.index("-c:v") + 1] == "libx264"
    assert cmd[cmd.index("-preset") + 1] == "veryfast"
    assert cmd[cmd.index("-crf") + 1] == "23"
    assert cmd[cmd.index("-pix_fmt") + 1] == "yuv420p"
    assert fake.kwargs[0]["timeout"] == ffmpeg_worker.VIDEO_FFMPEG_TIMEOUT_S


@pytest.mark.parametrize("overrides", [
    {"duration": 11}, {"duration": 0}, {"duration": -1},
    {"start": -1}, {"start": 86_401}, {"start": "0"}, {"start": 1.5},
    {"output_file": "out.mkv"}, {"output_file": "../out.mp4"}, {"output_file": None},
    {"input_video": "../outside.mp4"}, {"input_video": "/etc/passwd"},
    {"input_video": "clip.txt"}, {"input_video": None},
])
def test_video_motion_vectors_rejects_bad_input(chroma_worker, overrides):
    """Every invalid parameter is a 400 and ffmpeg never runs."""
    base, fake, _, _ = chroma_worker
    assert _mv(base, **overrides).status_code == 400
    assert fake.commands == []


def test_video_motion_vectors_missing_input(chroma_worker):
    """A valid name that does not exist: 404 without echoing paths."""
    base, fake, _, _ = chroma_worker
    r = _mv(base, input_video="missing.mov")
    assert r.status_code == 404 and "/" not in r.json()["error"]
    assert fake.commands == []


def _avg_psnr(a, b):
    """Average PSNR (dB) of video b against video a, frame by frame (ffmpeg psnr filter)."""
    res = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(a), "-i", str(b),
         "-lavfi", "psnr", "-f", "null", "-"],
        capture_output=True, text=True, check=True, timeout=30)
    match = re.search(r"average:(\S+)", res.stderr)
    assert match, res.stderr
    return float(match.group(1))  # "inf" -> float("inf") for identical videos


@pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
                    reason="ffmpeg is only installed in the ffmpeg image")
def test_video_motion_vectors_real_ffmpeg(tmp_path, monkeypatch):
    """Panning 1 s clip -> /video/motion-vectors -> vectors and grid really drawn.

    Checking codec and size is not enough: without -flags2 +export_mvs the
    command runs fine but codecview draws nothing. So the output is compared
    with the source (PSNR) next to a control: the same x264 encode WITHOUT
    codecview. Re-encoding alone keeps the PSNR high; the drawn vectors and
    16x16 block lines must lower it clearly.
    """
    server, base, videos_dir, data_dir = _start_worker(tmp_path, monkeypatch)
    try:
        src = videos_dir / "pan.mp4"
        # A 320x240 window panning over a larger testsrc: real motion for
        # the decoder to export as motion vectors (P-frames).
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-f", "lavfi", "-i",
             "testsrc=duration=1:size=640x480:rate=25,crop=320:240:t*80:t*40",
             "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
             str(src)],
            check=True, timeout=30)
        r = _mv(base, input_video="pan.mp4", duration=1)
        assert r.status_code == 200 and r.json() == {"success": True}
        assert str(tmp_path) not in r.text
        out_files = list(data_dir.iterdir())
        assert len(out_files) == 1 and out_files[0].suffix == ".mp4"
        out = out_files[0]
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type,codec_name,width,height:format=duration",
             "-of", "json", str(out)],
            capture_output=True, text=True, check=True, timeout=30)
        info = json.loads(probe.stdout)
        assert info["streams"][0]["codec_type"] == "video"
        assert info["streams"][0]["codec_name"] == "h264"
        # Smaller than 1280x720: kept at the original size (no upscale)
        assert (info["streams"][0]["width"], info["streams"][0]["height"]) == (320, 240)
        assert 0.9 <= float(info["format"]["duration"]) <= 1.1

        # Control: same encoder settings as the worker, but no codecview
        control = tmp_path / "control.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
             "-pix_fmt", "yuv420p", str(control)],
            check=True, timeout=30)
        psnr_control = _avg_psnr(src, control)
        psnr_output = _avg_psnr(src, out)
        assert psnr_control > 35, psnr_control
        assert psnr_output < psnr_control - 10, (psnr_output, psnr_control)
    finally:
        server.shutdown()
        server.server_close()


# ============================================================
# /video/yuv-histogram (S2 Ex 8)
# ============================================================

FAKE_YUV_HIST_STDOUT = ""  # No stdout expected for video encoding


def _yuv_hist(base, **overrides):
    payload = {"input_video": "clip.mov", "output_file": "out.mp4", **overrides}
    payload = {k: v for k, v in payload.items() if v is not None}
    return requests.post(f"{base}/video/yuv-histogram", json=payload, timeout=5)


def test_video_yuv_histogram_builds_fixed_command(chroma_worker):
    """Fixed ffmpeg command with histogram filter; validates start/duration/output."""
    base, fake, videos_dir, data_dir = chroma_worker
    r = _yuv_hist(base, start=3, duration=4)
    assert r.status_code == 200 and r.json() == {"success": True}
    (cmd,) = fake.commands
    assert cmd[0] == "ffmpeg"
    assert cmd[cmd.index("-i") + 1] == str((videos_dir / "clip.mov").resolve())
    assert cmd[-1] == str((data_dir / "out.mp4").resolve())
    assert (cmd[cmd.index("-ss") + 1], cmd[cmd.index("-t") + 1]) == ("3", "4")
    # Check histogram filter is present
    vf_idx = cmd.index("-vf")
    vf = cmd[vf_idx + 1]
    assert "histogram" in vf
    assert "levels_mode=0" in vf
    assert "display_mode=2" in vf
    assert "components=7" in vf
    assert "scale=iw*2:ih*2" in vf
    assert cmd[cmd.index("-c:v") + 1] == "libx264"
    assert cmd[cmd.index("-preset") + 1] == "veryfast"
    assert cmd[cmd.index("-crf") + 1] == "23"
    assert cmd[cmd.index("-pix_fmt") + 1] == "yuv420p"
    assert fake.kwargs[0]["timeout"] == ffmpeg_worker.VIDEO_FFMPEG_TIMEOUT_S


@pytest.mark.parametrize("overrides", [
    {"duration": 11}, {"duration": 0}, {"duration": -1},
    {"start": -1}, {"start": 86_401}, {"start": "0"}, {"start": 1.5},
    {"output_file": "out.mkv"}, {"output_file": "../out.mp4"}, {"output_file": None},
    {"input_video": "../outside.mp4"}, {"input_video": "/etc/passwd"},
    {"input_video": "clip.txt"}, {"input_video": None},
])
def test_video_yuv_histogram_rejects_bad_input(chroma_worker, overrides):
    """Every invalid parameter is a 400 and ffmpeg never runs."""
    base, fake, _, _ = chroma_worker
    assert _yuv_hist(base, **overrides).status_code == 400
    assert fake.commands == []


def test_video_yuv_histogram_missing_input(chroma_worker):
    """A valid name that does not exist: 404 without echoing paths."""
    base, fake, _, _ = chroma_worker
    r = _yuv_hist(base, input_video="missing.mov")
    assert r.status_code == 404 and "/" not in r.json()["error"]
    assert fake.commands == []


@pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
                    reason="ffmpeg is only installed in the ffmpeg image")
def test_video_yuv_histogram_real_ffmpeg(tmp_path, monkeypatch):
    """1-second testsrc -> /video/yuv-histogram -> output with histogram filter."""
    server, base, videos_dir, data_dir = _start_worker(tmp_path, monkeypatch)
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=25",
             "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
             str(videos_dir / "testsrc.mp4")],
            check=True, timeout=30)
        r = _yuv_hist(base, input_video="testsrc.mp4", duration=1)
        assert r.status_code == 200 and r.json() == {"success": True}
        assert str(tmp_path) not in r.text
        # Verify output file exists and is valid
        out_files = list(data_dir.iterdir())
        assert len(out_files) == 1
        assert out_files[0].suffix == ".mp4"
        assert out_files[0].stat().st_size > 0
        # Probe the output to verify it's playable
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type,codec_name,width,height:format=duration",
             "-of", "json", str(out_files[0])],
            capture_output=True, text=True, check=True, timeout=30)
        info = json.loads(probe.stdout)
        assert info["streams"][0]["codec_type"] == "video"
        assert info["streams"][0]["codec_name"] == "h264"
        # The histogram filter outputs only the histogram, whatever the input
        # size: 256 levels wide, 3 stacked components x (200 + 12 scale) high
        assert info["streams"][0]["width"] == 256
        assert info["streams"][0]["height"] == 636
        assert 0.9 <= float(info["format"]["duration"]) <= 1.1
    finally:
        server.shutdown()
        server.server_close()


# ============================================================
# /video/gop (S2 Ex 9)
# ============================================================

FAKE_GOP_STDOUT = json.dumps({
    "frames": [
        {"pict_type": "I", "pkt_size": "15000"},
        {"pict_type": "B", "pkt_size": "3000"},
        {"pict_type": "B", "pkt_size": "2800"},
        {"pict_type": "P", "pkt_size": "8000"},
    ]
})

FAKE_GOP_ENCODE_STDOUT = json.dumps({
    "frames": [
        {"pict_type": "I", "pkt_size": "15000"},
        {"pict_type": "B", "pkt_size": "3000"},
        {"pict_type": "P", "pkt_size": "8000"},
    ]
})


def _gop(base, **overrides):
    payload = {"input_video": "clip.mov", **overrides}
    payload = {k: v for k, v in payload.items() if v is not None}
    return requests.post(f"{base}/video/gop", json=payload, timeout=5)


def _gop_encode(base, **overrides):
    payload = {"input_video": "clip.mov", "output_file": "out.mp4", **overrides}
    payload = {k: v for k, v in payload.items() if v is not None}
    return requests.post(f"{base}/video/gop-encode", json=payload, timeout=5)


def test_video_gop_fixed_command(chroma_worker):
    """Fixed ffprobe command with -show_frames; validates start/duration."""
    base, fake, videos_dir, _ = chroma_worker
    fake.probe_stdout = FAKE_GOP_STDOUT
    r = _gop(base, start=2, duration=3)
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["total_frames"] == 4
    assert body["counts"] == {"I": 1, "P": 1, "B": 2}
    assert body["gop_pattern_sample"] == "IBBP"
    assert len(body["frames"]) == 4
    assert body["frames"][0] == {"index": 0, "pict_type": "I", "size_bytes": 15000}
    (cmd,) = fake.commands
    assert cmd[0] == "ffprobe"
    # ffprobe command: last argument is the input path
    assert cmd[-1] == str((videos_dir / "clip.mov").resolve())
    assert "-show_entries" in cmd
    assert "frame=pict_type,pkt_size" in cmd[cmd.index("-show_entries") + 1]
    assert "-read_intervals" in cmd
    assert "2%+3" in cmd[cmd.index("-read_intervals") + 1]
    assert fake.kwargs[0]["timeout"] == ffmpeg_worker.VIDEO_PROBE_TIMEOUT_S


@pytest.mark.parametrize("overrides", [
    {"duration": 11}, {"duration": 0}, {"duration": -1},
    {"start": -1}, {"start": 86_401}, {"start": "0"}, {"start": 1.5},
    {"input_video": "../outside.mp4"}, {"input_video": "/etc/passwd"},
    {"input_video": "clip.txt"}, {"input_video": None},
])
def test_video_gop_rejects_bad_input(chroma_worker, overrides):
    """Every invalid parameter is a 400 and ffprobe never runs."""
    base, fake, _, _ = chroma_worker
    assert _gop(base, **overrides).status_code == 400
    assert fake.commands == []


def test_video_gop_missing_input(chroma_worker):
    """A valid name that does not exist: 404 without echoing paths."""
    base, fake, _, _ = chroma_worker
    r = _gop(base, input_video="missing.mov")
    assert r.status_code == 404 and "/" not in r.json()["error"]
    assert fake.commands == []


@pytest.mark.parametrize("stdout,expect_success", [
    ("", False),
    ("not json", False),
    ("[]", False),
    ("null", False),
    (json.dumps({"frames": "x"}), False),
    (json.dumps({"frames": [{"pict_type": "X"}]}), True),  # invalid pict_type skipped, empty result
])
def test_video_gop_bad_output_is_generic_failure(chroma_worker, stdout, expect_success):
    """Unusable ffprobe output: generic failure, nothing of it echoed."""
    base, fake, _, _ = chroma_worker
    fake.probe_stdout = stdout
    result = _gop(base).json()
    if expect_success:
        assert result["success"] is True
        assert result["total_frames"] == 0
        assert result["frames"] == []
    else:
        assert result == {"success": False, "error": "FFmpeg operation failed"}


def test_video_gop_encode_fixed_command(chroma_worker):
    """Fixed ffmpeg command with -g and -bf; then ffprobe to analyze result."""
    base, fake, videos_dir, data_dir = chroma_worker
    fake.probe_stdout = FAKE_GOP_ENCODE_STDOUT
    r = _gop_encode(base, start=1, duration=3, g=12, bf=2)
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["total_frames"] == 3
    assert body["counts"] == {"I": 1, "P": 1, "B": 1}
    assert body["avg_size_I"] == 15000.0
    assert body["avg_size_P"] == 8000.0
    assert body["avg_size_B"] == 3000.0
    assert body["total_size_bytes"] >= 0
    # First command is ffmpeg encode
    encode_cmd = fake.commands[0]
    assert encode_cmd[0] == "ffmpeg"
    assert "-g" in encode_cmd and encode_cmd[encode_cmd.index("-g") + 1] == "12"
    assert "-bf" in encode_cmd and encode_cmd[encode_cmd.index("-bf") + 1] == "2"
    assert "-c:v" in encode_cmd and encode_cmd[encode_cmd.index("-c:v") + 1] == "libx264"
    # Second command is ffprobe analysis
    probe_cmd = fake.commands[1]
    assert probe_cmd[0] == "ffprobe"
    assert "-show_entries" in probe_cmd
    assert "frame=pict_type,pkt_size" in probe_cmd[probe_cmd.index("-show_entries") + 1]
    assert fake.kwargs[0]["timeout"] == ffmpeg_worker.VIDEO_FFMPEG_TIMEOUT_S
    assert fake.kwargs[1]["timeout"] == ffmpeg_worker.VIDEO_PROBE_TIMEOUT_S


@pytest.mark.parametrize("overrides", [
    {"g": 0}, {"g": 301}, {"g": "12"},
    {"bf": -1}, {"bf": 17}, {"bf": "2"},
    {"duration": 11}, {"duration": 0}, {"duration": -1},
    {"start": -1}, {"start": 86_401}, {"start": "0"}, {"start": 1.5},
    {"output_file": "out.mkv"}, {"output_file": "../out.mp4"}, {"output_file": None},
    {"input_video": "../outside.mp4"}, {"input_video": "/etc/passwd"},
    {"input_video": "clip.txt"}, {"input_video": None},
])
def test_video_gop_encode_rejects_bad_input(chroma_worker, overrides):
    """Every invalid parameter is a 400 and ffmpeg never runs."""
    base, fake, _, _ = chroma_worker
    assert _gop_encode(base, **overrides).status_code == 400
    assert fake.commands == []


def test_video_gop_encode_missing_input(chroma_worker):
    """A valid name that does not exist: 404 without echoing paths."""
    base, fake, _, _ = chroma_worker
    r = _gop_encode(base, input_video="missing.mov", g=12, bf=2)
    assert r.status_code == 404 and "/" not in r.json()["error"]
    assert fake.commands == []


@pytest.mark.parametrize("encode_returncode,probe_returncode,encode_stdout,probe_stdout", [
    (1, 0, "", FAKE_GOP_ENCODE_STDOUT),      # ffmpeg fails
    (0, 1, FAKE_GOP_ENCODE_STDOUT, ""),      # ffprobe fails
    (0, 0, FAKE_GOP_ENCODE_STDOUT, "not json"),
    (0, 0, FAKE_GOP_ENCODE_STDOUT, json.dumps({"frames": "x"})),
])
def test_video_gop_encode_bad_output_is_generic_failure(tmp_path, monkeypatch, encode_returncode, probe_returncode, encode_stdout, probe_stdout):
    """Unusable ffmpeg/ffprobe output: generic failure."""
    class FakeBoth:
        def __init__(self, encode_returncode, probe_returncode, encode_stdout, probe_stdout):
            self.encode_returncode = encode_returncode
            self.probe_returncode = probe_returncode
            self.encode_stdout = encode_stdout
            self.probe_stdout = probe_stdout
            self.commands = []
            self.kwargs = []

        def __call__(self, cmd, **kwargs):
            self.commands.append(list(cmd))
            self.kwargs.append(kwargs)
            if cmd[0] == "ffmpeg":
                return subprocess.CompletedProcess(cmd, self.encode_returncode, stdout=self.encode_stdout, stderr="")
            return subprocess.CompletedProcess(cmd, self.probe_returncode, stdout=self.probe_stdout, stderr="")

    fake = FakeBoth(encode_returncode, probe_returncode, encode_stdout, probe_stdout)
    monkeypatch.setattr(ffmpeg_worker.subprocess, "run", fake)
    server, base, videos_dir, data_dir = _start_worker(tmp_path, monkeypatch)
    try:
        (videos_dir / "clip.mov").write_bytes(b"fake video")
        r = _gop_encode(base, start=0, duration=3, g=12, bf=2)
        assert r.json() == {"success": False, "error": "FFmpeg operation failed"}
    finally:
        server.shutdown()
        server.server_close()


# ============================================================
# /video/audio-tracks (S2 Ex 10)
# ============================================================

FAKE_AUDIO_TRACKS_STDOUT = json.dumps({
    "streams": [
        {"index": 1, "codec_name": "aac", "sample_rate": "48000", "channels": "1", "channel_layout": "mono", "bit_rate": "96000"},
        {"index": 2, "codec_name": "mp3", "sample_rate": "48000", "channels": "2", "channel_layout": "stereo", "bit_rate": "96000"},
        {"index": 3, "codec_name": "ac3", "sample_rate": "48000", "channels": "6", "channel_layout": "5.1", "bit_rate": "384000"},
    ]
})

FAKE_AUDIO_TRACKS_EMPTY_STDOUT = json.dumps({"streams": []})


def _audio_tracks(base, **overrides):
    payload = {"input_video": "clip.mov", **overrides}
    payload = {k: v for k, v in payload.items() if v is not None}
    return requests.post(f"{base}/video/audio-tracks", json=payload, timeout=5)


def test_video_audio_tracks_fixed_command(chroma_worker):
    """Fixed ffprobe command with -select_streams a; validates input_video."""
    base, fake, videos_dir, _ = chroma_worker
    fake.probe_stdout = FAKE_AUDIO_TRACKS_STDOUT
    r = _audio_tracks(base)
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["audio_track_count"] == 3
    assert len(body["audio_tracks"]) == 3
    assert body["audio_tracks"][0] == {"index": 1, "codec": "aac", "sample_rate_hz": 48000, "channels": 1, "channel_layout": "mono", "bit_rate_kbps": 96.0}
    assert body["audio_tracks"][1] == {"index": 2, "codec": "mp3", "sample_rate_hz": 48000, "channels": 2, "channel_layout": "stereo", "bit_rate_kbps": 96.0}
    assert body["audio_tracks"][2] == {"index": 3, "codec": "ac3", "sample_rate_hz": 48000, "channels": 6, "channel_layout": "5.1", "bit_rate_kbps": 384.0}
    (cmd,) = fake.commands
    assert cmd[0] == "ffprobe"
    # ffprobe command: last argument is the input path (no -i flag)
    assert cmd[-1] == str((videos_dir / "clip.mov").resolve())
    assert "-select_streams" in cmd and cmd[cmd.index("-select_streams") + 1] == "a"
    assert "-show_entries" in cmd
    assert "stream=index,codec_name,sample_rate,channels,channel_layout,bit_rate" in cmd[cmd.index("-show_entries") + 1]
    assert fake.kwargs[0]["timeout"] == ffmpeg_worker.VIDEO_PROBE_TIMEOUT_S


@pytest.mark.parametrize("overrides", [
    {"input_video": None}, {"input_video": "../outside.mp4"},
    {"input_video": "/etc/passwd"}, {"input_video": "clip.txt"},
    {"input_video": ["clip.mov"]},
])
def test_video_audio_tracks_rejects_bad_input(chroma_worker, overrides):
    """Every invalid parameter is a 400 and ffprobe never runs."""
    base, fake, _, _ = chroma_worker
    assert _audio_tracks(base, **overrides).status_code == 400
    assert fake.commands == []


def test_video_audio_tracks_missing_input(chroma_worker):
    """A valid name that does not exist: 404 without echoing paths."""
    base, fake, _, _ = chroma_worker
    r = _audio_tracks(base, input_video="missing.mov")
    assert r.status_code == 404 and "/" not in r.json()["error"]
    assert fake.commands == []


@pytest.mark.parametrize("stdout,expect_success", [
    ("", False),
    ("not json", False),
    ("[]", False),
    ("null", False),
    (json.dumps({"streams": "x"}), False),
    (json.dumps({"streams": [{"codec_name": "aac"}]}), True),  # missing index, skipped gracefully
])
def test_video_audio_tracks_bad_output_is_generic_failure(chroma_worker, stdout, expect_success):
    """Unusable ffprobe output: generic failure, nothing of it echoed."""
    base, fake, _, _ = chroma_worker
    fake.probe_stdout = stdout
    result = _audio_tracks(base).json()
    if expect_success:
        assert result["success"] is True
        assert result["audio_track_count"] == 0
        assert result["audio_tracks"] == []
    else:
        assert result == {"success": False, "error": "FFmpeg operation failed"}




@pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
                    reason="ffmpeg is only installed in the ffmpeg image")
def test_video_audio_tracks_real_ffprobe(tmp_path, monkeypatch):
    """1-second testsrc + tone -> /video/audio-tracks -> 1 audio track."""
    server, base, videos_dir, _ = _start_worker(tmp_path, monkeypatch)
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=25",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=1:sample_rate=44100",
             "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-shortest", str(videos_dir / "testsrc.mp4")],
            check=True, timeout=30)
        r = _audio_tracks(base, input_video="testsrc.mp4")
        assert r.status_code == 200 and r.json()["success"]
        assert str(tmp_path) not in r.text
        body = r.json()
        assert body["audio_track_count"] == 1
        assert len(body["audio_tracks"]) == 1
        assert body["audio_tracks"][0]["index"] == 1
        assert body["audio_tracks"][0]["codec"] == "aac"
        assert body["audio_tracks"][0]["sample_rate_hz"] == 44100
        assert body["audio_tracks"][0]["channels"] == 1
    finally:
        server.shutdown()
        server.server_close()


# ============================================================
# /video/bbb-container (S2 Ex 5)
# ============================================================

def _source_probe(duration="30.000000", audio=True):
    """What the worker's ffprobe of the source (duration + stream types) prints."""
    streams = [{"codec_type": "video"}] + ([{"codec_type": "audio"}] if audio else [])
    return json.dumps({"streams": streams, "format": {"duration": duration}})


@pytest.fixture
def bbb_worker(tmp_path, monkeypatch):
    """Like `worker`, but ffprobe answers with a 30 s source that has audio."""
    fake = FakeFFmpegWithProbe(_source_probe())
    monkeypatch.setattr(ffmpeg_worker.subprocess, "run", fake)
    server, base, videos_dir, data_dir = _start_worker(tmp_path, monkeypatch)
    (videos_dir / "clip.mov").write_bytes(b"fake video")
    (tmp_path / "outside.mp4").write_bytes(b"outside /videos")
    yield base, fake, videos_dir, data_dir
    server.shutdown()
    server.server_close()


def _bbb(base, **overrides):
    payload = {"input_video": "clip.mov", "output_file": "out.mp4", **overrides}
    payload = {k: v for k, v in payload.items() if v is not None}
    return requests.post(f"{base}/video/bbb-container", json=payload, timeout=5)


def _arg(cmd, flag):
    return cmd[cmd.index(flag) + 1]


def test_bbb_container_builds_fixed_commands(bbb_worker):
    """probe, cut, 3 audio exports, mux: fixed commands, unique temp files."""
    base, fake, videos_dir, data_dir = bbb_worker
    r = _bbb(base, start=10)
    assert r.status_code == 200 and r.json() == {"success": True}
    probe, cut, aac, mp3, ac3, mux = fake.commands
    source = str((videos_dir / "clip.mov").resolve())

    assert probe[0] == "ffprobe" and probe[-1] == source

    # a) cut: 20 s from start, x264 veryfast, no audio
    for cmd in (cut, aac, mp3, ac3):
        assert cmd[0] == "ffmpeg" and _arg(cmd, "-i") == source
        assert (_arg(cmd, "-ss"), _arg(cmd, "-t")) == ("10", "20")
        assert _arg(cmd, "-protocol_whitelist") == "file"
        assert _arg(cmd, "-fs") == str(ffmpeg_worker.VIDEO_MAX_OUTPUT_BYTES)
        assert "-frames:v" not in cmd
    assert (_arg(cut, "-map"), _arg(cut, "-c:v"), _arg(cut, "-preset")) == \
        ("0:v:0", "libx264", "veryfast")
    assert "-an" in cut
    assert fake.kwargs[1]["timeout"] == ffmpeg_worker.VIDEO_FFMPEG_TIMEOUT_S

    # b) audio exports
    assert (_arg(aac, "-c:a"), _arg(aac, "-ac"), _arg(aac, "-b:a")) == ("aac", "1", "96k")
    assert (_arg(mp3, "-c:a"), _arg(mp3, "-ac"), _arg(mp3, "-b:a")) == \
        ("libmp3lame", "2", "96k")
    assert _arg(ac3, "-c:a") == "ac3" and "-ac" not in ac3
    for cmd in (aac, mp3, ac3):
        assert _arg(cmd, "-map") == "0:a:0" and "-vn" in cmd

    # c) mux: the 4 temp files in, stream copy, titles, one default track
    temps = [cut[-1], aac[-1], mp3[-1], ac3[-1]]
    assert [mux[i + 1] for i, a in enumerate(mux) if a == "-i"] == temps
    assert len(set(temps)) == 4
    assert all(t.startswith(str(data_dir.resolve())) and "bbb_" in t for t in temps)
    assert [t.rsplit(".", 1)[1] for t in temps] == ["mp4", "m4a", "mp3", "ac3"]
    assert [mux[i + 1] for i, a in enumerate(mux) if a == "-map"] == \
        ["0:v:0", "1:a:0", "2:a:0", "3:a:0"]
    assert _arg(mux, "-c") == "copy" and "-c:a" not in mux and "-c:v" not in mux
    assert [_arg(mux, f"-metadata:s:a:{i}") for i in range(3)] == \
        ["handler_name=AAC mono", "handler_name=MP3 stereo 96k", "handler_name=AC3"]
    assert [_arg(mux, f"-disposition:a:{i}") for i in range(3)] == ["default", "0", "0"]
    assert _arg(mux, "-movflags") == "+faststart"
    assert mux[-1] == str((data_dir / "out.mp4").resolve())


def test_bbb_container_default_start(bbb_worker):
    """start defaults to 0; start + 20 == duration is still accepted."""
    base, fake, _, _ = bbb_worker
    assert _bbb(base).status_code == 200
    assert _arg(fake.commands[1], "-ss") == "0"
    fake.commands.clear()
    assert _bbb(base, start=10).status_code == 200


@pytest.mark.parametrize("overrides", [
    {"start": -1}, {"start": 86_401}, {"start": "0"}, {"start": True}, {"start": 1.5},
    {"output_file": "out.mkv"}, {"output_file": "../out.mp4"}, {"output_file": None},
    {"input_video": "../outside.mp4"}, {"input_video": "/etc/passwd"},
    {"input_video": "clip.txt"}, {"input_video": None},
])
def test_bbb_container_rejects_bad_input(bbb_worker, overrides):
    """Every invalid parameter is a 400 and neither ffprobe nor ffmpeg runs."""
    base, fake, _, _ = bbb_worker
    assert _bbb(base, **overrides).status_code == 400
    assert fake.commands == []


def test_bbb_container_missing_input(bbb_worker):
    base, fake, _, _ = bbb_worker
    assert _bbb(base, input_video="missing.mov").status_code == 404
    assert fake.commands == []


@pytest.mark.parametrize("probe_stdout,status", [
    (_source_probe("30.0"), 400),              # start 11 + 20 > 30
    (_source_probe("60.0", audio=False), 400),  # no audio stream
    ("not json", 200),                          # unreadable probe: generic failure
    (json.dumps({"format": {}}), 200),
])
def test_bbb_container_checks_source(tmp_path, monkeypatch, probe_stdout, status):
    """Out-of-range start, no audio or a bad probe: only ffprobe ran."""
    fake = FakeFFmpegWithProbe(probe_stdout)
    monkeypatch.setattr(ffmpeg_worker.subprocess, "run", fake)
    server, base, videos_dir, _ = _start_worker(tmp_path, monkeypatch)
    try:
        (videos_dir / "clip.mov").write_bytes(b"fake video")
        r = _bbb(base, start=11)
        assert r.status_code == status and r.json()["success"] is False
        assert [c[0] for c in fake.commands] == ["ffprobe"]
    finally:
        server.shutdown()
        server.server_close()


def test_bbb_container_step_failure_stops_and_cleans_up(tmp_path, monkeypatch):
    """A failing audio export: no mux, temp files deleted, generic error."""
    class FailingMp3(FakeFFmpegWithProbe):
        def __call__(self, cmd, **kwargs):
            result = super().__call__(cmd, **kwargs)
            if cmd[0] == "ffmpeg":
                open(cmd[-1], "wb").close()      # the step "writes" its output
            if "libmp3lame" in cmd:
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom /x")
            return result

    fake = FailingMp3(_source_probe())
    monkeypatch.setattr(ffmpeg_worker.subprocess, "run", fake)
    server, base, videos_dir, data_dir = _start_worker(tmp_path, monkeypatch)
    try:
        (videos_dir / "clip.mov").write_bytes(b"fake video")
        r = _bbb(base)
        assert r.json() == {"success": False, "error": "FFmpeg operation failed"}
        assert len(fake.commands) == 4            # probe, cut, aac, mp3 (failed)
        assert list(data_dir.iterdir()) == []     # every temp file removed
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
                    reason="ffmpeg is only installed in the ffmpeg image")
def test_bbb_container_real_ffmpeg(tmp_path, monkeypatch):
    """2-second testsrc + stereo tone -> /video/bbb-container -> exactly 4 streams.

    The cut length is lowered to 1 s for the 2-second clip (the real one is
    20 s); the commands are otherwise the same as for Big Buck Bunny.
    """
    monkeypatch.setattr(ffmpeg_worker, "BBB_CUT_S", 1)
    server, base, videos_dir, data_dir = _start_worker(tmp_path, monkeypatch)
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-f", "lavfi", "-i", "testsrc=duration=2:size=160x120:rate=25",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=2:sample_rate=48000",
             "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-ac", "2", "-shortest", str(videos_dir / "testsrc.mp4")],
            check=True, timeout=30)
        r = _bbb(base, input_video="testsrc.mp4", start=1)
        assert r.status_code == 200 and r.json() == {"success": True}
        # only the output is left in the shared dir
        assert [p.name for p in data_dir.iterdir()] == ["out.mp4"]

        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type,codec_name,channels:stream_tags=handler_name"
             ":stream_disposition=default:format=duration",
             "-of", "json", str(data_dir / "out.mp4")],
            capture_output=True, text=True, check=True, timeout=30)
        info = json.loads(probe.stdout)
        streams = info["streams"]
        assert len(streams) == 4
        assert [s["codec_type"] for s in streams] == ["video", "audio", "audio", "audio"]
        assert streams[0]["codec_name"] == "h264"
        assert [(s["codec_name"], s["channels"]) for s in streams[1:]] == \
            [("aac", 1), ("mp3", 2), ("ac3", 2)]
        assert [s["tags"]["handler_name"] for s in streams[1:]] == \
            ["AAC mono", "MP3 stereo 96k", "AC3"]
        assert [s["disposition"]["default"] for s in streams[1:]] == [1, 0, 0]
        assert 0.9 <= float(info["format"]["duration"]) <= 1.2
    finally:
        server.shutdown()
        server.server_close()
