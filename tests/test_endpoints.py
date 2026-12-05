"""API endpoint tests using FastAPI TestClient.

Covers all endpoints: health, color, image/resize, image/chroma, jpeg/encode, battle.
"""
import io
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
