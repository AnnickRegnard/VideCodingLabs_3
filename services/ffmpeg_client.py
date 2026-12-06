"""FFmpeg HTTP client for communicating with the ffmpeg container.

Provides a clean interface for the API to call the FFmpeg worker service.
Falls back to local processing when FFMPEG_SERVICE_URL is not set.
"""
import os
import uuid
import requests
import tempfile
import shutil
from pathlib import Path
from typing import Optional, Tuple, Dict, Any
import numpy as np
from PIL import Image


# ============================================================
# S2 source videos (./videos mounted read-only at /videos)
# ============================================================

# Must match VIDEO_EXTENSIONS in ffmpeg_worker.py
VIDEO_EXTENSIONS = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v")


def videos_dir() -> Path:
    """Directory with the source videos, read at call time (tests override it)."""
    return Path(os.environ.get("VIDEOS_DIR", "/videos"))


def list_videos() -> list:
    """Names and sizes of the video files directly inside videos_dir()."""
    base = videos_dir()
    if not base.is_dir():
        return []
    videos = []
    for entry in sorted(base.iterdir()):
        if entry.name.startswith(".") or not entry.name.lower().endswith(VIDEO_EXTENSIONS):
            continue
        if resolve_video(entry.name, must_exist=False) is None or not entry.is_file():
            continue   # e.g. a symlink pointing outside the directory
        videos.append({"name": entry.name, "size_bytes": entry.stat().st_size})
    return videos


def resolve_video(name: str, must_exist: bool = True) -> Optional[Path]:
    """Path of a source video given by plain file name, or None if invalid.

    Same rules as safe_path() in the worker: no absolute paths, no directory
    parts, no '..', a video extension, and the resolved path (symlinks
    followed) directly inside videos_dir(). With must_exist, a name that is
    valid but not an existing file raises FileNotFoundError.
    """
    if not isinstance(name, str) or not name or name in (".", ".."):
        return None
    if "/" in name or "\\" in name or "\x00" in name or os.path.isabs(name):
        return None
    if not name.lower().endswith(VIDEO_EXTENSIONS):
        return None
    base = videos_dir().resolve()
    path = (base / name).resolve()
    if path.parent != base:
        return None
    if must_exist and not path.is_file():
        raise FileNotFoundError(name)
    return path


class FFmpegClient:
    """Client for communicating with the FFmpeg HTTP worker service."""

    def __init__(self, base_url: Optional[str] = None, shared_data_dir: Optional[str] = None):
        """Initialize the FFmpeg client.

        Args:
            base_url: Base URL of the FFmpeg service (e.g., http://ffmpeg:8080).
                     If None, reads from FFMPEG_SERVICE_URL env var.
            shared_data_dir: Shared data directory path. If None, reads from
                           SHARED_DATA_DIR env var or defaults to /data.
        """
        self.base_url = base_url or os.environ.get("FFMPEG_SERVICE_URL")
        self.shared_data_dir = Path(shared_data_dir or os.environ.get("SHARED_DATA_DIR", "/data"))

        # Ensure shared data directory exists
        self.shared_data_dir.mkdir(parents=True, exist_ok=True)

    def is_available(self) -> bool:
        """Check if FFmpeg service is configured and reachable."""
        if not self.base_url:
            return False
        try:
            response = requests.get(f"{self.base_url}/health", timeout=2)
            return response.status_code == 200
        except Exception:
            return False

    def ffmpeg_version(self) -> str:
        """Return the ffmpeg version reported by the worker's GET /version.

        Raises:
            RuntimeError: worker not configured, unreachable or failing.
        """
        if not self.base_url:
            raise RuntimeError("FFMPEG_SERVICE_URL is not set")
        try:
            response = requests.get(f"{self.base_url}/version", timeout=10)
            result = response.json()
        except (requests.RequestException, ValueError) as e:
            raise RuntimeError(f"FFmpeg worker /version unreachable: {e}") from e
        version = result.get("ffmpeg_version") if isinstance(result, dict) else None
        if response.status_code != 200 or not result.get("success") \
                or not isinstance(version, str):
            raise RuntimeError(f"FFmpeg worker /version failed: HTTP {response.status_code}")
        return version

    # Longer than VIDEO_FFMPEG_TIMEOUT_S (90 s) in the worker, so the worker
    # always answers (success or timeout failure) before the client gives up
    VIDEO_HTTP_TIMEOUT_S = 120

    def resize_video(self, video: str, width: int, height: int,
                     start: int = 0, duration: int = 10) -> Path:
        """Re-encode a segment of a source video at width x height (S2 Ex 2).

        Calls the worker's fixed /video/resize operation. The output MP4 is
        written to the shared data dir under a uuid name; the caller must
        delete the returned file when done. On failure no file is left.

        Raises:
            RuntimeError: worker not configured, unreachable or failing.
        """
        if not self.base_url:
            raise RuntimeError("FFMPEG_SERVICE_URL is not set")
        output_filename = f"video_resize_{uuid.uuid4().hex}.mp4"
        output_path = self.shared_data_dir / output_filename
        try:
            response = requests.post(
                f"{self.base_url}/video/resize",
                json={"input_video": video, "output_file": output_filename,
                      "width": width, "height": height,
                      "start": start, "duration": duration},
                timeout=self.VIDEO_HTTP_TIMEOUT_S,
            )
            try:
                result = response.json()
            except ValueError:
                result = {}
            if response.status_code != 200 or not result.get("success"):
                raise RuntimeError(f"FFmpeg /video/resize failed: HTTP "
                                   f"{response.status_code} {result.get('error')}")
            if not output_path.is_file() or output_path.stat().st_size == 0:
                raise RuntimeError("FFmpeg /video/resize produced no output")
            return output_path
        except requests.RequestException as e:
            self._cleanup(output_filename)
            raise RuntimeError(f"FFmpeg worker /video/resize unreachable: {e}") from e
        except Exception:
            self._cleanup(output_filename)
            raise

    def chroma_video(self, video: str, subsampling: str,
                     start: int = 0, duration: int = 10) -> Tuple[Path, Dict[str, Any]]:
        """Re-encode a segment of a source video with a chroma subsampling (S2 Ex 3).

        Calls the worker's fixed /video/chroma operation (subsampling is
        "4:4:4", "4:2:2" or "4:2:0", checked again by the worker). Returns
        the output MP4 path in the shared data dir (the caller must delete
        it) and the worker's probe of it: pix_fmt, width, height, frames,
        duration, size_bytes. On failure no file is left.

        Raises:
            RuntimeError: worker not configured, unreachable or failing.
        """
        if not self.base_url:
            raise RuntimeError("FFMPEG_SERVICE_URL is not set")
        output_filename = f"video_chroma_{uuid.uuid4().hex}.mp4"
        output_path = self.shared_data_dir / output_filename
        try:
            response = requests.post(
                f"{self.base_url}/video/chroma",
                json={"input_video": video, "output_file": output_filename,
                      "subsampling": subsampling,
                      "start": start, "duration": duration},
                timeout=self.VIDEO_HTTP_TIMEOUT_S,
            )
            try:
                result = response.json()
            except ValueError:
                result = {}
            if response.status_code != 200 or not result.get("success"):
                raise RuntimeError(f"FFmpeg /video/chroma failed: HTTP "
                                   f"{response.status_code} {result.get('error')}")
            if not output_path.is_file() or output_path.stat().st_size == 0:
                raise RuntimeError("FFmpeg /video/chroma produced no output")
            keys = ("pix_fmt", "width", "height", "frames", "duration", "size_bytes")
            info = {key: result.get(key) for key in keys}
            if None in info.values():
                raise RuntimeError("FFmpeg /video/chroma returned no probe data")
            return output_path, info
        except requests.RequestException as e:
            self._cleanup(output_filename)
            raise RuntimeError(f"FFmpeg worker /video/chroma unreachable: {e}") from e
        except Exception:
            self._cleanup(output_filename)
            raise

    # The worker's /video/bbb-container runs up to 5 ffmpeg/ffprobe steps
    # (worst case ~225 s, BBB_* constants in ffmpeg_worker.py); wait longer
    BBB_HTTP_TIMEOUT_S = 300

    def bbb_container(self, video: str, start: int = 0) -> Path:
        """20 s cut of a source video packaged with 3 audio tracks (S2 Ex 5).

        Calls the worker's fixed /video/bbb-container operation: video cut
        with x264, audio exported as AAC mono, MP3 stereo 96k and AC3, all
        muxed into one MP4 (stream copy). The worker deletes its intermediate
        files. Returns the output MP4 in the shared data dir (the caller must
        delete it); on failure no file is left.

        Raises:
            RuntimeError: worker not configured, unreachable or failing.
        """
        if not self.base_url:
            raise RuntimeError("FFMPEG_SERVICE_URL is not set")
        output_filename = f"video_bbb_{uuid.uuid4().hex}.mp4"
        output_path = self.shared_data_dir / output_filename
        try:
            response = requests.post(
                f"{self.base_url}/video/bbb-container",
                json={"input_video": video, "output_file": output_filename,
                      "start": start},
                timeout=self.BBB_HTTP_TIMEOUT_S,
            )
            try:
                result = response.json()
            except ValueError:
                result = {}
            if response.status_code != 200 or not result.get("success"):
                raise RuntimeError(f"FFmpeg /video/bbb-container failed: HTTP "
                                   f"{response.status_code} {result.get('error')}")
            if not output_path.is_file() or output_path.stat().st_size == 0:
                raise RuntimeError("FFmpeg /video/bbb-container produced no output")
            return output_path
        except requests.RequestException as e:
            self._cleanup(output_filename)
            raise RuntimeError(f"FFmpeg worker /video/bbb-container unreachable: {e}") from e
        except Exception:
            self._cleanup(output_filename)
            raise

    def _save_temp_image(self, img_array: np.ndarray, prefix: str = "input") -> str:
        """Save image array to shared data directory, return filename."""
        filename = f"{prefix}_{uuid.uuid4().hex}.png"
        filepath = self.shared_data_dir / filename
        img = Image.fromarray(img_array.astype(np.uint8))
        img.save(filepath, format="PNG")
        return filename

    def _load_temp_image(self, filename: str) -> np.ndarray:
        """Load image from shared data directory."""
        filepath = self.shared_data_dir / filename
        img = Image.open(filepath)
        if img.mode != "RGB":
            img = img.convert("RGB")
        return np.array(img)

    def _cleanup(self, *filenames: str):
        """Remove temporary files from shared data directory."""
        for filename in filenames:
            filepath = self.shared_data_dir / filename
            try:
                filepath.unlink(missing_ok=True)
            except Exception:
                pass  # Ignore cleanup errors

    def resize(self, img_array: np.ndarray, scale: int) -> np.ndarray:
        """Resize image using FFmpeg service or local fallback.

        Args:
            img_array: Input image as numpy array (H, W, 3) RGB.
            scale: Downscale factor.

        Returns:
            Resized image as numpy array.
        """
        if self.is_available():
            return self._resize_remote(img_array, scale)
        else:
            return self._resize_local(img_array, scale)

    def _resize_remote(self, img_array: np.ndarray, scale: int) -> np.ndarray:
        """Resize via FFmpeg HTTP service."""
        input_filename = self._save_temp_image(img_array, "resize_in")
        output_filename = f"resize_out_{uuid.uuid4().hex}.png"

        try:
            response = requests.post(
                f"{self.base_url}/resize",
                json={
                    "input_file": input_filename,
                    "output_file": output_filename,
                    "scale": scale
                },
                timeout=30
            )
            response.raise_for_status()
            result = response.json()

            if not result.get("success"):
                raise RuntimeError(f"FFmpeg resize failed: {result.get('stderr', result.get('error'))}")

            output_array = self._load_temp_image(output_filename)
            return output_array

        finally:
            self._cleanup(input_filename, output_filename)

    def _resize_local(self, img_array: np.ndarray, scale: int) -> np.ndarray:
        """Local fallback using Pillow."""
        h, w = img_array.shape[:2]
        new_h, new_w = h // scale, w // scale
        if new_h == 0 or new_w == 0:
            raise ValueError("Scale too large for image dimensions")

        img = Image.fromarray(img_array)
        resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        return np.array(resized)

    def chroma_subsampling(self, img_array: np.ndarray, subsampling: str) -> np.ndarray:
        """Apply chroma subsampling using FFmpeg service or local fallback.

        Args:
            img_array: Input image as numpy array (H, W, 3) RGB.
            subsampling: One of "4:4:4", "4:2:2", "4:2:0".

        Returns:
            Processed image as numpy array.
        """
        if self.is_available():
            return self._chroma_remote(img_array, subsampling)
        else:
            return self._chroma_local(img_array, subsampling)

    def _chroma_remote(self, img_array: np.ndarray, subsampling: str) -> np.ndarray:
        """Chroma subsampling via FFmpeg HTTP service."""
        input_filename = self._save_temp_image(img_array, "chroma_in")
        output_filename = f"chroma_out_{uuid.uuid4().hex}.png"

        try:
            response = requests.post(
                f"{self.base_url}/chroma",
                json={
                    "input_file": input_filename,
                    "output_file": output_filename,
                    "subsampling": subsampling
                },
                timeout=30
            )
            response.raise_for_status()
            result = response.json()

            if not result.get("success"):
                raise RuntimeError(f"FFmpeg chroma failed: {result.get('stderr', result.get('error'))}")

            output_array = self._load_temp_image(output_filename)
            return output_array

        finally:
            self._cleanup(input_filename, output_filename)

    def _chroma_local(self, img_array: np.ndarray, subsampling: str) -> np.ndarray:
        """Local fallback using ColorTranslator."""
        from services.color import ColorTranslator

        def _chroma_subsample_upsample(channel: np.ndarray, mode: str) -> np.ndarray:
            h, w = channel.shape
            if mode == "4:4:4":
                return channel
            elif mode == "4:2:2":
                subsampled = channel[:, ::2]
                upsampled = np.repeat(subsampled, 2, axis=1)
                if upsampled.shape[1] > w:
                    upsampled = upsampled[:, :w]
                return upsampled
            elif mode == "4:2:0":
                subsampled = channel[::2, ::2]
                upsampled = np.repeat(np.repeat(subsampled, 2, axis=0), 2, axis=1)
                if upsampled.shape[0] > h:
                    upsampled = upsampled[:h, :]
                if upsampled.shape[1] > w:
                    upsampled = upsampled[:, :w]
                return upsampled
            else:
                raise ValueError(f"Unknown subsampling mode: {mode}")

        ct = ColorTranslator(img_array)
        yuv = ct.rgb_to_yuv()

        y = yuv[:, :, 0]
        u = _chroma_subsample_upsample(yuv[:, :, 1], subsampling)
        v = _chroma_subsample_upsample(yuv[:, :, 2], subsampling)

        yuv_processed = np.dstack((y, u, v))
        ct2 = ColorTranslator(yuv_processed)
        return ct2.yuv_to_rgb()

    # ============================================================
    # Battle: JPEG vs JPEG2000
    # ============================================================

    # Longer than VIDEO_PROBE_TIMEOUT_S (15 s) in the worker
    PROBE_HTTP_TIMEOUT_S = 30

    def probe_video(self, video: str) -> Dict[str, Any]:
        """ffprobe a source video through the worker's /video/probe (S2 Ex 4).

        Returns ffprobe's JSON as {"format": {...}, "streams": [...]} (no file
        path in it). Parse it with services.video_info.summarize_probe.
        Nothing is written to the shared data dir.

        Raises:
            RuntimeError: worker not configured, unreachable or failing.
        """
        if not self.base_url:
            raise RuntimeError("FFMPEG_SERVICE_URL is not set")
        try:
            response = requests.post(f"{self.base_url}/video/probe",
                                     json={"input_video": video},
                                     timeout=self.PROBE_HTTP_TIMEOUT_S)
            result = response.json()
        except (requests.RequestException, ValueError) as e:
            raise RuntimeError(f"FFmpeg worker /video/probe unreachable: {e}") from e
        probe = result.get("probe") if isinstance(result, dict) else None
        # probe checked first: if it is a dict, result is a dict too
        if not isinstance(probe, dict) or response.status_code != 200 \
                or not result.get("success"):
            raise RuntimeError(f"FFmpeg /video/probe failed: HTTP {response.status_code}")
        return probe

    def get_video_tracks(self, video: str) -> Dict[str, Any]:
        """Get track information for a source video through the worker's /video/tracks (S2 Ex 6).

        Returns {"track_count": int, "tracks": [{"index": int, "type": str, "codec": str}, ...]}.
        Nothing is written to the shared data dir.

        Raises:
            RuntimeError: worker not configured, unreachable or failing.
        """
        if not self.base_url:
            raise RuntimeError("FFMPEG_SERVICE_URL is not set")
        try:
            response = requests.post(f"{self.base_url}/video/tracks",
                                     json={"input_video": video},
                                     timeout=self.PROBE_HTTP_TIMEOUT_S)
            result = response.json()
        except (requests.RequestException, ValueError) as e:
            raise RuntimeError(f"FFmpeg worker /video/tracks unreachable: {e}") from e
        if not isinstance(result, dict) or response.status_code != 200 \
                or not result.get("success"):
            raise RuntimeError(f"FFmpeg /video/tracks failed: HTTP {response.status_code}")
        track_count = result.get("track_count")
        tracks = result.get("tracks")
        if not isinstance(track_count, int) or not isinstance(tracks, list):
            raise RuntimeError("FFmpeg /video/tracks returned invalid data")
        return {"track_count": track_count, "tracks": tracks}

    def motion_vectors_video(self, video: str, start: int = 0, duration: int = 5) -> Path:
        """Generate a video visualizing macroblocks and motion vectors (S2 Ex 7).

        Calls the worker's fixed /video/motion-vectors operation.
        The output MP4 is written to the shared data dir under a uuid name;
        the caller must delete the returned file when done. On failure no file is left.

        Raises:
            RuntimeError: worker not configured, unreachable or failing.
        """
        if not self.base_url:
            raise RuntimeError("FFMPEG_SERVICE_URL is not set")
        output_filename = f"video_mv_{uuid.uuid4().hex}.mp4"
        output_path = self.shared_data_dir / output_filename
        try:
            response = requests.post(
                f"{self.base_url}/video/motion-vectors",
                json={"input_video": video, "output_file": output_filename,
                      "start": start, "duration": duration},
                timeout=self.VIDEO_HTTP_TIMEOUT_S,
            )
            try:
                result = response.json()
            except ValueError:
                result = {}
            if response.status_code != 200 or not result.get("success"):
                raise RuntimeError(f"FFmpeg /video/motion-vectors failed: HTTP "
                                   f"{response.status_code} {result.get('error')}")
            if not output_path.is_file() or output_path.stat().st_size == 0:
                raise RuntimeError("FFmpeg /video/motion-vectors produced no output")
            return output_path
        except requests.RequestException as e:
            self._cleanup(output_filename)
            raise RuntimeError(f"FFmpeg worker /video/motion-vectors unreachable: {e}") from e
        except Exception:
            self._cleanup(output_filename)
            raise

    def yuv_histogram_video(self, video: str, start: int = 0, duration: int = 5) -> Path:
        """Generate a video visualizing YUV histogram (S2 Ex 8).

        Calls the worker's fixed /video/yuv-histogram operation.
        The output MP4 is written to the shared data dir under a uuid name;
        the caller must delete the returned file when done. On failure no file is left.

        Raises:
            RuntimeError: worker not configured, unreachable or failing.
        """
        if not self.base_url:
            raise RuntimeError("FFMPEG_SERVICE_URL is not set")
        output_filename = f"video_yuv_hist_{uuid.uuid4().hex}.mp4"
        output_path = self.shared_data_dir / output_filename
        try:
            response = requests.post(
                f"{self.base_url}/video/yuv-histogram",
                json={"input_video": video, "output_file": output_filename,
                      "start": start, "duration": duration},
                timeout=self.VIDEO_HTTP_TIMEOUT_S,
            )
            try:
                result = response.json()
            except ValueError:
                result = {}
            if response.status_code != 200 or not result.get("success"):
                raise RuntimeError(f"FFmpeg /video/yuv-histogram failed: HTTP "
                                   f"{response.status_code} {result.get('error')}")
            if not output_path.is_file() or output_path.stat().st_size == 0:
                raise RuntimeError("FFmpeg /video/yuv-histogram produced no output")
            return output_path
        except requests.RequestException as e:
            self._cleanup(output_filename)
            raise RuntimeError(f"FFmpeg worker /video/yuv-histogram unreachable: {e}") from e
        except Exception:
            self._cleanup(output_filename)
            raise

    def get_video_gop(self, video: str, start: int = 0, duration: int = 3) -> Dict[str, Any]:
        """Inspect GOP structure of a source video through the worker's /video/gop (S2 Ex 9).

        Returns {"total_frames": int, "counts": {"I": int, "P": int, "B": int},
        "gop_pattern_sample": str, "frames": [{"index": int, "pict_type": str, "size_bytes": int}, ...]}.

        Raises:
            RuntimeError: worker not configured, unreachable or failing.
        """
        if not self.base_url:
            raise RuntimeError("FFMPEG_SERVICE_URL is not set")
        try:
            response = requests.post(f"{self.base_url}/video/gop",
                                     json={"input_video": video, "start": start, "duration": duration},
                                     timeout=self.PROBE_HTTP_TIMEOUT_S)
            result = response.json()
        except (requests.RequestException, ValueError) as e:
            raise RuntimeError(f"FFmpeg worker /video/gop unreachable: {e}") from e
        if not isinstance(result, dict) or response.status_code != 200 \
                or not result.get("success"):
            raise RuntimeError(f"FFmpeg /video/gop failed: HTTP {response.status_code}")
        total_frames = result.get("total_frames")
        counts = result.get("counts")
        gop_pattern_sample = result.get("gop_pattern_sample")
        frames = result.get("frames")
        if not isinstance(total_frames, int) or not isinstance(counts, dict) \
                or not isinstance(gop_pattern_sample, str) or not isinstance(frames, list):
            raise RuntimeError("FFmpeg /video/gop returned invalid data")
        return {
            "total_frames": total_frames,
            "counts": counts,
            "gop_pattern_sample": gop_pattern_sample,
            "frames": frames,
        }

    def gop_encode_video(self, video: str, g: int, bf: int,
                         start: int = 0, duration: int = 3) -> Tuple[Path, Dict[str, Any]]:
        """Encode a video segment with specific GOP parameters (S2 Ex 9).

        Calls the worker's fixed /video/gop-encode operation.
        Returns (output_path, result_dict) where result_dict contains:
        total_frames, counts, gop_pattern_sample, avg_size_I/P/B,
        total_size_bytes, frames.

        Raises:
            RuntimeError: worker not configured, unreachable or failing.
        """
        if not self.base_url:
            raise RuntimeError("FFMPEG_SERVICE_URL is not set")
        output_filename = f"video_gop_{uuid.uuid4().hex}.mp4"
        output_path = self.shared_data_dir / output_filename
        try:
            response = requests.post(
                f"{self.base_url}/video/gop-encode",
                json={"input_video": video, "output_file": output_filename,
                      "start": start, "duration": duration, "g": g, "bf": bf},
                timeout=self.VIDEO_HTTP_TIMEOUT_S,
            )
            try:
                result = response.json()
            except ValueError:
                result = {}
            if not isinstance(result, dict) or response.status_code != 200 \
                    or not result.get("success"):
                raise RuntimeError(f"FFmpeg /video/gop-encode failed: HTTP "
                                   f"{response.status_code} {result.get('error') if isinstance(result, dict) else ''}")
            if not output_path.is_file() or output_path.stat().st_size == 0:
                raise RuntimeError("FFmpeg /video/gop-encode produced no output")
            return output_path, {
                "total_frames": result.get("total_frames"),
                "counts": result.get("counts"),
                "gop_pattern_sample": result.get("gop_pattern_sample"),
                "avg_size_I": result.get("avg_size_I"),
                "avg_size_P": result.get("avg_size_P"),
                "avg_size_B": result.get("avg_size_B"),
                "total_size_bytes": result.get("total_size_bytes"),
                "frames": result.get("frames"),
            }
        except requests.RequestException as e:
            self._cleanup(output_filename)
            raise RuntimeError(f"FFmpeg worker /video/gop-encode unreachable: {e}") from e
        except Exception:
            self._cleanup(output_filename)
            raise

    def get_video_audio_tracks(self, video: str) -> Dict[str, Any]:
        """Get audio track information for a source video through the worker's /video/audio-tracks (S2 Ex 10).

        Returns {"audio_track_count": int, "audio_tracks": [{"index": int, "codec": str, 
        "sample_rate_hz": int, "channels": int, "channel_layout": str, "bit_rate_kbps": float}, ...]}.

        Raises:
            RuntimeError: worker not configured, unreachable or failing.
        """
        if not self.base_url:
            raise RuntimeError("FFMPEG_SERVICE_URL is not set")
        try:
            response = requests.post(f"{self.base_url}/video/audio-tracks",
                                     json={"input_video": video},
                                     timeout=self.PROBE_HTTP_TIMEOUT_S)
            result = response.json()
        except (requests.RequestException, ValueError) as e:
            raise RuntimeError(f"FFmpeg worker /video/audio-tracks unreachable: {e}") from e
        if not isinstance(result, dict) or response.status_code != 200 \
                or not result.get("success"):
            raise RuntimeError(f"FFmpeg /video/audio-tracks failed: HTTP {response.status_code}")
        audio_track_count = result.get("audio_track_count")
        audio_tracks = result.get("audio_tracks")
        if not isinstance(audio_track_count, int) or not isinstance(audio_tracks, list):
            raise RuntimeError("FFmpeg /video/audio-tracks returned invalid data")
        return {"audio_track_count": audio_track_count, "audio_tracks": audio_tracks}

    # The worker only offers fixed operations (Ex 10, A): the client sends
    # file names and numbers, never ffmpeg arguments.
    J2K_LEVEL_MAX = 100_000   # must match J2K_LEVEL_MAX in ffmpeg_worker.py

    def _worker_op(self, endpoint: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Call one fixed worker operation; raise RuntimeError on failure."""
        response = requests.post(f"{self.base_url}{endpoint}", json=payload, timeout=60)
        try:
            result = response.json()
        except ValueError:
            result = {}
        if response.status_code != 200 or not result.get("success"):
            raise RuntimeError(f"FFmpeg operation {endpoint} failed: "
                               f"{result.get('stderr') or result.get('error')}")
        return result

    def _get_file_size(self, filename: str) -> int:
        """Get file size in bytes from shared data directory."""
        filepath = self.shared_data_dir / filename
        return filepath.stat().st_size if filepath.exists() else 0

    def _compute_metrics(self, original_file: str, compressed_file: str) -> Tuple[float, float]:
        """Compute PSNR and SSIM between two images using FFmpeg.

        Args:
            original_file: File name of the original image in the shared data dir
            compressed_file: File name of the compressed image in the shared data dir

        Returns:
            Tuple of (psnr, ssim)
        """
        # The worker runs ffmpeg's psnr and ssim filters and parses them
        result = self._worker_op("/metrics", {"reference_file": original_file,
                                              "distorted_file": compressed_file})
        return float(result["psnr"]), float(result["ssim"])

    def _find_best_jpeg_quality(self, input_file: str, target_size: int,
                                run_id: str = None, created: list = None) -> Tuple[int, str, int]:
        """Find the JPEG quality (-q:v) that produces file size closest to target.

        Args:
            input_file: Input file name in the shared data dir
            target_size: Target file size in bytes

            run_id: Battle id used in every file name (Ex 10, G).
            created: List that receives every file name created, so the
                battle deletes exactly its own files.

        Returns:
            Tuple of (best_q, output_filename, output_size)
        """
        run_id = run_id or uuid.uuid4().hex
        created = created if created is not None else []
        best_q = 2
        best_size = 0
        best_output = ""
        min_diff = float('inf')

        # JPEG -q:v ranges from 2 (best) to 31 (worst)
        for q in range(2, 32):
            output_file = f"battle_{run_id}_jpeg_q{q}.jpg"
            created.append(output_file)
            try:
                self._worker_op("/encode/jpeg", {"input_file": input_file,
                                                 "output_file": output_file, "q": q})
                size = self._get_file_size(output_file)
                diff = abs(size - target_size)

                if diff < min_diff:
                    min_diff = diff
                    best_q = q
                    best_size = size
                    best_output = output_file

                # Early exit if we're very close
                if diff < target_size * 0.01:  # within 1%
                    break
            except Exception:
                # Clean up failed output
                self._cleanup(output_file)
                continue

        return best_q, best_output, best_size

    def _find_best_jpeg2000_compression(self, input_file: str, target_size: int, raw_size: int,
                                        run_id: str = None,
                                        created: list = None) -> Tuple[int, str, int]:
        """Find the JPEG2000 compression_level that produces file size closest to target.

        Args:
            input_file: Input file name in the shared data dir
            target_size: Target file size in bytes
            raw_size: Raw (uncompressed) image size in bytes

            run_id: Battle id used in every file name (Ex 10, G).
            created: List that receives every file name created.

        Returns:
            Tuple of (best_compression_level, output_filename, output_size)
        """
        run_id = run_id or uuid.uuid4().hex
        created = created if created is not None else []
        # Starting compression level: raw_size / target_size
        # (clamped to the range the worker accepts; only absurd targets such
        # as 1 byte are affected)
        start_level = min(max(1, round(raw_size / target_size)), self.J2K_LEVEL_MAX - 9)
        best_level = start_level
        best_size = 0
        best_output = ""
        min_diff = float('inf')

        # Search around the starting level
        search_range = range(max(1, start_level - 5), start_level + 10)

        for level in search_range:
            output_file = f"battle_{run_id}_j2k_l{level}.jp2"
            created.append(output_file)
            try:
                self._worker_op("/encode/jpeg2000", {"input_file": input_file,
                                                     "output_file": output_file,
                                                     "compression_level": level})
                size = self._get_file_size(output_file)
                diff = abs(size - target_size)

                if diff < min_diff:
                    min_diff = diff
                    best_level = level
                    best_size = size
                    best_output = output_file

                # Early exit if very close
                if diff < target_size * 0.01:
                    break
            except Exception:
                self._cleanup(output_file)
                continue

        return best_level, best_output, best_size

    def battle(self, img_array: np.ndarray, target_size_bytes: int) -> Dict[str, Any]:
        """Run JPEG vs JPEG2000 battle.

        Args:
            img_array: Input image as numpy array (H, W, 3) RGB.
            target_size_bytes: Target file size in bytes.

        Returns:
            Dict with battle results.
        """
        if not self.is_available():
            raise RuntimeError("FFmpeg service not available for battle")

        # Every file of this battle carries its own id and is recorded in
        # `created`, so concurrent battles never touch each other's files
        # (Ex 10, G). Before, the baseline was found with a glob over all
        # battles' baselines and cleanup globbed and deleted every battle's
        # files, which broke parallel battles (#27).
        run_id = uuid.uuid4().hex
        baseline_file = f"battle_{run_id}_baseline.png"
        created = [baseline_file]

        try:
            Image.fromarray(img_array.astype(np.uint8)).save(
                self.shared_data_dir / baseline_file, format="PNG")

            # Get raw size (baseline PNG size)
            raw_size = self._get_file_size(baseline_file)

            # Find best JPEG quality
            jpeg_q, jpeg_file, jpeg_size = self._find_best_jpeg_quality(
                baseline_file, target_size_bytes, run_id, created)

            # Find best JPEG2000 compression level
            j2k_level, j2k_file, j2k_size = self._find_best_jpeg2000_compression(
                baseline_file, target_size_bytes, raw_size, run_id, created
            )

            # Compute metrics for JPEG
            jpeg_psnr, jpeg_ssim = self._compute_metrics(baseline_file, jpeg_file)

            # Compute metrics for JPEG2000
            j2k_psnr, j2k_ssim = self._compute_metrics(baseline_file, j2k_file)

            # Determine winner (higher SSIM wins, tie-break with PSNR)
            if j2k_ssim > jpeg_ssim or (abs(j2k_ssim - jpeg_ssim) < 0.001 and j2k_psnr > jpeg_psnr):
                winner = "jpeg2000"
            else:
                winner = "jpeg"

            result = {
                "target_size_bytes": target_size_bytes,
                "jpeg": {
                    "size_bytes": jpeg_size,
                    "psnr": round(jpeg_psnr, 2),
                    "ssim": round(jpeg_ssim, 4),
                    "quality_param": jpeg_q
                },
                "jpeg2000": {
                    "size_bytes": j2k_size,
                    "psnr": round(j2k_psnr, 2),
                    "ssim": round(j2k_ssim, 4),
                    "quality_param": j2k_level
                },
                "winner": winner
            }

            return result

        finally:
            # Delete exactly the files this battle created, nothing else
            self._cleanup(*created)


def get_ffmpeg_client() -> FFmpegClient:
    """Create a new FFmpeg client instance with current environment variables.

    This function reads environment variables at call time (not import time),
    so it works correctly when environment variables are set at container runtime.
    """
    return FFmpegClient()