"""API endpoint tests using FastAPI TestClient.

Covers all endpoints: health, color, image/resize, image/chroma, jpeg/encode, battle.
"""
import io
import json
import numpy as np
from unittest.mock import patch, MagicMock
from PIL import Image
import pytest
from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)

# Patch target: where get_ffmpeg_client is USED (in battle router)
BATTLE_CLIENT_PATCH = "app.routers.battle.get_ffmpeg_client"


# ============================================================
# Fixtures
# ============================================================

@pytest.fixture
def test_image():
    """Create a small test image as bytes."""
    img = Image.fromarray(np.random.randint(0, 256, (64, 64, 3), dtype=np.uint8))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf.getvalue()


@pytest.fixture
def test_image_file(test_image):
    """Create a test image file tuple for multipart upload."""
    return ("test.png", io.BytesIO(test_image), "image/png")


# ============================================================
# GET /health
# ============================================================

def test_health_endpoint():
    """Test health check endpoint returns OK."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


# ============================================================
# GET / (root)
# ============================================================

def test_root_endpoint():
    """Test root endpoint returns API info."""
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["message"] == "JPEG as a Service - Practice 1"
    assert "endpoints" in data
    assert "color" in data["endpoints"]
    assert "resize" in data["endpoints"]
    assert "chroma" in data["endpoints"]
    assert "jpeg_encode" in data["endpoints"]
    assert "battle" in data["endpoints"]


# ============================================================
# POST /color/rgb-to-yuv
# ============================================================

def test_color_rgb_to_yuv_single_pixel():
    """Test RGB to YUV conversion with single pixel."""
    response = client.post(
        "/color/rgb-to-yuv",
        json={"pixels": [{"r": 255, "g": 128, "b": 0}]}
    )
    assert response.status_code == 200
    data = response.json()
    assert "pixels" in data
    assert len(data["pixels"]) == 1
    pixel = data["pixels"][0]
    assert "y" in pixel and "u" in pixel and "v" in pixel
    assert 0 <= pixel["y"] <= 255
    assert 0 <= pixel["u"] <= 255
    assert 0 <= pixel["v"] <= 255


def test_color_rgb_to_yuv_multiple_pixels():
    """Test RGB to YUV conversion with multiple pixels."""
    response = client.post(
        "/color/rgb-to-yuv",
        json={"pixels": [
            {"r": 255, "g": 0, "b": 0},
            {"r": 0, "g": 255, "b": 0},
            {"r": 0, "g": 0, "b": 255}
        ]}
    )
    assert response.status_code == 200
    data = response.json()
    assert len(data["pixels"]) == 3


def test_color_rgb_to_yuv_invalid_red():
    """Test RGB to YUV with invalid red value (>255)."""
    response = client.post(
        "/color/rgb-to-yuv",
        json={"pixels": [{"r": 256, "g": 128, "b": 0}]}
    )
    assert response.status_code == 422  # Validation error


def test_color_rgb_to_yuv_invalid_green():
    """Test RGB to YUV with invalid green value (<0)."""
    response = client.post(
        "/color/rgb-to-yuv",
        json={"pixels": [{"r": 100, "g": -1, "b": 0}]}
    )
    assert response.status_code == 422


def test_color_rgb_to_yuv_invalid_blue():
    """Test RGB to YUV with invalid blue value (>255)."""
    response = client.post(
        "/color/rgb-to-yuv",
        json={"pixels": [{"r": 100, "g": 100, "b": 300}]}
    )
    assert response.status_code == 422


def test_color_rgb_to_yuv_missing_field():
    """Test RGB to YUV with missing field."""
    response = client.post(
        "/color/rgb-to-yuv",
        json={"pixels": [{"r": 100, "g": 100}]}  # missing 'b'
    )
    assert response.status_code == 422


# ============================================================
# POST /image/resize
# ============================================================

def test_image_resize_valid(test_image_file):
    """Test image resize with valid input."""
    response = client.post(
        "/image/resize",
        files={"file": test_image_file},
        params={"scale": 2}
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    # Verify it's a valid image
    img = Image.open(io.BytesIO(response.content))
    assert img.size == (32, 32)  # 64/2 = 32


def test_image_resize_scale_1(test_image_file):
    """Test image resize with scale=1 (no change)."""
    response = client.post(
        "/image/resize",
        files={"file": test_image_file},
        params={"scale": 1}
    )
    assert response.status_code == 200
    img = Image.open(io.BytesIO(response.content))
    assert img.size == (64, 64)


def test_image_resize_invalid_scale_zero(test_image_file):
    """Test image resize with invalid scale=0."""
    response = client.post(
        "/image/resize",
        files={"file": test_image_file},
        params={"scale": 0}
    )
    assert response.status_code == 422  # Validation error (ge=1)


def test_image_resize_invalid_scale_negative(test_image_file):
    """Test image resize with negative scale."""
    response = client.post(
        "/image/resize",
        files={"file": test_image_file},
        params={"scale": -1}
    )
    assert response.status_code == 422


def test_image_resize_missing_file():
    """Test image resize without file."""
    response = client.post(
        "/image/resize",
        params={"scale": 2}
    )
    assert response.status_code == 422


def test_image_resize_invalid_file():
    """Test image resize with non-image file."""
    response = client.post(
        "/image/resize",
        files={"file": ("test.txt", io.BytesIO(b"not an image"), "text/plain")},
        params={"scale": 2}
    )
    assert response.status_code == 400


def test_image_resize_scale_too_large(test_image_file):
    """Test image resize with scale larger than image dimensions."""
    response = client.post(
        "/image/resize",
        files={"file": test_image_file},
        params={"scale": 100}  # 64/100 = 0
    )
    assert response.status_code == 400


# ============================================================
# POST /image/chroma
# ============================================================

@pytest.mark.parametrize("subsampling", ["4:4:4", "4:2:2", "4:2:0"])
def test_image_chroma_valid_modes(test_image_file, subsampling):
    """Test chroma subsampling with all valid modes."""
    response = client.post(
        "/image/chroma",
        files={"file": test_image_file},
        params={"subsampling": subsampling}
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    img = Image.open(io.BytesIO(response.content))
    assert img.size == (64, 64)


def test_image_chroma_default_mode(test_image_file):
    """Test chroma subsampling with default mode (4:2:0)."""
    response = client.post(
        "/image/chroma",
        files={"file": test_image_file}
    )
    assert response.status_code == 200
    img = Image.open(io.BytesIO(response.content))
    assert img.size == (64, 64)


def test_image_chroma_invalid_mode(test_image_file):
    """Test chroma subsampling with invalid mode."""
    response = client.post(
        "/image/chroma",
        files={"file": test_image_file},
        params={"subsampling": "4:1:1"}
    )
    assert response.status_code == 422


def test_image_chroma_missing_file():
    """Test chroma subsampling without file."""
    response = client.post(
        "/image/chroma",
        params={"subsampling": "4:2:0"}
    )
    assert response.status_code == 422


def test_image_chroma_invalid_file():
    """Test chroma subsampling with non-image file."""
    response = client.post(
        "/image/chroma",
        files={"file": ("test.txt", io.BytesIO(b"not an image"), "text/plain")},
        params={"subsampling": "4:2:0"}
    )
    assert response.status_code == 400


# ============================================================
# POST /jpeg/encode
# ============================================================

def test_jpeg_encode_valid(test_image_file):
    """Test JPEG encoding with valid input."""
    response = client.post(
        "/jpeg/encode",
        files={"file": test_image_file},
        params={"quality_factor": 50}
    )
    assert response.status_code == 200
    data = response.json()
    assert "size_rle_pairs" in data
    assert "estimated_bytes" in data
    assert "psnr" in data
    assert "quality_factor" in data
    assert data["quality_factor"] == 50
    assert isinstance(data["psnr"], float)
    assert data["size_rle_pairs"] > 0
    assert data["estimated_bytes"] == data["size_rle_pairs"] * 2


def test_jpeg_encode_default_quality(test_image_file):
    """Test JPEG encoding with default quality factor."""
    response = client.post(
        "/jpeg/encode",
        files={"file": test_image_file}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["quality_factor"] == 50


@pytest.mark.parametrize("qf", [1, 10, 50, 90, 100])
def test_jpeg_encode_various_quality(test_image_file, qf):
    """Test JPEG encoding with various quality factors."""
    response = client.post(
        "/jpeg/encode",
        files={"file": test_image_file},
        params={"quality_factor": qf}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["quality_factor"] == qf


def test_jpeg_encode_invalid_quality_zero(test_image_file):
    """Test JPEG encoding with quality_factor=0."""
    response = client.post(
        "/jpeg/encode",
        files={"file": test_image_file},
        params={"quality_factor": 0}
    )
    assert response.status_code == 422


def test_jpeg_encode_invalid_quality_101(test_image_file):
    """Test JPEG encoding with quality_factor=101."""
    response = client.post(
        "/jpeg/encode",
        files={"file": test_image_file},
        params={"quality_factor": 101}
    )
    assert response.status_code == 422


def test_jpeg_encode_missing_file():
    """Test JPEG encoding without file."""
    response = client.post(
        "/jpeg/encode",
        params={"quality_factor": 50}
    )
    assert response.status_code == 422


def test_jpeg_encode_invalid_file():
    """Test JPEG encoding with non-image file."""
    response = client.post(
        "/jpeg/encode",
        files={"file": ("test.txt", io.BytesIO(b"not an image"), "text/plain")},
        params={"quality_factor": 50}
    )
    assert response.status_code == 400


# ============================================================
# POST /battle
# ============================================================

def test_battle_without_ffmpeg_service(test_image_file, monkeypatch):
    """Test battle endpoint returns 503 when FFmpeg service unavailable.

    Uses monkeypatch to unset FFMPEG_SERVICE_URL even if set by Docker Compose.
    """
    # Explicitly unset the env var to simulate FFmpeg service being unavailable
    monkeypatch.delenv("FFMPEG_SERVICE_URL", raising=False)
    # Also need to clear the cached client so it picks up the new env
    import services.ffmpeg_client as ffmpeg_client_module
    ffmpeg_client_module._client = None

    response = client.post(
        "/battle",
        files={"file": test_image_file},
        params={"target_size_bytes": 5000}
    )
    assert response.status_code == 503
    data = response.json()
    assert "detail" in data
    assert "FFmpeg service not available" in data["detail"]


def test_battle_missing_file():
    """Test battle endpoint without file."""
    response = client.post(
        "/battle",
        params={"target_size_bytes": 5000}
    )
    assert response.status_code == 422


def test_battle_invalid_target_size(test_image_file):
    """Test battle endpoint with invalid target_size_bytes."""
    response = client.post(
        "/battle",
        files={"file": test_image_file},
        params={"target_size_bytes": 0}
    )
    assert response.status_code == 422

    response = client.post(
        "/battle",
        files={"file": test_image_file},
        params={"target_size_bytes": -100}
    )
    assert response.status_code == 422


def test_battle_invalid_file():
    """Test battle endpoint with non-image file."""
    response = client.post(
        "/battle",
        files={"file": ("test.txt", io.BytesIO(b"not an image"), "text/plain")},
        params={"target_size_bytes": 5000}
    )
    assert response.status_code == 400


@patch(BATTLE_CLIENT_PATCH)
def test_battle_success(mock_get_client, test_image_file):
    """Test battle endpoint with mocked successful FFmpeg client."""
    # Create mock client
    mock_client = MagicMock()
    mock_client.is_available.return_value = True
    mock_client.battle.return_value = {
        "target_size_bytes": 5000,
        "jpeg": {
            "size_bytes": 4800,
            "psnr": 30.5,
            "ssim": 0.92,
            "quality_param": 15
        },
        "jpeg2000": {
            "size_bytes": 5100,
            "psnr": 32.1,
            "ssim": 0.95,
            "quality_param": 8
        },
        "winner": "jpeg2000"
    }
    mock_get_client.return_value = mock_client

    response = client.post(
        "/battle",
        files={"file": test_image_file},
        params={"target_size_bytes": 5000}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["target_size_bytes"] == 5000
    assert "jpeg" in data
    assert "jpeg2000" in data
    assert data["winner"] in ("jpeg", "jpeg2000")
    assert data["jpeg"]["size_bytes"] == 4800
    assert data["jpeg2000"]["size_bytes"] == 5100
    assert data["winner"] == "jpeg2000"


@patch(BATTLE_CLIENT_PATCH)
def test_battle_jpeg_wins(mock_get_client, test_image_file):
    """Test battle endpoint when JPEG wins."""
    mock_client = MagicMock()
    mock_client.is_available.return_value = True
    mock_client.battle.return_value = {
        "target_size_bytes": 5000,
        "jpeg": {
            "size_bytes": 4800,
            "psnr": 35.0,
            "ssim": 0.98,
            "quality_param": 10
        },
        "jpeg2000": {
            "size_bytes": 5100,
            "psnr": 30.0,
            "ssim": 0.90,
            "quality_param": 8
        },
        "winner": "jpeg"
    }
    mock_get_client.return_value = mock_client

    response = client.post(
        "/battle",
        files={"file": test_image_file},
        params={"target_size_bytes": 5000}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["winner"] == "jpeg"


@patch(BATTLE_CLIENT_PATCH)
def test_battle_ffmpeg_error(mock_get_client, test_image_file):
    """Test battle endpoint when FFmpeg client raises RuntimeError."""
    mock_client = MagicMock()
    mock_client.is_available.return_value = True
    mock_client.battle.side_effect = RuntimeError("FFmpeg failed")
    mock_get_client.return_value = mock_client

    response = client.post(
        "/battle",
        files={"file": test_image_file},
        params={"target_size_bytes": 5000}
    )
    assert response.status_code == 500
    data = response.json()
    assert "detail" in data
    assert "FFmpeg failed" in data["detail"]


# ============================================================
# Integration: Full pipeline test
# ============================================================

def test_full_pipeline_color_to_jpeg(test_image_file):
    """Test color conversion -> resize -> chroma -> jpeg encode pipeline."""
    # 1. Color conversion
    color_resp = client.post(
        "/color/rgb-to-yuv",
        json={"pixels": [{"r": 255, "g": 128, "b": 0}]}
    )
    assert color_resp.status_code == 200

    # 2. Resize
    resize_resp = client.post(
        "/image/resize",
        files={"file": test_image_file},
        params={"scale": 2}
    )
    assert resize_resp.status_code == 200

    # 3. Chroma
    chroma_resp = client.post(
        "/image/chroma",
        files={"file": test_image_file},
        params={"subsampling": "4:2:0"}
    )
    assert chroma_resp.status_code == 200

    # 4. JPEG encode
    jpeg_resp = client.post(
        "/jpeg/encode",
        files={"file": test_image_file},
        params={"quality_factor": 50}
    )
    assert jpeg_resp.status_code == 200


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

# ============================================================
# GET /version
# ============================================================

VERSION_CLIENT_PATCH = "app.routers.version.get_ffmpeg_client"


@patch(VERSION_CLIENT_PATCH)
def test_version_success(mock_get_client):
    """API version comes from the app, FFmpeg version from the worker."""
    mock_get_client.return_value.ffmpeg_version.return_value = "5.1.6-0+deb12u1"
    response = client.get("/version")
    assert response.status_code == 200
    assert response.json() == {"api_version": app.version,
                               "ffmpeg_version": "5.1.6-0+deb12u1"}


@patch(VERSION_CLIENT_PATCH)
def test_version_worker_failure_is_generic_503(mock_get_client):
    """Worker failure: 503 with a fixed message, no internal details."""
    mock_get_client.return_value.ffmpeg_version.side_effect = RuntimeError(
        "FFmpeg worker /version unreachable: http://ffmpeg:8080 /data")
    response = client.get("/version")
    assert response.status_code == 503
    assert response.json() == {"detail": "FFmpeg service not available"}


def test_version_post_not_allowed():
    """Only GET is offered."""
    assert client.post("/version").status_code == 405


def test_ffmpeg_client_version_without_service_url(monkeypatch, tmp_path):
    """No FFMPEG_SERVICE_URL: the client raises instead of calling anything."""
    from services.ffmpeg_client import FFmpegClient
    monkeypatch.delenv("FFMPEG_SERVICE_URL", raising=False)
    with pytest.raises(RuntimeError):
        FFmpegClient(shared_data_dir=str(tmp_path)).ffmpeg_version()


# ============================================================
# S2 Ex 2: GET /video/list, POST /video/resolution
# ============================================================

VIDEO_CLIENT_PATCH = "app.routers.video.get_ffmpeg_client"


@pytest.fixture
def videos(tmp_path, monkeypatch):
    """A fake /videos dir with one (fake) clip; returns (videos_dir, data_dir)."""
    videos_dir = tmp_path / "videos"
    data_dir = tmp_path / "data"
    videos_dir.mkdir()
    data_dir.mkdir()
    (videos_dir / "clip.mp4").write_bytes(b"not really a video")
    (videos_dir / "notes.txt").write_text("not a video")
    (tmp_path / "secret.mp4").write_bytes(b"outside /videos")
    monkeypatch.setenv("VIDEOS_DIR", str(videos_dir))
    return videos_dir, data_dir


def _fake_output(data_dir, content=b"fake mp4 bytes"):
    """Stand-in for the worker's output file in the shared dir."""
    out = data_dir / "video_resize_test.mp4"
    out.write_bytes(content)
    return out


def test_video_list(videos):
    """Only video files are listed, with their size."""
    response = client.get("/video/list")
    assert response.status_code == 200
    assert response.json() == {"videos": [{"name": "clip.mp4", "size_bytes": 18}]}


def test_video_list_missing_dir(monkeypatch, tmp_path):
    """No /videos mount: an empty list, not an error."""
    monkeypatch.setenv("VIDEOS_DIR", str(tmp_path / "nope"))
    assert client.get("/video/list").json() == {"videos": []}


@patch(VIDEO_CLIENT_PATCH)
def test_video_resolution_success(mock_get_client, videos):
    """The worker output is returned as an MP4 download and deleted afterwards."""
    _, data_dir = videos
    out = _fake_output(data_dir)
    mock_get_client.return_value.resize_video.return_value = out
    response = client.post("/video/resolution",
                           params={"video": "clip.mp4", "width": 640, "height": 360})
    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    assert 'filename="clip_640x360.mp4"' in response.headers["content-disposition"]
    assert response.content == b"fake mp4 bytes"
    mock_get_client.return_value.resize_video.assert_called_once_with(
        "clip.mp4", 640, 360, 0, 10)
    assert not out.exists()   # background task removed the temp file


@pytest.mark.parametrize("preset,size", [("360p", (640, 360)), ("480p", (854, 480)),
                                         ("720p", (1280, 720)), ("1080p", (1920, 1080))])
@patch(VIDEO_CLIENT_PATCH)
def test_video_resolution_presets(mock_get_client, preset, size, videos):
    """Presets map to fixed 16:9 sizes; start and duration are passed through."""
    mock_get_client.return_value.resize_video.return_value = _fake_output(videos[1])
    response = client.post("/video/resolution", params={
        "video": "clip.mp4", "preset": preset, "start": 5, "duration": 3})
    assert response.status_code == 200
    mock_get_client.return_value.resize_video.assert_called_once_with(
        "clip.mp4", *size, 5, 3)


@pytest.mark.parametrize("params,status", [
    ({"width": 641, "height": 360}, 400),                    # odd width
    ({"width": 640, "height": 361}, 400),                    # odd height
    ({"width": 640}, 400),                                   # height missing
    ({}, 400),                                               # no size at all
    ({"preset": "720p", "width": 640, "height": 360}, 400),  # both ways at once
    ({"width": 32, "height": 360}, 422),                     # below 64
    ({"width": 4000, "height": 360}, 422),                   # above 3840
    ({"width": 640, "height": 2200}, 422),                   # above 2160
    ({"width": "abc", "height": 360}, 422),
    ({"preset": "4k"}, 422),                                 # unknown preset
    ({"preset": "360p", "duration": 31}, 422),               # longer than 30 s
    ({"preset": "360p", "duration": 0}, 422),
    ({"preset": "360p", "start": -1}, 422),
])
@patch(VIDEO_CLIENT_PATCH)
def test_video_resolution_invalid_size(mock_get_client, params, status, videos):
    """Invalid sizes, presets or times never reach the worker."""
    response = client.post("/video/resolution", params={"video": "clip.mp4", **params})
    assert response.status_code == status
    mock_get_client.return_value.resize_video.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_video_resolution_unknown_video(mock_get_client, videos):
    """A valid name that does not exist in /videos: 404."""
    response = client.post("/video/resolution",
                           params={"video": "missing.mp4", "preset": "360p"})
    assert response.status_code == 404
    assert response.json() == {"detail": "Video not found"}
    mock_get_client.return_value.resize_video.assert_not_called()


@pytest.mark.parametrize("name", [
    "../secret.mp4", "..", ".", "/etc/passwd", "/videos/clip.mp4",
    "sub/clip.mp4", "..\\secret.mp4", "notes.txt", "clip.mp4\x00.txt", "",
])
@patch(VIDEO_CLIENT_PATCH)
def test_video_resolution_path_tricks(mock_get_client, name, videos):
    """Only plain video names inside /videos are accepted."""
    response = client.post("/video/resolution", params={"video": name, "preset": "360p"})
    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid video name"}
    mock_get_client.return_value.resize_video.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_video_resolution_symlink_escape(mock_get_client, videos):
    """A symlink in /videos pointing outside it is refused."""
    videos_dir, _ = videos
    (videos_dir / "link.mp4").symlink_to(videos_dir.parent / "secret.mp4")
    response = client.post("/video/resolution", params={"video": "link.mp4", "preset": "360p"})
    assert response.status_code == 400
    assert client.get("/video/list").json()["videos"] == [
        {"name": "clip.mp4", "size_bytes": 18}]
    mock_get_client.return_value.resize_video.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_video_resolution_worker_failure_is_generic(mock_get_client, videos):
    """Worker failure: 502 with a fixed message, no internal details."""
    mock_get_client.return_value.resize_video.side_effect = RuntimeError(
        "FFmpeg /video/resize failed: HTTP 500 /data/video_resize_x.mp4")
    response = client.post("/video/resolution", params={"video": "clip.mp4", "preset": "360p"})
    assert response.status_code == 502
    assert response.json() == {"detail": "Video processing failed"}


def test_ffmpeg_client_resize_video_without_service_url(monkeypatch, tmp_path):
    """No FFMPEG_SERVICE_URL: the client raises instead of calling anything."""
    from services.ffmpeg_client import FFmpegClient
    monkeypatch.delenv("FFMPEG_SERVICE_URL", raising=False)
    with pytest.raises(RuntimeError):
        FFmpegClient(shared_data_dir=str(tmp_path)).resize_video("clip.mp4", 640, 360)


@pytest.mark.parametrize("status,body,write_output", [
    (200, {"success": True}, True),        # success: path to the output returned
    (200, {"success": False}, False),      # worker says it failed
    (404, {"success": False}, False),      # e.g. input not found in the worker
    (200, {"success": True}, False),       # success but no output file
])
def test_ffmpeg_client_resize_video_calls_worker(tmp_path, status, body, write_output):
    """The client sends only names and numbers; on failure no file is left."""
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))

    def fake_post(url, json, timeout):
        assert url == "http://ffmpeg:8080/video/resize"
        assert json["input_video"] == "clip.mp4"
        assert (json["width"], json["height"], json["start"], json["duration"]) == (640, 360, 2, 4)
        assert timeout == FFmpegClient.VIDEO_HTTP_TIMEOUT_S
        if write_output:
            (tmp_path / json["output_file"]).write_bytes(b"mp4")
        response = MagicMock(status_code=status)
        response.json.return_value = body
        return response

    with patch("services.ffmpeg_client.requests.post", side_effect=fake_post):
        if write_output:
            out = fc.resize_video("clip.mp4", 640, 360, 2, 4)
            assert out.read_bytes() == b"mp4" and out.parent == tmp_path
        else:
            with pytest.raises(RuntimeError):
                fc.resize_video("clip.mp4", 640, 360, 2, 4)
            assert list(tmp_path.iterdir()) == []


def test_ffmpeg_client_resize_video_unreachable(tmp_path):
    """Connection errors become RuntimeError."""
    import requests as real_requests
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))
    with patch("services.ffmpeg_client.requests.post",
               side_effect=real_requests.ConnectionError("down")):
        with pytest.raises(RuntimeError):
            fc.resize_video("clip.mp4", 640, 360)


# ============================================================
# S2 Ex 3: POST /video/chroma, POST /video/chroma/compare
# ============================================================

PIX_FMTS = {"4:4:4": "yuv444p", "4:2:2": "yuv422p", "4:2:0": "yuv420p"}
FAKE_SIZES = {"4:4:4": 4000, "4:2:2": 3000, "4:2:0": 2000}


def _fake_chroma(data_dir):
    """side_effect for chroma_video: writes an output file, returns a fake probe."""
    def chroma_video(video, subsampling, start, duration):
        out = data_dir / f"video_chroma_{subsampling.replace(':', '')}.mp4"
        out.write_bytes(b"fake " + subsampling.encode())
        return out, {"pix_fmt": PIX_FMTS[subsampling], "width": 64, "height": 32,
                     "frames": 25, "duration": 1.0,
                     "size_bytes": FAKE_SIZES[subsampling]}
    return chroma_video


@pytest.mark.parametrize("mode", ["4:4:4", "4:2:2", "4:2:0"])
@patch(VIDEO_CLIENT_PATCH)
def test_video_chroma_each_mode(mock_get_client, mode, videos):
    """Each mode: the MP4 is downloaded and the temp file deleted afterwards."""
    _, data_dir = videos
    mock_get_client.return_value.chroma_video.side_effect = _fake_chroma(data_dir)
    response = client.post("/video/chroma", params={
        "video": "clip.mp4", "subsampling": mode, "start": 2, "duration": 3})
    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    tag = mode.replace(":", "")
    assert f'filename="clip_{tag}.mp4"' in response.headers["content-disposition"]
    assert response.content == b"fake " + mode.encode()
    mock_get_client.return_value.chroma_video.assert_called_once_with("clip.mp4", mode, 2, 3)
    assert list(data_dir.iterdir()) == []   # background task removed the temp file


def test_video_chroma_defaults(videos):
    """start and duration default to 0 and 10 s."""
    with patch(VIDEO_CLIENT_PATCH) as mock_get_client:
        mock_get_client.return_value.chroma_video.side_effect = _fake_chroma(videos[1])
        assert client.post("/video/chroma", params={
            "video": "clip.mp4", "subsampling": "4:2:0"}).status_code == 200
        mock_get_client.return_value.chroma_video.assert_called_once_with(
            "clip.mp4", "4:2:0", 0, 10)


BAD_TIMES = [{"duration": 31}, {"duration": 0}, {"start": -1}, {"start": "x"}]


@pytest.mark.parametrize("path,params", [
    ("/video/chroma", {}),                                   # subsampling missing
    ("/video/chroma", {"subsampling": "4:1:1"}),
    ("/video/chroma", {"subsampling": "yuv420p"}),
    ("/video/chroma", {"subsampling": "444"}),
    ("/video/chroma", {"subsampling": "4:2:0,format=gray"}),  # injection attempt
    *[("/video/chroma", {"subsampling": "4:2:0", **t}) for t in BAD_TIMES],
    *[("/video/chroma/compare", t) for t in BAD_TIMES],
])
@patch(VIDEO_CLIENT_PATCH)
def test_video_chroma_invalid_params(mock_get_client, path, params, videos):
    """Invalid mode or times: 422 and the worker is never called."""
    response = client.post(path, params={"video": "clip.mp4", **params})
    assert response.status_code == 422
    mock_get_client.return_value.chroma_video.assert_not_called()


@pytest.mark.parametrize("path,extra", [("/video/chroma", {"subsampling": "4:2:0"}),
                                        ("/video/chroma/compare", {})])
@patch(VIDEO_CLIENT_PATCH)
def test_video_chroma_unknown_and_invalid_video(mock_get_client, path, extra, videos):
    """Unknown video: 404; path tricks: 400; the worker is never called."""
    response = client.post(path, params={"video": "missing.mp4", **extra})
    assert response.status_code == 404
    assert response.json() == {"detail": "Video not found"}
    response = client.post(path, params={"video": "../secret.mp4", **extra})
    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid video name"}
    mock_get_client.return_value.chroma_video.assert_not_called()


@pytest.mark.parametrize("path,extra", [("/video/chroma", {"subsampling": "4:4:4"}),
                                        ("/video/chroma/compare", {})])
@patch(VIDEO_CLIENT_PATCH)
def test_video_chroma_worker_failure_is_generic(mock_get_client, path, extra, videos):
    """Worker failure: 502 with a fixed message, no internal details."""
    mock_get_client.return_value.chroma_video.side_effect = RuntimeError(
        "FFmpeg /video/chroma failed: HTTP 500 /data/video_chroma_x.mp4")
    response = client.post(path, params={"video": "clip.mp4", **extra})
    assert response.status_code == 502
    assert response.json() == {"detail": "Video processing failed"}


@patch(VIDEO_CLIENT_PATCH)
def test_video_chroma_compare(mock_get_client, videos):
    """Three encodes of the same segment; sizes, bitrates, raw sizes and ratios."""
    _, data_dir = videos
    mock_get_client.return_value.chroma_video.side_effect = _fake_chroma(data_dir)
    response = client.post("/video/chroma/compare",
                           params={"video": "clip.mp4", "start": 1, "duration": 1})
    assert response.status_code == 200
    body = response.json()
    assert (body["width"], body["height"], body["frames"]) == (64, 32, 25)
    assert [m["subsampling"] for m in body["modes"]] == ["4:4:4", "4:2:2", "4:2:0"]
    assert [m["pix_fmt"] for m in body["modes"]] == ["yuv444p", "yuv422p", "yuv420p"]
    assert [m["encoded_size_bytes"] for m in body["modes"]] == [4000, 3000, 2000]
    assert [m["bitrate_kbps"] for m in body["modes"]] == [32.0, 24.0, 16.0]
    # 64 x 32 x 25 frames x 3 / 2 / 1.5 bytes per pixel
    assert [m["raw_size_bytes"] for m in body["modes"]] == [153600, 102400, 76800]
    assert [m["raw_ratio_vs_444"] for m in body["modes"]] == [1.0, 0.667, 0.5]
    assert [m["encoded_ratio_vs_444"] for m in body["modes"]] == [1.0, 0.75, 0.5]
    calls = mock_get_client.return_value.chroma_video.call_args_list
    assert [c.args for c in calls] == [("clip.mp4", m, 1, 1)
                                       for m in ("4:4:4", "4:2:2", "4:2:0")]
    assert list(data_dir.iterdir()) == []   # every temp output deleted


def test_ffmpeg_client_chroma_video_without_service_url(monkeypatch, tmp_path):
    """No FFMPEG_SERVICE_URL: the client raises instead of calling anything."""
    from services.ffmpeg_client import FFmpegClient
    monkeypatch.delenv("FFMPEG_SERVICE_URL", raising=False)
    with pytest.raises(RuntimeError):
        FFmpegClient(shared_data_dir=str(tmp_path)).chroma_video("clip.mp4", "4:2:0")


PROBE = {"pix_fmt": "yuv422p", "width": 64, "height": 32, "frames": 25,
         "duration": 1.0, "size_bytes": 1234}


@pytest.mark.parametrize("status,body,write_output,ok", [
    (200, {"success": True, **PROBE}, True, True),
    (200, {"success": True}, True, False),         # no probe data
    (200, {"success": False}, False, False),
    (400, {"success": False}, False, False),
    (200, {"success": True, **PROBE}, False, False),  # success but no output file
])
def test_ffmpeg_client_chroma_video_calls_worker(tmp_path, status, body, write_output, ok):
    """The client sends only names and numbers; on failure no file is left."""
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))

    def fake_post(url, json, timeout):
        assert url == "http://ffmpeg:8080/video/chroma"
        assert json["input_video"] == "clip.mp4" and json["subsampling"] == "4:2:2"
        assert (json["start"], json["duration"]) == (3, 4)
        assert json["output_file"].endswith(".mp4") and "/" not in json["output_file"]
        if write_output:
            (tmp_path / json["output_file"]).write_bytes(b"mp4")
        response = MagicMock(status_code=status)
        response.json.return_value = body
        return response

    with patch("services.ffmpeg_client.requests.post", side_effect=fake_post):
        if ok:
            path, info = fc.chroma_video("clip.mp4", "4:2:2", 3, 4)
            assert path.is_file() and info == PROBE
        else:
            with pytest.raises(RuntimeError):
                fc.chroma_video("clip.mp4", "4:2:2", 3, 4)
            assert list(tmp_path.iterdir()) == []


# ============================================================
# S2 Ex 4: GET /video/info
# ============================================================

INFO_PROBE = {
    "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "10.000000",
               "size": "1250000", "bit_rate": "1000000", "nb_streams": 2},
    "streams": [
        {"index": 0, "codec_type": "video", "codec_name": "h264", "profile": "High",
         "level": 31, "width": 1280, "height": 720, "avg_frame_rate": "24/1",
         "pix_fmt": "yuv420p", "bit_rate": "870000", "nb_frames": "240"},
        {"index": 1, "codec_type": "audio", "codec_name": "aac", "profile": "LC",
         "channels": 2, "channel_layout": "stereo", "sample_rate": "48000",
         "bit_rate": "128000"},
    ],
}


@patch(VIDEO_CLIENT_PATCH)
def test_video_info_success(mock_get_client, videos):
    """The worker's ffprobe JSON is summarised: container, video, audio."""
    mock_get_client.return_value.probe_video.return_value = INFO_PROBE
    response = client.get("/video/info", params={"video": "clip.mp4"})
    assert response.status_code == 200
    body = response.json()
    assert body["file"] == "clip.mp4"
    assert body["container"]["bit_rate_kbps"] == 1000.0
    assert body["container"]["nb_streams"] == 2
    video = body["video"]
    assert (video["codec"], video["profile"], video["level"]) == ("h264", "High", "3.1")
    assert (video["fps"], video["pix_fmt"], video["nb_frames"]) == (24.0, "yuv420p", 240)
    assert video["color_space"] is None            # not in the probe -> null
    assert body["audio"][0]["sample_rate_hz"] == 48000
    mock_get_client.return_value.probe_video.assert_called_once_with("clip.mp4")


@patch(VIDEO_CLIENT_PATCH)
def test_video_info_no_streams(mock_get_client, videos):
    """A probe without streams: video null, audio empty, still 200."""
    mock_get_client.return_value.probe_video.return_value = {"format": {}, "streams": []}
    body = client.get("/video/info", params={"video": "clip.mp4"}).json()
    assert body["video"] is None and body["audio"] == []
    assert body["container"]["nb_streams"] == 0


@patch(VIDEO_CLIENT_PATCH)
def test_video_info_unknown_and_invalid_video(mock_get_client, videos):
    """Unknown video: 404; path tricks: 400; missing param: 422; worker not called."""
    response = client.get("/video/info", params={"video": "missing.mp4"})
    assert response.status_code == 404 and response.json() == {"detail": "Video not found"}
    for bad in ("../secret.mp4", "notes.txt"):
        response = client.get("/video/info", params={"video": bad})
        assert response.status_code == 400
    assert client.get("/video/info").status_code == 422
    mock_get_client.return_value.probe_video.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_video_info_worker_failure_is_generic(mock_get_client, videos):
    """Worker failure: 502 with a fixed message, no internal details."""
    mock_get_client.return_value.probe_video.side_effect = RuntimeError(
        "FFmpeg /video/probe failed: HTTP 500 /videos/clip.mp4")
    response = client.get("/video/info", params={"video": "clip.mp4"})
    assert response.status_code == 502
    assert response.json() == {"detail": "Video probe failed"}


def test_ffmpeg_client_probe_video_without_service_url(monkeypatch, tmp_path):
    """No FFMPEG_SERVICE_URL: the client raises instead of calling anything."""
    from services.ffmpeg_client import FFmpegClient
    monkeypatch.delenv("FFMPEG_SERVICE_URL", raising=False)
    with pytest.raises(RuntimeError):
        FFmpegClient(shared_data_dir=str(tmp_path)).probe_video("clip.mp4")


@pytest.mark.parametrize("status,body,ok", [
    (200, {"success": True, "probe": INFO_PROBE}, True),
    (200, {"success": True}, False),                   # no probe
    (200, {"success": True, "probe": "text"}, False),
    (200, {"success": False, "probe": INFO_PROBE}, False),
    (404, {"success": False, "error": "Input video not found"}, False),
    (200, ["not", "a", "dict"], False),
    (200, ValueError("no JSON"), False),
])
def test_ffmpeg_client_probe_video_calls_worker(tmp_path, status, body, ok):
    """The client sends only the video name; anything but a probe dict raises."""
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))

    def fake_post(url, json, timeout):
        assert url == "http://ffmpeg:8080/video/probe"
        assert json == {"input_video": "clip.mp4"}
        response = MagicMock(status_code=status)
        if isinstance(body, Exception):
            response.json.side_effect = body
        else:
            response.json.return_value = body
        return response

    with patch("services.ffmpeg_client.requests.post", side_effect=fake_post):
        if ok:
            assert fc.probe_video("clip.mp4") == INFO_PROBE
        else:
            with pytest.raises(RuntimeError):
                fc.probe_video("clip.mp4")
    assert list(tmp_path.iterdir()) == []      # nothing written to the shared dir


# ============================================================
# S2 Ex 6: GET /video/tracks
# ============================================================

TRACKS_PROBE = {
    "success": True,
    "track_count": 4,
    "tracks": [
        {"index": 0, "type": "video", "codec": "h264"},
        {"index": 1, "type": "audio", "codec": "aac"},
        {"index": 2, "type": "audio", "codec": "mp3"},
        {"index": 3, "type": "audio", "codec": "ac3"},
    ],
}

TRACKS_PROBE_EMPTY = {"success": True, "track_count": 0, "tracks": []}


@patch(VIDEO_CLIENT_PATCH)
def test_video_tracks_success(mock_get_client, videos):
    """Track counter returns track_count and list of tracks with index, type, codec."""
    mock_get_client.return_value.get_video_tracks.return_value = {
        "track_count": 4,
        "tracks": [
            {"index": 0, "type": "video", "codec": "h264"},
            {"index": 1, "type": "audio", "codec": "aac"},
            {"index": 2, "type": "audio", "codec": "mp3"},
            {"index": 3, "type": "audio", "codec": "ac3"},
        ],
    }
    response = client.get("/video/tracks", params={"video": "clip.mp4"})
    assert response.status_code == 200
    body = response.json()
    assert body["filename"] == "clip.mp4"
    assert body["track_count"] == 4
    assert len(body["tracks"]) == 4
    assert body["tracks"][0] == {"index": 0, "type": "video", "codec": "h264"}
    assert body["tracks"][1] == {"index": 1, "type": "audio", "codec": "aac"}
    assert body["tracks"][2] == {"index": 2, "type": "audio", "codec": "mp3"}
    assert body["tracks"][3] == {"index": 3, "type": "audio", "codec": "ac3"}
    mock_get_client.return_value.get_video_tracks.assert_called_once_with("clip.mp4")


@patch(VIDEO_CLIENT_PATCH)
def test_video_tracks_empty(mock_get_client, videos):
    """Video with no tracks: track_count=0, tracks=[]."""
    mock_get_client.return_value.get_video_tracks.return_value = {
        "track_count": 0,
        "tracks": [],
    }
    response = client.get("/video/tracks", params={"video": "clip.mp4"})
    assert response.status_code == 200
    body = response.json()
    assert body["track_count"] == 0
    assert body["tracks"] == []


@patch(VIDEO_CLIENT_PATCH)
def test_video_tracks_unknown_and_invalid_video(mock_get_client, videos):
    """Unknown video: 404; path tricks: 400; missing param: 422; worker not called."""
    response = client.get("/video/tracks", params={"video": "missing.mp4"})
    assert response.status_code == 404 and response.json() == {"detail": "Video not found"}
    for bad in ("../secret.mp4", "notes.txt"):
        response = client.get("/video/tracks", params={"video": bad})
        assert response.status_code == 400
    assert client.get("/video/tracks").status_code == 422
    mock_get_client.return_value.get_video_tracks.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_video_tracks_worker_failure_is_generic(mock_get_client, videos):
    """Worker failure: 502 with a fixed message, no internal details."""
    mock_get_client.return_value.get_video_tracks.side_effect = RuntimeError(
        "FFmpeg /video/tracks failed: HTTP 500 /videos/clip.mp4")
    response = client.get("/video/tracks", params={"video": "clip.mp4"})
    assert response.status_code == 502
    assert response.json() == {"detail": "Video tracks failed"}


def test_ffmpeg_client_get_video_tracks_without_service_url(monkeypatch, tmp_path):
    """No FFMPEG_SERVICE_URL: the client raises instead of calling anything."""
    from services.ffmpeg_client import FFmpegClient
    monkeypatch.delenv("FFMPEG_SERVICE_URL", raising=False)
    with pytest.raises(RuntimeError):
        FFmpegClient(shared_data_dir=str(tmp_path)).get_video_tracks("clip.mp4")


@pytest.mark.parametrize("status,body,ok", [
    (200, {"success": True, "track_count": 2, "tracks": [{"index": 0, "type": "video", "codec": "h264"},
                                                           {"index": 1, "type": "audio", "codec": "aac"}]}, True),
    (200, {"success": True}, False),                   # missing fields
    (200, {"success": True, "track_count": "x", "tracks": []}, False),  # track_count not int
    (200, {"success": True, "track_count": 1, "tracks": "not a list"}, False),
    (200, {"success": False, "track_count": 2, "tracks": []}, False),
    (404, {"success": False, "error": "Input video not found"}, False),
    (200, ["not", "a", "dict"], False),
    (200, ValueError("no JSON"), False),
])
def test_ffmpeg_client_get_video_tracks_calls_worker(tmp_path, status, body, ok):
    """The client sends only the video name; anything but the expected structure raises."""
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))

    def fake_post(url, json, timeout):
        assert url == "http://ffmpeg:8080/video/tracks"
        assert json == {"input_video": "clip.mp4"}
        response = MagicMock(status_code=status)
        if isinstance(body, Exception):
            response.json.side_effect = body
        else:
            response.json.return_value = body
        return response

    with patch("services.ffmpeg_client.requests.post", side_effect=fake_post):
        if ok:
            result = fc.get_video_tracks("clip.mp4")
            assert result["track_count"] == 2
            assert len(result["tracks"]) == 2
        else:
            with pytest.raises(RuntimeError):
                fc.get_video_tracks("clip.mp4")
    assert list(tmp_path.iterdir()) == []      # nothing written to the shared dir


# ============================================================
# S2 Ex 5: POST /video/bbb-container
# ============================================================

def _bbb_probe(duration="30.000000", audio=True):
    """ffprobe-like JSON of a source clip (what client.probe_video returns)."""
    streams = [{"index": 0, "codec_type": "video", "codec_name": "h264"}]
    if audio:
        streams.append({"index": 1, "codec_type": "audio", "codec_name": "aac",
                        "channels": 6})
    return {"format": {"duration": duration, "nb_streams": len(streams)},
            "streams": streams}


@pytest.mark.parametrize("start", [0, 10])     # 10 + 20 == 30: the last valid start
@patch(VIDEO_CLIENT_PATCH)
def test_bbb_container_success(mock_get_client, start, videos):
    """The packaged MP4 is returned as a download and deleted afterwards."""
    _, data_dir = videos
    out = _fake_output(data_dir, b"mp4 with 4 tracks")
    mock = mock_get_client.return_value
    mock.probe_video.return_value = _bbb_probe()
    mock.bbb_container.return_value = out
    response = client.post("/video/bbb-container",
                           params={"video": "clip.mp4", "start": start})
    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    assert f'filename="clip_{start}s_20s_4tracks.mp4"' in \
        response.headers["content-disposition"]
    assert response.content == b"mp4 with 4 tracks"
    mock.bbb_container.assert_called_once_with("clip.mp4", start)
    assert not out.exists()   # background task removed the temp file


@patch(VIDEO_CLIENT_PATCH)
def test_bbb_container_default_start(mock_get_client, videos):
    """start defaults to 0."""
    mock = mock_get_client.return_value
    mock.probe_video.return_value = _bbb_probe()
    mock.bbb_container.return_value = _fake_output(videos[1])
    assert client.post("/video/bbb-container", params={"video": "clip.mp4"}).status_code == 200
    mock.bbb_container.assert_called_once_with("clip.mp4", 0)


@pytest.mark.parametrize("start,duration", [(11, "30.0"), (0, "19.9"), (600, "596.46")])
@patch(VIDEO_CLIENT_PATCH)
def test_bbb_container_start_out_of_range(mock_get_client, start, duration, videos):
    """start + 20 s beyond the end of the video: 400, the job never runs."""
    mock = mock_get_client.return_value
    mock.probe_video.return_value = _bbb_probe(duration)
    response = client.post("/video/bbb-container",
                           params={"video": "clip.mp4", "start": start})
    assert response.status_code == 400
    assert "must not exceed the video duration" in response.json()["detail"]
    mock.bbb_container.assert_not_called()


@pytest.mark.parametrize("params", [{"start": -1}, {"start": 86_401}, {"start": "abc"},
                                    {"start": 1.5}])
@patch(VIDEO_CLIENT_PATCH)
def test_bbb_container_invalid_start(mock_get_client, params, videos):
    """start outside 0..86400 or not an int: 422 before any worker call."""
    response = client.post("/video/bbb-container", params={"video": "clip.mp4", **params})
    assert response.status_code == 422
    mock_get_client.return_value.probe_video.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_bbb_container_unknown_video(mock_get_client, videos):
    """A valid name that does not exist in /videos: 404."""
    response = client.post("/video/bbb-container", params={"video": "missing.mp4"})
    assert response.status_code == 404
    assert response.json() == {"detail": "Video not found"}
    mock_get_client.return_value.probe_video.assert_not_called()
    mock_get_client.return_value.bbb_container.assert_not_called()


@pytest.mark.parametrize("name", ["../secret.mp4", "/etc/passwd", "notes.txt"])
@patch(VIDEO_CLIENT_PATCH)
def test_bbb_container_invalid_name(mock_get_client, name, videos):
    """Only plain video names inside /videos are accepted."""
    response = client.post("/video/bbb-container", params={"video": name})
    assert response.status_code == 400
    mock_get_client.return_value.bbb_container.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_bbb_container_no_audio(mock_get_client, videos):
    """A source without audio cannot give 3 audio tracks: 400."""
    mock = mock_get_client.return_value
    mock.probe_video.return_value = _bbb_probe(audio=False)
    response = client.post("/video/bbb-container", params={"video": "clip.mp4"})
    assert response.status_code == 400
    mock.bbb_container.assert_not_called()


@pytest.mark.parametrize("probe_effect,job_effect", [
    (RuntimeError("FFmpeg /video/probe failed: HTTP 500 /videos/clip.mp4"), None),
    ({"format": {}, "streams": []}, None),                     # no duration
    (None, RuntimeError("FFmpeg /video/bbb-container failed: /data/bbb_x_video.mp4")),
])
@patch(VIDEO_CLIENT_PATCH)
def test_bbb_container_worker_failure_is_generic(mock_get_client, probe_effect,
                                                 job_effect, videos):
    """Probe or worker failure: 502 with a fixed message, no paths leaked."""
    mock = mock_get_client.return_value
    if isinstance(probe_effect, Exception):
        mock.probe_video.side_effect = probe_effect
    else:
        mock.probe_video.return_value = probe_effect or _bbb_probe()
    if job_effect is not None:
        mock.bbb_container.side_effect = job_effect
    response = client.post("/video/bbb-container", params={"video": "clip.mp4"})
    assert response.status_code == 502
    assert response.json()["detail"] in ("Video probe failed", "Video processing failed")
    assert "/data" not in response.text and "/videos" not in response.text


def test_ffmpeg_client_bbb_container_without_service_url(monkeypatch, tmp_path):
    """No FFMPEG_SERVICE_URL: the client raises instead of calling anything."""
    from services.ffmpeg_client import FFmpegClient
    monkeypatch.delenv("FFMPEG_SERVICE_URL", raising=False)
    with pytest.raises(RuntimeError):
        FFmpegClient(shared_data_dir=str(tmp_path)).bbb_container("clip.mp4")


@pytest.mark.parametrize("status,body,write_output", [
    (200, {"success": True}, True),
    (500, {"success": False}, False),
    (400, {"success": False, "error": "start + 20 s exceeds the video duration"}, False),
    (200, {"success": True}, False),       # success but no output file
])
def test_ffmpeg_client_bbb_container_calls_worker(tmp_path, status, body, write_output):
    """The client sends only names and numbers; on failure no file is left."""
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))

    def fake_post(url, json, timeout):
        assert url == "http://ffmpeg:8080/video/bbb-container"
        assert set(json) == {"input_video", "output_file", "start"}
        assert (json["input_video"], json["start"]) == ("clip.mp4", 7)
        assert timeout == FFmpegClient.BBB_HTTP_TIMEOUT_S
        if write_output:
            (tmp_path / json["output_file"]).write_bytes(b"mp4")
        response = MagicMock(status_code=status)
        response.json.return_value = body
        return response

    with patch("services.ffmpeg_client.requests.post", side_effect=fake_post):
        if write_output:
            out = fc.bbb_container("clip.mp4", 7)
            assert out.read_bytes() == b"mp4" and out.parent == tmp_path
        else:
            with pytest.raises(RuntimeError):
                fc.bbb_container("clip.mp4", 7)
            assert list(tmp_path.iterdir()) == []


def test_ffmpeg_client_bbb_container_unreachable(tmp_path):
    """Connection errors become RuntimeError."""
    import requests as real_requests
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))
    with patch("services.ffmpeg_client.requests.post",
               side_effect=real_requests.ConnectionError("down")):
        with pytest.raises(RuntimeError):
            fc.bbb_container("clip.mp4")


# ============================================================
# S2 Ex 7: POST /video/motion-vectors
# ============================================================

FAKE_MV_OUTPUT = b"fake motion vectors mp4"


def _fake_output_mv(data_dir, content=FAKE_MV_OUTPUT):
    """Stand-in for the worker's output file in the shared dir."""
    out = data_dir / "video_mv_test.mp4"
    out.write_bytes(content)
    return out


@patch(VIDEO_CLIENT_PATCH)
def test_video_motion_vectors_success(mock_get_client, videos):
    """The worker output is returned as an MP4 download and deleted afterwards."""
    _, data_dir = videos
    out = _fake_output_mv(data_dir)
    mock_get_client.return_value.motion_vectors_video.return_value = out
    response = client.post("/video/motion-vectors",
                           params={"video": "clip.mp4", "start": 2, "duration": 3})
    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    assert 'filename="clip_mv_2s_3s.mp4"' in response.headers["content-disposition"]
    assert response.content == FAKE_MV_OUTPUT
    mock_get_client.return_value.motion_vectors_video.assert_called_once_with("clip.mp4", 2, 3)
    assert not out.exists()   # background task removed the temp file


@patch(VIDEO_CLIENT_PATCH)
def test_video_motion_vectors_defaults(mock_get_client, videos):
    """start and duration default to 0 and 5 seconds."""
    _, data_dir = videos
    out = _fake_output_mv(data_dir)
    mock_get_client.return_value.motion_vectors_video.return_value = out
    response = client.post("/video/motion-vectors", params={"video": "clip.mp4"})
    assert response.status_code == 200
    mock_get_client.return_value.motion_vectors_video.assert_called_once_with("clip.mp4", 0, 5)


@pytest.mark.parametrize("params,status", [
    ({"duration": 11}, 422),               # longer than 10 s
    ({"duration": 0}, 422),
    ({"duration": -1}, 422),
    ({"start": -1}, 422),
    ({"start": 86_401}, 422),
    ({"start": "abc"}, 422),
    ({"start": 1.5}, 422),
])
@patch(VIDEO_CLIENT_PATCH)
def test_video_motion_vectors_invalid_params(mock_get_client, params, status, videos):
    """Invalid times: 422 and the worker is never called."""
    response = client.post("/video/motion-vectors", params={"video": "clip.mp4", **params})
    assert response.status_code == status
    mock_get_client.return_value.motion_vectors_video.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_video_motion_vectors_unknown_video(mock_get_client, videos):
    """A valid name that does not exist in /videos: 404."""
    response = client.post("/video/motion-vectors",
                           params={"video": "missing.mp4", "duration": 3})
    assert response.status_code == 404
    assert response.json() == {"detail": "Video not found"}
    mock_get_client.return_value.motion_vectors_video.assert_not_called()


@pytest.mark.parametrize("name", [
    "../secret.mp4", "..", ".", "/etc/passwd", "/videos/clip.mp4",
    "sub/clip.mp4", "..\\secret.mp4", "notes.txt", "clip.mp4\x00.txt", "",
])
@patch(VIDEO_CLIENT_PATCH)
def test_video_motion_vectors_path_tricks(mock_get_client, name, videos):
    """Only plain video names inside /videos are accepted."""
    response = client.post("/video/motion-vectors", params={"video": name, "duration": 3})
    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid video name"}
    mock_get_client.return_value.motion_vectors_video.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_video_motion_vectors_worker_failure_is_generic(mock_get_client, videos):
    """Worker failure: 502 with a fixed message, no internal details."""
    mock_get_client.return_value.motion_vectors_video.side_effect = RuntimeError(
        "FFmpeg /video/motion-vectors failed: HTTP 500 /data/video_mv_x.mp4")
    response = client.post("/video/motion-vectors", params={"video": "clip.mp4", "duration": 3})
    assert response.status_code == 502
    assert response.json() == {"detail": "Video motion vectors failed"}


def test_ffmpeg_client_motion_vectors_video_without_service_url(monkeypatch, tmp_path):
    """No FFMPEG_SERVICE_URL: the client raises instead of calling anything."""
    from services.ffmpeg_client import FFmpegClient
    monkeypatch.delenv("FFMPEG_SERVICE_URL", raising=False)
    with pytest.raises(RuntimeError):
        FFmpegClient(shared_data_dir=str(tmp_path)).motion_vectors_video("clip.mp4")


@pytest.mark.parametrize("status,body,write_output,ok", [
    (200, {"success": True}, True, True),
    (200, {"success": False}, False, False),
    (400, {"success": False, "error": "Input video not found"}, False, False),
    (200, {"success": True}, False, False),       # success but no output file
])
def test_ffmpeg_client_motion_vectors_video_calls_worker(tmp_path, status, body, write_output, ok):
    """The client sends only names and numbers; on failure no file is left."""
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))

    def fake_post(url, json, timeout):
        assert url == "http://ffmpeg:8080/video/motion-vectors"
        assert json["input_video"] == "clip.mp4"
        assert json["start"] == 2
        assert json["duration"] == 3
        assert timeout == FFmpegClient.VIDEO_HTTP_TIMEOUT_S
        assert json["output_file"].endswith(".mp4") and "/" not in json["output_file"]
        if write_output:
            (tmp_path / json["output_file"]).write_bytes(b"mp4")
        response = MagicMock(status_code=status)
        response.json.return_value = body
        return response

    with patch("services.ffmpeg_client.requests.post", side_effect=fake_post):
        if ok:
            out = fc.motion_vectors_video("clip.mp4", 2, 3)
            assert out.read_bytes() == b"mp4" and out.parent == tmp_path
        else:
            with pytest.raises(RuntimeError):
                fc.motion_vectors_video("clip.mp4", 2, 3)
            assert list(tmp_path.iterdir()) == []


def test_ffmpeg_client_motion_vectors_video_unreachable(tmp_path):
    """Connection errors become RuntimeError."""
    import requests as real_requests
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))
    with patch("services.ffmpeg_client.requests.post",
               side_effect=real_requests.ConnectionError("down")):
        with pytest.raises(RuntimeError):
            fc.motion_vectors_video("clip.mp4")


# ============================================================
# S2 Ex 8: POST /video/yuv-histogram
# ============================================================

FAKE_YUV_HIST_OUTPUT = b"fake yuv histogram mp4"


def _fake_output_yuv_hist(data_dir, content=FAKE_YUV_HIST_OUTPUT):
    """Stand-in for the worker's output file in the shared dir."""
    out = data_dir / "video_yuv_hist_test.mp4"
    out.write_bytes(content)
    return out


@patch(VIDEO_CLIENT_PATCH)
def test_video_yuv_histogram_success(mock_get_client, videos):
    """The worker output is returned as an MP4 download and deleted afterwards."""
    _, data_dir = videos
    out = _fake_output_yuv_hist(data_dir)
    mock_get_client.return_value.yuv_histogram_video.return_value = out
    response = client.post("/video/yuv-histogram",
                           params={"video": "clip.mp4", "start": 2, "duration": 3})
    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    assert 'filename="clip_yuv_hist_2s_3s.mp4"' in response.headers["content-disposition"]
    assert response.content == FAKE_YUV_HIST_OUTPUT
    mock_get_client.return_value.yuv_histogram_video.assert_called_once_with("clip.mp4", 2, 3)
    assert not out.exists()   # background task removed the temp file


@patch(VIDEO_CLIENT_PATCH)
def test_video_yuv_histogram_defaults(mock_get_client, videos):
    """start and duration default to 0 and 5 seconds."""
    _, data_dir = videos
    out = _fake_output_yuv_hist(data_dir)
    mock_get_client.return_value.yuv_histogram_video.return_value = out
    response = client.post("/video/yuv-histogram", params={"video": "clip.mp4"})
    assert response.status_code == 200
    mock_get_client.return_value.yuv_histogram_video.assert_called_once_with("clip.mp4", 0, 5)


@pytest.mark.parametrize("params,status", [
    ({"duration": 11}, 422),               # longer than 10 s
    ({"duration": 0}, 422),
    ({"duration": -1}, 422),
    ({"start": -1}, 422),
    ({"start": 86_401}, 422),
    ({"start": "abc"}, 422),
    ({"start": 1.5}, 422),
])
@patch(VIDEO_CLIENT_PATCH)
def test_video_yuv_histogram_invalid_params(mock_get_client, params, status, videos):
    """Invalid times: 422 and the worker is never called."""
    response = client.post("/video/yuv-histogram", params={"video": "clip.mp4", **params})
    assert response.status_code == status
    mock_get_client.return_value.yuv_histogram_video.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_video_yuv_histogram_unknown_video(mock_get_client, videos):
    """A valid name that does not exist in /videos: 404."""
    response = client.post("/video/yuv-histogram",
                           params={"video": "missing.mp4", "duration": 3})
    assert response.status_code == 404
    assert response.json() == {"detail": "Video not found"}
    mock_get_client.return_value.yuv_histogram_video.assert_not_called()


@pytest.mark.parametrize("name", [
    "../secret.mp4", "..", ".", "/etc/passwd", "/videos/clip.mp4",
    "sub/clip.mp4", "..\\secret.mp4", "notes.txt", "clip.mp4\x00.txt", "",
])
@patch(VIDEO_CLIENT_PATCH)
def test_video_yuv_histogram_path_tricks(mock_get_client, name, videos):
    """Only plain video names inside /videos are accepted."""
    response = client.post("/video/yuv-histogram", params={"video": name, "duration": 3})
    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid video name"}
    mock_get_client.return_value.yuv_histogram_video.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_video_yuv_histogram_worker_failure_is_generic(mock_get_client, videos):
    """Worker failure: 502 with a fixed message, no internal details."""
    mock_get_client.return_value.yuv_histogram_video.side_effect = RuntimeError(
        "FFmpeg /video/yuv-histogram failed: HTTP 500 /data/video_yuv_hist_x.mp4")
    response = client.post("/video/yuv-histogram", params={"video": "clip.mp4", "duration": 3})
    assert response.status_code == 502
    assert response.json() == {"detail": "Video YUV histogram failed"}


def test_ffmpeg_client_yuv_histogram_video_without_service_url(monkeypatch, tmp_path):
    """No FFMPEG_SERVICE_URL: the client raises instead of calling anything."""
    from services.ffmpeg_client import FFmpegClient
    monkeypatch.delenv("FFMPEG_SERVICE_URL", raising=False)
    with pytest.raises(RuntimeError):
        FFmpegClient(shared_data_dir=str(tmp_path)).yuv_histogram_video("clip.mp4")


@pytest.mark.parametrize("status,body,write_output,ok", [
    (200, {"success": True}, True, True),
    (200, {"success": False}, False, False),
    (400, {"success": False, "error": "Input video not found"}, False, False),
    (200, {"success": True}, False, False),       # success but no output file
])
def test_ffmpeg_client_yuv_histogram_video_calls_worker(tmp_path, status, body, write_output, ok):
    """The client sends only names and numbers; on failure no file is left."""
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))

    def fake_post(url, json, timeout):
        assert url == "http://ffmpeg:8080/video/yuv-histogram"
        assert json["input_video"] == "clip.mp4"
        assert json["start"] == 2
        assert json["duration"] == 3
        assert timeout == FFmpegClient.VIDEO_HTTP_TIMEOUT_S
        assert json["output_file"].endswith(".mp4") and "/" not in json["output_file"]
        if write_output:
            (tmp_path / json["output_file"]).write_bytes(b"mp4")
        response = MagicMock(status_code=status)
        response.json.return_value = body
        return response

    with patch("services.ffmpeg_client.requests.post", side_effect=fake_post):
        if ok:
            out = fc.yuv_histogram_video("clip.mp4", 2, 3)
            assert out.read_bytes() == b"mp4" and out.parent == tmp_path
        else:
            with pytest.raises(RuntimeError):
                fc.yuv_histogram_video("clip.mp4", 2, 3)
            assert list(tmp_path.iterdir()) == []


def test_ffmpeg_client_yuv_histogram_video_unreachable(tmp_path):
    """Connection errors become RuntimeError."""
    import requests as real_requests
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))
    with patch("services.ffmpeg_client.requests.post",
               side_effect=real_requests.ConnectionError("down")):
        with pytest.raises(RuntimeError):
            fc.yuv_histogram_video("clip.mp4")


# ============================================================
# S2 Ex 9: GET /video/gop, POST /video/gop-compare
# ============================================================

GOP_FAKE_RESPONSE = {
    "total_frames": 75,
    "counts": {"I": 3, "P": 24, "B": 48},
    "gop_pattern_sample": "IBBPBBPBBPBBIBBPBBPBBPBBIBBPBBPBBPBB",
    "frames": [
        {"index": 0, "pict_type": "I", "size_bytes": 15000},
        {"index": 1, "pict_type": "B", "size_bytes": 3000},
        {"index": 2, "pict_type": "B", "size_bytes": 2800},
        {"index": 3, "pict_type": "P", "size_bytes": 8000},
    ],
}

GOP_ENCODE_FAKE_RESPONSE = {
    "total_frames": 75,
    "counts": {"I": 3, "P": 24, "B": 48},
    "gop_pattern_sample": "IBBPBBPBBPBBIBBPBBPBBPBBIBBPBBPBBPBB",
    "avg_size_I": 15000.0,
    "avg_size_P": 8000.0,
    "avg_size_B": 2900.0,
    "total_size_bytes": 450000,
    "frames": [
        {"index": 0, "pict_type": "I", "size_bytes": 15000},
        {"index": 1, "pict_type": "B", "size_bytes": 3000},
    ],
}


@patch(VIDEO_CLIENT_PATCH)
def test_video_gop_success(mock_get_client, videos):
    """GOP analysis returns frame counts, pattern, and frame details."""
    mock_get_client.return_value.get_video_gop.return_value = GOP_FAKE_RESPONSE
    response = client.get("/video/gop", params={"video": "clip.mp4", "start": 1, "duration": 3})
    assert response.status_code == 200
    body = response.json()
    assert body["filename"] == "clip.mp4"
    assert body["total_frames"] == 75
    assert body["counts"] == {"I": 3, "P": 24, "B": 48}
    assert body["gop_pattern_sample"] == "IBBPBBPBBPBBIBBPBBPBBPBBIBBPBBPBBPBB"
    assert len(body["frames"]) == 4
    assert body["frames"][0] == {"index": 0, "pict_type": "I", "size_bytes": 15000}
    mock_get_client.return_value.get_video_gop.assert_called_once_with("clip.mp4", 1, 3)


@patch(VIDEO_CLIENT_PATCH)
def test_video_gop_defaults(mock_get_client, videos):
    """start and duration default to 0 and 3 seconds."""
    mock_get_client.return_value.get_video_gop.return_value = GOP_FAKE_RESPONSE
    response = client.get("/video/gop", params={"video": "clip.mp4"})
    assert response.status_code == 200
    mock_get_client.return_value.get_video_gop.assert_called_once_with("clip.mp4", 0, 3)


@patch(VIDEO_CLIENT_PATCH)
def test_video_gop_unknown_and_invalid_video(mock_get_client, videos):
    """Unknown video: 404; path tricks: 400; missing param: 422; worker not called."""
    response = client.get("/video/gop", params={"video": "missing.mp4"})
    assert response.status_code == 404 and response.json() == {"detail": "Video not found"}
    for bad in ("../secret.mp4", "notes.txt"):
        response = client.get("/video/gop", params={"video": bad})
        assert response.status_code == 400
    assert client.get("/video/gop").status_code == 422
    mock_get_client.return_value.get_video_gop.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_video_gop_worker_failure_is_generic(mock_get_client, videos):
    """Worker failure: 502 with a fixed message, no internal details."""
    mock_get_client.return_value.get_video_gop.side_effect = RuntimeError(
        "FFmpeg /video/gop failed: HTTP 500 /videos/clip.mp4")
    response = client.get("/video/gop", params={"video": "clip.mp4"})
    assert response.status_code == 502
    assert response.json() == {"detail": "Video GOP analysis failed"}


def test_ffmpeg_client_get_video_gop_without_service_url(monkeypatch, tmp_path):
    """No FFMPEG_SERVICE_URL: the client raises instead of calling anything."""
    from services.ffmpeg_client import FFmpegClient
    monkeypatch.delenv("FFMPEG_SERVICE_URL", raising=False)
    with pytest.raises(RuntimeError):
        FFmpegClient(shared_data_dir=str(tmp_path)).get_video_gop("clip.mp4")


@pytest.mark.parametrize("status,body,ok", [
    (200, {"success": True, **GOP_FAKE_RESPONSE}, True),
    (200, {"success": True}, False),                   # missing fields
    (200, {"success": True, "total_frames": "x"}, False),
    (200, {"success": False, **GOP_FAKE_RESPONSE}, False),
    (404, {"success": False, "error": "Input video not found"}, False),
    (200, ["not", "a", "dict"], False),
    (200, ValueError("no JSON"), False),
])
def test_ffmpeg_client_get_video_gop_calls_worker(tmp_path, status, body, ok):
    """The client sends only the video name; anything but the expected structure raises."""
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))

    def fake_post(url, json, timeout):
        assert url == "http://ffmpeg:8080/video/gop"
        assert json == {"input_video": "clip.mp4", "start": 2, "duration": 3}
        response = MagicMock(status_code=status)
        if isinstance(body, Exception):
            response.json.side_effect = body
        else:
            response.json.return_value = body
        return response

    with patch("services.ffmpeg_client.requests.post", side_effect=fake_post):
        if ok:
            result = fc.get_video_gop("clip.mp4", 2, 3)
            assert result["total_frames"] == 75
            assert result["counts"]["I"] == 3
        else:
            with pytest.raises(RuntimeError):
                fc.get_video_gop("clip.mp4", 2, 3)
    assert list(tmp_path.iterdir()) == []      # nothing written to the shared dir


# --- gop-compare tests ---

GOP_COMBOS = [{"g": 12, "bf": 0}, {"g": 12, "bf": 2}, {"g": 30, "bf": 2}]


@patch(VIDEO_CLIENT_PATCH)
def test_video_gop_compare_success(mock_get_client, videos):
    """Multiple GOP combinations encoded and compared."""
    _, data_dir = videos
    # Create fake output files for each combination
    for combo in GOP_COMBOS:
        out = data_dir / f"video_gop_test_{combo['g']}_{combo['bf']}.mp4"
        out.write_bytes(b"fake mp4")

    mock_get_client.return_value.gop_encode_video.side_effect = [
        (data_dir / f"video_gop_test_{c['g']}_{c['bf']}.mp4", GOP_ENCODE_FAKE_RESPONSE)
        for c in GOP_COMBOS
    ]

    response = client.post("/video/gop-compare", params={
        "video": "clip.mp4", "start": 0, "duration": 3,
        "combinations": json.dumps(GOP_COMBOS)
    })
    assert response.status_code == 200
    body = response.json()
    assert body["filename"] == "clip.mp4"
    assert body["start"] == 0
    assert body["duration"] == 3
    assert len(body["results"]) == 3
    for i, res in enumerate(body["results"]):
        assert res["g"] == GOP_COMBOS[i]["g"]
        assert res["bf"] == GOP_COMBOS[i]["bf"]
        assert res["total_frames"] == 75
        assert res["counts"] == {"I": 3, "P": 24, "B": 48}
        assert res["avg_size_I"] == 15000.0
        assert res["avg_size_P"] == 8000.0
        assert res["avg_size_B"] == 2900.0
        assert res["total_size_bytes"] == 450000


@pytest.mark.parametrize("combos,error", [
    ("not json", "combinations must be valid JSON array"),
    ("[]", "combinations must be a non-empty array"),
    ("[{}]", "each combination must have 'g' and 'bf'"),
    ("[{\"g\": 0, \"bf\": 2}]", "g must be integer 1-300"),
    ("[{\"g\": 12, \"bf\": 17}]", "bf must be integer 0-16"),
    ("[{\"g\": 12, \"bf\": 2}, {\"g\": 301, \"bf\": 2}]", "g must be integer 1-300"),
])
@patch(VIDEO_CLIENT_PATCH)
def test_video_gop_compare_invalid_combinations(mock_get_client, combos, error, videos):
    """Invalid combinations JSON or values: 400 before any worker call."""
    response = client.post("/video/gop-compare", params={
        "video": "clip.mp4", "combinations": combos
    })
    assert response.status_code == 400
    assert response.json()["detail"] == error
    mock_get_client.return_value.gop_encode_video.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_video_gop_compare_unknown_video(mock_get_client, videos):
    """Unknown video: 404; worker not called."""
    response = client.post("/video/gop-compare", params={
        "video": "missing.mp4", "combinations": json.dumps(GOP_COMBOS)
    })
    assert response.status_code == 404
    assert response.json() == {"detail": "Video not found"}
    mock_get_client.return_value.gop_encode_video.assert_not_called()


@pytest.mark.parametrize("name", ["../secret.mp4", "notes.txt"])
@patch(VIDEO_CLIENT_PATCH)
def test_video_gop_compare_invalid_video(mock_get_client, name, videos):
    """Path tricks: 400; worker not called."""
    response = client.post("/video/gop-compare", params={
        "video": name, "combinations": json.dumps(GOP_COMBOS)
    })
    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid video name"}
    mock_get_client.return_value.gop_encode_video.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_video_gop_compare_worker_failure_is_generic(mock_get_client, videos):
    """Worker failure on any combination: 502 with a fixed message."""
    mock_get_client.return_value.gop_encode_video.side_effect = RuntimeError(
        "FFmpeg /video/gop-encode failed: HTTP 500 /data/video_gop_x.mp4")
    response = client.post("/video/gop-compare", params={
        "video": "clip.mp4", "combinations": json.dumps(GOP_COMBOS)
    })
    assert response.status_code == 502
    # The endpoint includes the combination in the error message
    assert "Video GOP encode failed" in response.json()["detail"]
    assert "g=12" in response.json()["detail"]
    assert "bf=0" in response.json()["detail"]


def test_ffmpeg_client_gop_encode_video_without_service_url(monkeypatch, tmp_path):
    """No FFMPEG_SERVICE_URL: the client raises instead of calling anything."""
    from services.ffmpeg_client import FFmpegClient
    monkeypatch.delenv("FFMPEG_SERVICE_URL", raising=False)
    with pytest.raises(RuntimeError):
        FFmpegClient(shared_data_dir=str(tmp_path)).gop_encode_video("clip.mp4", 12, 2)


@pytest.mark.parametrize("status,body,write_output,ok", [
    (200, {"success": True, **GOP_ENCODE_FAKE_RESPONSE}, True, True),
    (200, {"success": True}, False, False),
    (200, {"success": True, "total_frames": "x"}, False, False),
    (200, {"success": False, **GOP_ENCODE_FAKE_RESPONSE}, False, False),
    (404, {"success": False, "error": "Input video not found"}, False, False),
    (200, ["not", "a", "dict"], False, False),
    (200, ValueError("no JSON"), False, False),
])
def test_ffmpeg_client_gop_encode_video_calls_worker(tmp_path, status, body, write_output, ok):
    """The client sends only names and numbers; on failure no file is left."""
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))

    def fake_post(url, json, timeout):
        assert url == "http://ffmpeg:8080/video/gop-encode"
        assert json["input_video"] == "clip.mp4"
        assert json["g"] == 12
        assert json["bf"] == 2
        assert json["start"] == 0
        assert json["duration"] == 3
        assert timeout == FFmpegClient.VIDEO_HTTP_TIMEOUT_S
        assert json["output_file"].endswith(".mp4") and "/" not in json["output_file"]
        if write_output:
            (tmp_path / json["output_file"]).write_bytes(b"mp4")
        response = MagicMock(status_code=status)
        if isinstance(body, Exception):
            response.json.side_effect = body
        else:
            response.json.return_value = body
        return response

    with patch("services.ffmpeg_client.requests.post", side_effect=fake_post):
        if ok:
            out_path, result = fc.gop_encode_video("clip.mp4", 12, 2, 0, 3)
            assert out_path.read_bytes() == b"mp4"
            assert result["total_frames"] == 75
        else:
            with pytest.raises(RuntimeError):
                fc.gop_encode_video("clip.mp4", 12, 2, 0, 3)
            assert list(tmp_path.iterdir()) == []


def test_ffmpeg_client_gop_encode_video_unreachable(tmp_path):
    """Connection errors become RuntimeError."""
    import requests as real_requests
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))
    with patch("services.ffmpeg_client.requests.post",
               side_effect=real_requests.ConnectionError("down")):
        with pytest.raises(RuntimeError):
            fc.gop_encode_video("clip.mp4", 12, 2)


# ============================================================
# S2 Ex 10: GET /video/audio-tracks
# ============================================================

AUDIO_TRACKS_RESPONSE = {
    "success": True,
    "audio_track_count": 3,
    "audio_tracks": [
        {"index": 1, "codec": "aac", "sample_rate_hz": 48000, "channels": 1, "channel_layout": "mono", "bit_rate_kbps": 96.0},
        {"index": 2, "codec": "mp3", "sample_rate_hz": 48000, "channels": 2, "channel_layout": "stereo", "bit_rate_kbps": 96.0},
        {"index": 3, "codec": "ac3", "sample_rate_hz": 48000, "channels": 6, "channel_layout": "5.1", "bit_rate_kbps": 384.0},
    ],
}


@patch(VIDEO_CLIENT_PATCH)
def test_video_audio_tracks_success(mock_get_client, videos):
    """Audio tracks endpoint returns audio_track_count and list of audio tracks."""
    mock_get_client.return_value.get_video_audio_tracks.return_value = {
        "audio_track_count": 3,
        "audio_tracks": [
            {"index": 1, "codec": "aac", "sample_rate_hz": 48000, "channels": 1, "channel_layout": "mono", "bit_rate_kbps": 96.0},
            {"index": 2, "codec": "mp3", "sample_rate_hz": 48000, "channels": 2, "channel_layout": "stereo", "bit_rate_kbps": 96.0},
            {"index": 3, "codec": "ac3", "sample_rate_hz": 48000, "channels": 6, "channel_layout": "5.1", "bit_rate_kbps": 384.0},
        ],
    }
    response = client.get("/video/audio-tracks", params={"video": "clip.mp4"})
    assert response.status_code == 200
    body = response.json()
    assert body["filename"] == "clip.mp4"
    assert body["audio_track_count"] == 3
    assert len(body["audio_tracks"]) == 3
    assert body["audio_tracks"][0] == {"index": 1, "codec": "aac", "sample_rate_hz": 48000, "channels": 1, "channel_layout": "mono", "bit_rate_kbps": 96.0}
    assert body["audio_tracks"][1] == {"index": 2, "codec": "mp3", "sample_rate_hz": 48000, "channels": 2, "channel_layout": "stereo", "bit_rate_kbps": 96.0}
    assert body["audio_tracks"][2] == {"index": 3, "codec": "ac3", "sample_rate_hz": 48000, "channels": 6, "channel_layout": "5.1", "bit_rate_kbps": 384.0}
    mock_get_client.return_value.get_video_audio_tracks.assert_called_once_with("clip.mp4")


@patch(VIDEO_CLIENT_PATCH)
def test_video_audio_tracks_empty(mock_get_client, videos):
    """Video with no audio tracks: audio_track_count=0, audio_tracks=[]."""
    mock_get_client.return_value.get_video_audio_tracks.return_value = {
        "audio_track_count": 0,
        "audio_tracks": [],
    }
    response = client.get("/video/audio-tracks", params={"video": "clip.mp4"})
    assert response.status_code == 200
    body = response.json()
    assert body["audio_track_count"] == 0
    assert body["audio_tracks"] == []


@patch(VIDEO_CLIENT_PATCH)
def test_video_audio_tracks_unknown_and_invalid_video(mock_get_client, videos):
    """Unknown video: 404; path tricks: 400; missing param: 422; worker not called."""
    response = client.get("/video/audio-tracks", params={"video": "missing.mp4"})
    assert response.status_code == 404 and response.json() == {"detail": "Video not found"}
    for bad in ("../secret.mp4", "notes.txt"):
        response = client.get("/video/audio-tracks", params={"video": bad})
        assert response.status_code == 400
    assert client.get("/video/audio-tracks").status_code == 422
    mock_get_client.return_value.get_video_audio_tracks.assert_not_called()


@patch(VIDEO_CLIENT_PATCH)
def test_video_audio_tracks_worker_failure_is_generic(mock_get_client, videos):
    """Worker failure: 502 with a fixed message, no internal details."""
    mock_get_client.return_value.get_video_audio_tracks.side_effect = RuntimeError(
        "FFmpeg /video/audio-tracks failed: HTTP 500 /videos/clip.mp4")
    response = client.get("/video/audio-tracks", params={"video": "clip.mp4"})
    assert response.status_code == 502
    assert response.json() == {"detail": "Video audio tracks failed"}


def test_ffmpeg_client_get_video_audio_tracks_without_service_url(monkeypatch, tmp_path):
    """No FFMPEG_SERVICE_URL: the client raises instead of calling anything."""
    from services.ffmpeg_client import FFmpegClient
    monkeypatch.delenv("FFMPEG_SERVICE_URL", raising=False)
    with pytest.raises(RuntimeError):
        FFmpegClient(shared_data_dir=str(tmp_path)).get_video_audio_tracks("clip.mp4")


@pytest.mark.parametrize("status,body,ok", [
    (200, {"success": True, "audio_track_count": 2, "audio_tracks": [{"index": 1, "codec": "aac", "sample_rate_hz": 48000, "channels": 1, "channel_layout": "mono", "bit_rate_kbps": 96.0}, {"index": 2, "codec": "ac3", "sample_rate_hz": 48000, "channels": 6, "channel_layout": "5.1", "bit_rate_kbps": 384.0}]}, True),
    (200, {"success": True}, False),                   # missing fields
    (200, {"success": True, "audio_track_count": "x", "audio_tracks": []}, False),  # audio_track_count not int
    (200, {"success": True, "audio_track_count": 1, "audio_tracks": "not a list"}, False),
    (200, {"success": False, "audio_track_count": 2, "audio_tracks": []}, False),
    (404, {"success": False, "error": "Input video not found"}, False),
    (200, ["not", "a", "dict"], False),
    (200, ValueError("no JSON"), False),
])
def test_ffmpeg_client_get_video_audio_tracks_calls_worker(tmp_path, status, body, ok):
    """The client sends only the video name; anything but the expected structure raises."""
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))

    def fake_post(url, json, timeout):
        assert url == "http://ffmpeg:8080/video/audio-tracks"
        assert json == {"input_video": "clip.mp4"}
        response = MagicMock(status_code=status)
        if isinstance(body, Exception):
            response.json.side_effect = body
        else:
            response.json.return_value = body
        return response

    with patch("services.ffmpeg_client.requests.post", side_effect=fake_post):
        if ok:
            result = fc.get_video_audio_tracks("clip.mp4")
            assert result["audio_track_count"] == 2
            assert len(result["audio_tracks"]) == 2
        else:
            with pytest.raises(RuntimeError):
                fc.get_video_audio_tracks("clip.mp4")
    assert list(tmp_path.iterdir()) == []      # nothing written to the shared dir


def test_ffmpeg_client_get_video_audio_tracks_unreachable(tmp_path):
    """Connection errors become RuntimeError."""
    import requests as real_requests
    from services.ffmpeg_client import FFmpegClient
    fc = FFmpegClient(base_url="http://ffmpeg:8080", shared_data_dir=str(tmp_path))
    with patch("services.ffmpeg_client.requests.post",
               side_effect=real_requests.ConnectionError("down")):
        with pytest.raises(RuntimeError):
            fc.get_video_audio_tracks("clip.mp4")
