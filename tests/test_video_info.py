"""Unit tests for services/video_info.py (S2 Ex 4): ffprobe JSON -> summary.

Canned ffprobe output only, no ffmpeg needed.
"""
import copy

import pytest

from services.video_info import (format_level, kbps, parse_rate, streams_of,
                                 summarize_probe, to_float, to_int)

# Shape of `ffprobe -print_format json -show_format -show_streams` on an
# H.264 + AAC .mov (values like Big Buck Bunny 720p), plus cover art.
CANNED_PROBE = {
    "streams": [
        {"index": 0, "codec_name": "h264", "codec_long_name": "H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10",
         "profile": "Main", "codec_type": "video", "width": 1280, "height": 720,
         "display_aspect_ratio": "16:9", "pix_fmt": "yuv420p", "level": 31,
         "color_range": "tv", "color_space": "bt709", "color_transfer": "bt709",
         "color_primaries": "bt709",
         "r_frame_rate": "24/1", "avg_frame_rate": "24/1",
         "duration": "596.458333", "bit_rate": "5000000", "nb_frames": "14315",
         "disposition": {"default": 1, "attached_pic": 0}},
        {"index": 1, "codec_name": "aac", "codec_long_name": "AAC (Advanced Audio Coding)",
         "profile": "LC", "codec_type": "audio", "sample_rate": "48000",
         "channels": 2, "channel_layout": "stereo", "bit_rate": "448000",
         "duration": "596.458333"},
        {"index": 2, "codec_name": "ac3", "codec_type": "audio",
         "sample_rate": "48000", "channels": 6, "channel_layout": "5.1(side)"},
        {"index": 3, "codec_name": "mjpeg", "codec_type": "video", "width": 300, "height": 300,
         "disposition": {"attached_pic": 1}},
    ],
    "format": {"nb_streams": 4, "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
               "format_long_name": "QuickTime / MOV", "duration": "596.458333",
               "size": "416751190", "bit_rate": "5589574"},
}


def test_summarize_full_probe():
    """All requested fields are extracted and converted."""
    info = summarize_probe(CANNED_PROBE)
    assert info["container"] == {
        "format_name": "mov,mp4,m4a,3gp,3g2,mj2", "format_long_name": "QuickTime / MOV",
        "duration_s": 596.458333, "size_bytes": 416751190,
        "bit_rate_kbps": 5589.6, "nb_streams": 4,
    }
    video = info["video"]
    assert video["index"] == 0
    assert (video["codec"], video["profile"], video["level"]) == ("h264", "Main", "3.1")
    assert (video["width"], video["height"], video["fps"]) == (1280, 720, 24.0)
    assert (video["pix_fmt"], video["bit_rate_kbps"], video["nb_frames"]) == ("yuv420p", 5000.0, 14315)
    assert (video["color_space"], video["color_range"]) == ("bt709", "tv")
    assert [a["codec"] for a in info["audio"]] == ["aac", "ac3"]
    aac, ac3 = info["audio"]
    assert aac == {"index": 1, "codec": "aac", "codec_long_name": "AAC (Advanced Audio Coding)",
                   "profile": "LC", "channels": 2, "channel_layout": "stereo",
                   "sample_rate_hz": 48000, "bit_rate_kbps": 448.0, "duration_s": 596.458333}
    assert (ac3["channels"], ac3["channel_layout"], ac3["bit_rate_kbps"]) == (6, "5.1(side)", None)


def test_cover_art_is_not_the_video_stream():
    """An attached picture listed before the real video is skipped."""
    probe = copy.deepcopy(CANNED_PROBE)
    probe["streams"].insert(0, probe["streams"].pop())   # cover art first
    assert summarize_probe(probe)["video"]["codec"] == "h264"


def test_missing_fields_are_null():
    """A stream with only a codec_type: every field None, no exception."""
    info = summarize_probe({"streams": [{"codec_type": "video"}, {"codec_type": "audio"}],
                            "format": {}})
    assert set(info["video"].values()) == {None}
    assert set(info["audio"][0].values()) == {None}
    assert info["container"]["nb_streams"] == 2    # counted from the stream list
    assert info["container"]["duration_s"] is None


@pytest.mark.parametrize("probe", [{}, None, [], "text", {"streams": "x", "format": []},
                                   {"streams": [None, 3, "s"], "format": None}])
def test_garbage_probe_never_crashes(probe):
    """Unusable input: empty summary instead of an exception."""
    info = summarize_probe(probe)
    assert info["video"] is None and info["audio"] == []
    assert info["container"]["nb_streams"] == 0


def test_unknown_and_odd_values():
    """"unknown", -99 level, 0/0 rates, non-numeric strings -> None."""
    info = summarize_probe({"streams": [{
        "codec_type": "video", "codec_name": "h264", "profile": "unknown",
        "level": -99, "avg_frame_rate": "0/0", "r_frame_rate": "0/0",
        "bit_rate": "N/A", "nb_frames": "N/A", "width": "wide", "pix_fmt": 42,
    }]})
    video = info["video"]
    for key in ("profile", "level", "fps", "bit_rate_kbps", "nb_frames", "width", "pix_fmt"):
        assert video[key] is None, key


def test_fps_falls_back_to_r_frame_rate():
    """avg_frame_rate 0/0 (unknown) -> r_frame_rate is used."""
    info = summarize_probe({"streams": [{"codec_type": "video",
                                         "avg_frame_rate": "0/0",
                                         "r_frame_rate": "30000/1001"}]})
    assert info["video"]["fps"] == 29.97


@pytest.mark.parametrize("text,expected", [
    ("24/1", 24.0), ("30000/1001", 29.97), ("24000/1001", 23.976), ("25", 25.0),
    ("0/0", None), ("1/0", None), ("0/1", None), ("-25/1", None), ("25/-1", None),
    ("", None), ("/", None), ("a/b", None), ("1/2/3", None), ("nan", None),
    ("inf", None), ("__import__('os')/1", None), (None, None), (25, None),
])
def test_parse_rate(text, expected):
    """Fractions parsed safely (no eval); anything odd is None."""
    assert parse_rate(text) == expected


@pytest.mark.parametrize("codec,level,expected", [
    ("h264", 31, "3.1"), ("h264", 40, "4.0"), ("h264", 51, "5.1"), ("h264", 9, "1b"),
    ("h264", "31", "3.1"), ("hevc", 93, "3.1"), ("hevc", 120, "4"), ("hevc", 153, "5.1"),
    ("vp9", 30, "30"), ("h264", -99, None), ("h264", None, None), ("h264", True, None),
])
def test_format_level(codec, level, expected):
    """H.264 level_idc / 10, HEVC general_level_idc / 30, unknown -> None."""
    assert format_level(codec, level) == expected


def test_number_helpers():
    """to_int / to_float / kbps accept ffprobe's numeric strings only."""
    assert to_int("1234") == 1234 and to_int(7) == 7
    assert to_int("1.5") is None and to_int(True) is None and to_int(None) is None
    assert to_float("10.5") == 10.5 and to_float(3) == 3.0
    assert to_float("N/A") is None and to_float("inf") is None and to_float([1]) is None
    assert kbps("128000") == 128.0 and kbps("0") is None and kbps(None) is None


def test_streams_of():
    """Only dict entries of a list are returned (reused for track counting)."""
    assert len(streams_of(CANNED_PROBE)) == 4
    assert streams_of({"streams": [{"a": 1}, None]}) == [{"a": 1}]
    assert streams_of(None) == []
