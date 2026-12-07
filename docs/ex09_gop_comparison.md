# Exercise 9: GOP Explorer - Comparison Results

Comparison of 3-second segment of `bbb_20s.mp4` encoded with different GOP parameters.

## Raw Data
See [docs/ex09_gop_comparison.json](ex09_gop_comparison.json) for the full JSON response.

## Summary Table

| g (GOP size) | bf (max B-frames) | Total frames | I-frames | P-frames | B-frames | Avg I-size (bytes) | Avg P-size (bytes) | Avg B-size (bytes) | Total size (bytes) | Size reduction vs g=12,bf=0 |
|--------------|-------------------|--------------|----------|----------|----------|-------------------|-------------------|-------------------|-------------------|---------------------------|
| 12           | 0                 | 72           | 11       | 61       | 0        | 13,847            | 4,650             | N/A               | 466,187           | 0% (baseline)             |
| 12           | 2                 | 72           | 7        | 33       | 32       | 20,863            | 5,461             | 1,778             | 413,813           | -11.2%                    |
| 30           | 2                 | 72           | 4        | 33       | 35       | 16,305            | 6,202             | 1,607             | 356,875           | -23.4%                    |

## GOP Pattern Samples

- **g=12, bf=0**: `IPPIPIIIIPPPPPPPPPPPIPPPPPPPPPPPIPPPPPPPPPPPIPPPPPPPPPPPIPPPPPPPPPPPIPPP` (no B-frames)
- **g=12, bf=2**: `IBPPPPPPPPPIBBPBPBPBBPPIBBPBPBPBPBPIBBPBBPPBPBPIBBPBPBPBBPPIBBPBBPBBPBPI`
- **g=30, bf=2**: `IBPIPPBPPBPBBPBBPBPBBPPBPBPBPBPBPIPBBPBBPBPBPBPBPBPBPBPBBPBBPBPIBBPBPBPP`

## Observations

1. **Increasing GOP size (g=12 → g=30) with bf=2**: Reduces I-frame count from 7 to 4, total size drops from 414 KB to 357 KB (-13.8% vs g=12, bf=2), and I-frames also become smaller (20.9 KB → 16.3 KB average).

2. **Adding B-frames (bf=0 → bf=2) at g=12**: Replaces many P-frames with B-frames, reduces total size from 466 KB to 414 KB (-11.2% vs g=12, bf=0). B-frames are much smaller (~1.8 KB vs ~5.5 KB for P-frames).

3. **Best compression**: g=30, bf=2 gives the smallest file (357 KB, -23.4% vs g=12, bf=0), with only 4 I-frames in 72 frames.

## Explanation Paragraph

Across the three configurations tested using the 3-second Big Buck Bunny clip, there is a noticeable difference in the size of each frame type. I-frames take up the most space because they store complete images, while P-frames are smaller as they use information from previous frames. B-frames are the smallest since they use information from both previous and future frames. When B-frames are enabled (g=12, bf=2), the file size drops by 11.2%, from 466,187 bytes to 413,813 bytes, compared with the configuration without B-frames. This is mainly because some of the larger P-frames are replaced by smaller B-frames. Increasing the maximum GOP length from 12 to 30 (bf=2) reduces the file size even further, reaching 356,875 bytes, which is a 23.4% reduction compared with the original configuration. This happens because fewer I-frames are needed, allowing the encoder to rely more on inter-frame prediction and produce a smaller file.