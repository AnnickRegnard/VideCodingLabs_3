# Exercise 3 – Chroma subsampling: 4:4:4 vs 4:2:2 vs 4:2:0

## Command used

```powershell
curl.exe -X POST "http://127.0.0.1:8000/video/chroma/compare?video=big_buck_bunny_720p_h264.mov&duration=10"
```

The API calls the worker's fixed `/video/chroma` operation three times on the same
segment (first 10 s of `big_buck_bunny_720p_h264.mov`). Each encode runs, in the
ffmpeg container:

```text
ffmpeg -y -loglevel error -protocol_whitelist file -max_pixels 25000000 \
  -ss 0 -t 10 -i /videos/big_buck_bunny_720p_h264.mov \
  -map 0:v:0 -an \
  -c:v libx264 -preset veryfast -crf 23 -pix_fmt <yuv444p|yuv422p|yuv420p> \
  -movflags +faststart -write_tmcd 0 -fs 209715200 /data/video_chroma_<uuid>.mp4
```

Same CRF (23) and preset (veryfast) for every mode, no audio, so the file size is
the video stream only. The outputs were also downloaded one by one with
`POST /video/chroma` into `videos/bbb_chroma_444.mp4`, `_422.mp4`, `_420.mp4`
(gitignored); the sizes were byte-identical to the compare run.

## Setup

- Source: H.264 Main profile, 1280x720, **yuv420p**, 24 fps (ffprobe in the worker).
- Segment: 0–10 s, 240 frames.
- ffprobe of the outputs (worker container):

| Output | Profile (chosen by x264) | pix_fmt | Streams |
|--------|--------------------------|---------|---------|
| `bbb_chroma_444.mp4` | High 4:4:4 Predictive | yuv444p | video only |
| `bbb_chroma_422.mp4` | High 4:2:2 | yuv422p | video only |
| `bbb_chroma_420.mp4` | High | yuv420p | video only |

## Results

Raw size = width × height × bytes per pixel × frames = 1280 × 720 × (3 / 2 / 1.5) × 240.

| Mode | pix_fmt | Encoded size (bytes) | Bitrate (kbit/s) | Theoretical raw size (bytes) | Encoded ratio vs 4:4:4 | Raw ratio vs 4:4:4 |
|------|---------|---------------------:|-----------------:|-----------------------------:|-----------------------:|-------------------:|
| 4:4:4 | yuv444p | 1,362,651 | 1090.1 | 663,552,000 | 1.000 | 1.000 |
| 4:2:2 | yuv422p | 1,615,122 | 1292.1 | 442,368,000 | 1.185 | 0.667 |
| 4:2:0 | yuv420p | 1,487,398 | 1189.9 | 331,776,000 | 1.092 | 0.500 |

Timing (Docker Desktop, 2 CPUs for the worker): the whole compare call took
**6.7 s** (HTTP total); the three ffmpeg encodes took 2.57 s (4:4:4), 2.16 s (4:2:2)
and 1.76 s (4:2:0) in the worker log.

## Facts

- The raw sizes follow the sample count exactly: 3 : 2 : 1.5 bytes per pixel, i.e.
  1 : 0.667 : 0.5 relative to 4:4:4.
- The encoded sizes do **not** follow that ratio: relative to 4:4:4 they are
  1 : 1.185 : 1.092. With the same CRF, the 4:4:4 file is the smallest of the three
  and 4:2:2 the largest.
- Compression ratio (raw / encoded): 487 : 1 for 4:4:4, 274 : 1 for 4:2:2,
  223 : 1 for 4:2:0.
- CRF is a constant-quality target, not a constant size, and each pix_fmt uses a
  different H.264 profile, so the encoder's rate control is not identical across
  the three modes.
- The source is already 4:2:0. The 4:4:4 and 4:2:2 outputs are upsampled from it,
  so their extra chroma samples are interpolated and carry no chroma detail that
  was not already in the 4:2:0 source.
- Encoding time does follow the amount of data: 4:4:4 slowest, 4:2:0 fastest.

## Interpretation

The raw sizes behave exactly as the theory says (1 : 0.667 : 0.5), but the encoded sizes don't: 4:2:2 is 18.5% *larger* and 4:2:0 is 9.2% *larger* than 4:4:4. The main reason is that Big Buck Bunny is already stored in 4:2:0, so the 4:4:4 and 4:2:2 versions don't contain any extra colour information. Their extra chroma samples are just interpolated from the 4:2:0 source, which makes them very smooth and very predictable. H.264's prediction and transform turn that redundancy into almost no bits, so having more chroma samples barely costs anything. On top of that, each mode is encoded with a different H.264 profile (High 4:4:4, High 4:2:2, High), and CRF targets a constant *quality*, not a constant size, so x264's rate control does not spend bits the same way in the three cases. The ~9–18% differences reflect how the encoder handles each profile rather than real chroma content. The lesson is that subsampling only saves space when the source actually has full-resolution chroma. With a 4:2:0 source, converting to 4:4:4 or 4:2:2 adds samples but not detail. To measure the real effect of subsampling, I would need a 4:4:4 source (e.g. a lossless or camera-raw clip) and encode it down to each format. Visually I could not see any difference between the three outputs in VLC, as expected, since they all come from the same 4:2:0 colour.