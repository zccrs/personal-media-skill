# Quality criteria — picking the best version

User is quality-obsessed. Rank by measured facts, never by title adjectives.

## Preference order
1. **Clean 4K restoration / remaster** — if a true 4K restored version exists, prefer it,
   ideally clean (no inserted ads / promo re-encodes). Verify by sampling frames + plausible bitrate.
   **FALLBACK (user 2026-12-14):** a 4K修复 **with a watermark IS acceptable** as long as the
   **runtime/content is correct** — use it when **no 1080p 10bit-or-better** resource can be found.
   Still REJECT 混剪 (mixed-cut with other content) / wrong-runtime versions regardless of watermark.
2. **Anime 10bit** — HEVC Main10 / `Ma10p` / `x265 10bit`. Higher bit depth = fewer bands.
   This is the primary target; watermarked 4K修复 only kicks in when no 1080p 10bit+ exists.
3. **Chinese subtitles** — a slightly smaller release with Chinese subs beats a larger
   raw-size release without them (subs cost effort to find and may not match).
4. **Trusted release group** — VCB-Studio, 喵萌奶茶屋, LoliHouse, EMBER, LostYears, Trix.
   `-Tsundere-Raws` / `VOSTFR` = French subs, unusable for Chinese users.
5. **Resolution, then bitrate** (tiebreak). Same "1080p" can differ 40%+ in bitrate.

## Reject
CAM / TS / inserted ads / VOSTFR-only / 混剪(mixed-cut) / wrong-runtime / upsampled-then-recompressed fake "4K".
**Watermark alone is NOT a reject reason for a 4K修复 fallback** (user 2026-12-14) — acceptable when
runtime is correct and no 1080p 10bit+ exists. Ads inserted INTO the video content still reject.

## Measure, don't trust labels
- `yt-dlp -F <url>` for real Bilibili formats (anonymous ~720p; logged-in 1080p standard;
  VIP 1080p-high/4K). A "4K蓝光" title on a 60MB file is fake — `ffprobe` it.
- `ffprobe -show_entries stream=width,height,codec_name,bit_rate,pix_fmt,color_transfer`.
- **HDR is a separate dimension, not a quality ceiling**: `color_transfer=smpte2084`=PQ/HDR10,
  `arib-std-b67`=HLG, `bt709`=SDR mislabeled. Needs `bt2020` + `yuv420p10le`. Bilibili HDR
  bitrate is often far below BluRay — true HDR ≠ high fidelity.
- **Bilibili transcode tell**: `TAG:description=Packed by Bilibili XCoder` ⇒ re-encoded,
  not original BluRay.
- **Short dramas / AI vertical**: no true 4K exists; "4K超清修复" is upsampled then
  re-compressed. Per-season collections beat giant multi-season compilations (higher bitrate).

## BT availability
`seeders=0` ⇒ truly unavailable. With seeders it may still be slow (110–155 KiB/s on a
10 GiB BluRay ⇒ ~20 h). Compute ETA; if >2–3 h, offer "background hang / use a high-bitrate
Bilibili version now" rather than silently waiting.