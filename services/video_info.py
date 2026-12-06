"""Turn ffprobe's JSON into a short, clean video description (S2 Ex 4).

Pure functions only (no I/O), so they can be unit-tested with canned ffprobe
output. The input is what `ffprobe -print_format json -show_format
-show_streams` prints (see the worker's /video/probe operation). Every field
that is missing or cannot be parsed becomes None: nothing here may raise on
odd ffprobe output.

ffprobe field names: https://ffmpeg.org/ffprobe.html and the JSON schema
https://github.com/FFmpeg/FFmpeg/blob/master/doc/ffprobe.xsd
"""
import math
from typing import Any, Dict, List, Optional


def to_int(value: Any) -> Optional[int]:
    """int from an int or a numeric string ("1234"), else None (bools rejected)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def to_float(value: Any) -> Optional[float]:
    """Finite float from a number or numeric string ("10.5"), else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        result = float(value)
    except ValueError:
        return None
    return result if math.isfinite(result) else None


def parse_rate(value: Any) -> Optional[float]:
    """Frame rate from an ffprobe fraction ("30000/1001", "24/1"), else None.

    Parsed by splitting on "/" and converting both parts to int: never eval.
    "0/0" (ffprobe's "unknown"), a zero or negative denominator/numerator and
    anything that is not a fraction give None. A plain number ("25") is
    accepted too. Rounded to 3 decimals (29.97, 23.976).
    """
    if not isinstance(value, str):
        return None
    if "/" not in value:
        rate = to_float(value)
        return round(rate, 3) if rate is not None and rate > 0 else None
    num_text, _, den_text = value.partition("/")
    num, den = to_int(num_text), to_int(den_text)
    if num is None or den is None or num <= 0 or den <= 0:
        return None
    return round(num / den, 3)


def kbps(bits_per_second: Any) -> Optional[float]:
    """Bitrate in kbit/s (1 decimal) from ffprobe's bit_rate in bit/s."""
    bps = to_int(bits_per_second)
    return round(bps / 1000, 1) if bps is not None and bps > 0 else None


def format_level(codec: Any, level: Any) -> Optional[str]:
    """Readable codec level, e.g. H.264 31 -> "3.1", HEVC 93 -> "3.1".

    ffprobe reports the raw level number: level_idc (10 x level) for H.264,
    general_level_idc (30 x level) for HEVC. Unknown (-99 or missing) is None;
    for other codecs the number is returned as text.
    """
    value = to_int(level)
    if value is None or value < 0:
        return None
    if codec == "h264":
        if value == 9:
            return "1b"                      # level_idc 9 means level 1b
        return f"{value // 10}.{value % 10}"
    if codec == "hevc":
        if value % 30 == 0:
            return str(value // 30)          # 120 -> "4"
        whole, rest = divmod(value, 30)
        return f"{whole}.{rest // 3}"        # 93 -> "3.1", 153 -> "5.1"
    return str(value)


def _text(value: Any) -> Optional[str]:
    """Non-empty string or None (ffprobe uses "unknown" for unset values)."""
    if isinstance(value, str) and value and value != "unknown":
        return value
    return None


def _video_stream(stream: Dict[str, Any]) -> Dict[str, Any]:
    """The relevant fields of one ffprobe video stream."""
    codec = _text(stream.get("codec_name"))
    return {
        "index": to_int(stream.get("index")),
        "codec": codec,
        "codec_long_name": _text(stream.get("codec_long_name")),
        "profile": _text(stream.get("profile")),
        "level": format_level(codec, stream.get("level")),
        "width": to_int(stream.get("width")),
        "height": to_int(stream.get("height")),
        "display_aspect_ratio": _text(stream.get("display_aspect_ratio")),
        # avg_frame_rate is the real average; r_frame_rate is the base rate
        # (they differ for variable frame rate video)
        "fps": parse_rate(stream.get("avg_frame_rate")) or parse_rate(stream.get("r_frame_rate")),
        "pix_fmt": _text(stream.get("pix_fmt")),
        "bit_rate_kbps": kbps(stream.get("bit_rate")),
        "nb_frames": to_int(stream.get("nb_frames")),
        "duration_s": to_float(stream.get("duration")),
        "color_range": _text(stream.get("color_range")),
        "color_space": _text(stream.get("color_space")),
        "color_transfer": _text(stream.get("color_transfer")),
        "color_primaries": _text(stream.get("color_primaries")),
    }


def _audio_stream(stream: Dict[str, Any]) -> Dict[str, Any]:
    """The relevant fields of one ffprobe audio stream."""
    return {
        "index": to_int(stream.get("index")),
        "codec": _text(stream.get("codec_name")),
        "codec_long_name": _text(stream.get("codec_long_name")),
        "profile": _text(stream.get("profile")),
        "channels": to_int(stream.get("channels")),
        "channel_layout": _text(stream.get("channel_layout")),
        "sample_rate_hz": to_int(stream.get("sample_rate")),
        "bit_rate_kbps": kbps(stream.get("bit_rate")),
        "duration_s": to_float(stream.get("duration")),
    }


def _is_cover_art(stream: Dict[str, Any]) -> bool:
    """True for an attached picture (cover art), which ffprobe lists as video."""
    disposition = stream.get("disposition")
    return isinstance(disposition, dict) and disposition.get("attached_pic") == 1


def streams_of(probe: Any) -> List[Dict[str, Any]]:
    """The stream objects of an ffprobe result (non-dict entries dropped).

    Shared with later exercises (e.g. counting tracks by codec_type).
    """
    streams = probe.get("streams") if isinstance(probe, dict) else None
    if not isinstance(streams, list):
        return []
    return [s for s in streams if isinstance(s, dict)]


def summarize_probe(probe: Any) -> Dict[str, Any]:
    """Clean summary of an ffprobe -show_format -show_streams JSON result.

    Returns {"container": {...}, "video": {...} or None, "audio": [...]}:
    - container: format name, duration (s), file size (bytes), overall
      bitrate (kbit/s), number of streams
    - video: the first video stream that is not cover art
    - audio: every audio stream
    Missing or unparsable values are None; never raises.
    """
    fmt = probe.get("format") if isinstance(probe, dict) else None
    if not isinstance(fmt, dict):
        fmt = {}
    streams = streams_of(probe)
    # nb_streams from the format section, else the streams actually listed
    nb_streams = to_int(fmt.get("nb_streams"))

    container = {
        "format_name": _text(fmt.get("format_name")),
        "format_long_name": _text(fmt.get("format_long_name")),
        "duration_s": to_float(fmt.get("duration")),
        "size_bytes": to_int(fmt.get("size")),
        "bit_rate_kbps": kbps(fmt.get("bit_rate")),
        "nb_streams": nb_streams if nb_streams is not None else len(streams),
    }

    video = next((_video_stream(s) for s in streams
                  if s.get("codec_type") == "video" and not _is_cover_art(s)), None)
    audio = [_audio_stream(s) for s in streams if s.get("codec_type") == "audio"]
    return {"container": container, "video": video, "audio": audio}
