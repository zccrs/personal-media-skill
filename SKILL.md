---
name: personal-media
description: Use when downloading/organizing movies, TV or anime. Config-driven personal media skill — aggregates multiple video sources (Bilibili, Emby/Jellyfin, nyaa, netdisk shares), picks the best quality across all of them, auto-builds a scraper-friendly library, and delivers to your storage in priority order. Personal endpoints live in config.yaml, never in the skill.
---

# personal-media — config-driven personal video library

A generic, reusable skill for fetching the **best-quality** video from **all** your
sources and filing it into a clean, scraper-friendly library. Everything personal
(server URLs, tokens, cloud-drive paths, account names) lives in **`config.yaml`**
(git-ignored). The published skill ships only **`config.example.yaml`**.

## Setup
1. `cp config.example.yaml config.yaml` and fill in your sources / storage / layout.
2. Sources and storage are all **optional**; an unavailable one is skipped, never blocks.
3. Python 3.9+; `pyyaml` for config (`pip install pyyaml`). External tools used when
   present: `yt-dlp`, `ffmpeg`/`ffprobe`, `aria2c`, `curl`.

## Core workflow (do not skip steps)
0. **Identify the work first.** Same IP can have live-action / anime / TV-special
   forms with borrowed译名. Confirm form + year + season before anything. The agent
   identifies works personally — scripts only enumerate/probe, never guess identity.
1. **Gather from ALL enabled sources** (`scripts/sources.py`): Bilibili, Emby/Jellyfin,
   nyaa, netdisk-share aggregators. Each adapter is wrapped so a failure/expiry is
   logged and skipped. **Emby is optional and may expire** — see graceful degradation.
2. **Rank by quality** (`scripts/quality.py`), not by source order. Preference order:
   - clean **4K restoration/remaster** first (must be clean — no ads/watermarks);
   - **anime 10bit** (HEVC Main10 / Ma10p);
   - **Chinese subtitles** beat raw size;
   - trusted release group;
   - highest resolution, then highest bitrate (tiebreak).
   Reject CAM/TS/ads/watermark/VOSTFR-only. Present a comparison table, pick the best.
3. **Download** the chosen candidate:
   - Bilibili: `yt-dlp --cookies <config> -F <url>` → pick highest real format → download.
   - Emby: `scripts/emby_client.py` `download(item_id, dest)` uses
     `/Videos/{id}/stream?static=true` (original file, no transcode) — works even when
     the account's download permission is off. `.strm` items return the pointer URL.
   - nyaa/BT: `aria2c`; **verify pieces** before accepting (`verify_torrent_pieces.py`).
   - netdisk share: transfer/saveas via the configured cloud CLI.
4. **Verify (red line):** `ffprobe` resolution/codec/bitrate/duration; BT piece hashes;
   read back the storage target and compare byte counts. Size alone is NOT proof.
5. **Organize** (`scripts/organize.py`) into the configured layout:
   - Movie: `Title (Year)/Title (Year).ext` — **no `{tmdb-ID}` in a movie folder name**;
     it splits multi-version movies into separate entries. Put the id in `movie.nfo`.
   - Series: `Title (Year) {tmdb-ID}/Season NN/Title SNNENN.ext` (id suffix is fine here —
     multi-version lives inside `Season NN`, which has no suffix).
   - **Multi-version** (same film, different fansub/quality): one clean folder, files named
     `Title (Year) - 版本名.ext`. No leftover subfolders. See references/jellyfin-serving.md.
   - **Bonus content** (CDs / SPs / Scans / Menus / ISO / NCOP / NCED) → `Extras/` +
     a `.ignore` file (**double insurance**: Emby/Jellyfin/Kodi skip the whole folder).
     Bonus content is **NOT** given episode numbers.
   - Keep & co-locate attachments: NFO, poster/fanart, subtitles (same base name),
     danmaku (`<video basename>.xml`, dandanplay protocol), font packs.
6. **Deliver to storage** in `storage.priority` order (e.g. quark → 115). First success
   wins; record fallback reason. Read back filename + size after every move/upload.
7. **Following (ongoing series):** find the official update schedule, create a cron
   job, and verify it actually runs (not just `last_status=ok`).

## Graceful degradation (Emby & any optional source)
- `sources.emby.optional: true` + `expires: YYYY-MM-DD`. After the expiry date, or on
  any auth/network failure, `emby_client.available()`/`authenticate()` return False and
  the source is **skipped with a log line** — downloads continue from other sources.
- Never let a dead source raise into the main flow. `sources.gather_all` wraps every
  adapter in try/except.

## Safety rules
- **No permanent deletion.** Anything removed goes to `recycle.dir` in a per-batch
  subfolder preserving original relative paths; permanent delete needs explicit confirmation.
- **Subtitles are assets, not junk.** Pair them to episodes (same base name) before
  disposing of anything; a folder with only subtitles is NOT an empty shell.
- **115 `fs_search` is fuzzy + global** — it returns other shows' files. Before any
  batch rename/move, confirm each fid belongs to the target work by exact filename +
  size + mount-tree location. Never drive writes from a broad group-keyword search.
- **Episode numbers must be validated** `1 <= ep <= season_count`; never emit negative
  or out-of-range numbers. Rename folder AND files together, then read back to confirm.

## Scripts
- `scripts/sources.py` — multi-source gathering + ranking (graceful).
- `scripts/emby_client.py` — Emby/Jellyfin adapter (auth, browse, static-stream download, expiry).
- `scripts/quality.py` — quality scoring & best-source selection.
- `scripts/organize.py` — naming, Season structure, Extras + .ignore, attachment pairing.
- `scripts/verify_torrent_pieces.py` — per-piece SHA1 integrity (anti falloc hollow shell).
- `scripts/verify_sub.py` — subtitle line count / timeline / first-last dialogue check.
- `scripts/torrent2magnet.py` — .torrent → infohash/magnet/file list.
- `scripts/fetch_danmaku.py` — Bilibili danmaku XML (dandanplay protocol).
- `scripts/danmaku_plan.py` + `scripts/danmaku_apply.py` — map Bilibili seasons to local
  videos, merge 上/下 parts with time offsets, write same-name `.xml`, read back to verify.
- `scripts/jellyfin_client.py` — Jellyfin API (auth, **userId-aware** queries, refresh).
- `scripts/jellyfin_sync.py` — one-shot hook: refresh → wait → danmaku scan → rebuild
  season collections. `--name` / `--all --quiet` / `--collections-only`.

## Serving the library to players (Jellyfin)
Hand the organized netdisk folders to **one self-hosted Jellyfin** so every client
(SenPlayer / Infuse / official apps) reads the server instead of rescanning directories.
Server-side `MediaSources` gives **version/fansub switching for all clients**, plus
native Favorites, Boxset collections (quarterly season packs), Chinese-title search,
and danmaku via `cxfksword/jellyfin-plugin-danmu`.

Non-negotiables (all learned the hard way — full detail in
[references/jellyfin-serving.md](references/jellyfin-serving.md)):
- Reach it over the **internal app domain**, not the SSO-fronted public URL.
- **API keys carry no user context** ⇒ every `/Items` query needs `userId=`.
- Resolve media paths from the **server's** view (`/Environment/Drives`), never assume.
- Disable "save metadata to media folders" and real-time monitoring; netdisk FUSE has
  no reliable inotify ⇒ **refresh via API** (`jellyfin_sync.py`) after every upload.
- Danmaku: prefer fetching it yourself and writing same-name `.xml`; the plugin reads
  local XML. Turn off `EnableEpisodeCountSame` or multi-season shows silently get none.
- Never match Specials by episode number — name-only, or you attach main-story danmaku
  to the wrong bonus episode.

## References
- `references/quality-criteria.md` — how to judge quality (4K-restored/clean/10bit/HDR/bitrate).
- `references/naming-and-structure.md` — scraper-friendly layout + Extras/.ignore.
- `references/sources.md` — per-source quirks (Bilibili formats, Emby static stream, nyaa categories, netdisk).
## 实战教训
详见 [references/lessons-2026-12.md](references/lessons-2026-12.md)（nyaa镜像多题名/.torrent直取/subhd扫码门/TMDB web_extract/115 fs_files死路+挂载缓存假阳性/夸克撞名返回已有目录+无delete+rename需schema/B站多点抽帧干净度否决/弹幕cid链路/特殊字符路径引号）。
