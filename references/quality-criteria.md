# Quality criteria — picking the best version

User is quality-obsessed. Rank by measured facts, never by title adjectives.

## Preference order
1. **Clean 4K restoration / remaster** — if a true 4K restored version exists, prefer it,
   but it MUST be clean: no inserted ads, watermarks, or promo re-encodes. Verify by
   sampling frames (look for watermarks/ads) and checking bitrate is plausible for 4K.
2. **Anime 10bit** — HEVC Main10 / `Ma10p` / `x265 10bit`. Higher bit depth = fewer bands.
3. **Chinese subtitles** — a slightly smaller release with Chinese subs beats a larger
   raw-size release without them (subs cost effort to find and may not match).
4. **Trusted release group** — VCB-Studio, 喵萌奶茶屋, LoliHouse, EMBER, LostYears, Trix.
   `-Tsundere-Raws` / `VOSTFR` = French subs, unusable for Chinese users.
5. **Resolution, then bitrate** (tiebreak). Same "1080p" can differ 40%+ in bitrate.

## Reject
CAM / TS / ads / watermark / VOSTFR-only / unclean "4K restored" (upsampled then re-compressed).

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