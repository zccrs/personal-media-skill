# Naming & structure — scraper-friendly library

Target scrapers: Emby / Jellyfin / Infuse / SenPlayer / Kodi. Confirm work identity
(form / year / season / episode) BEFORE naming; never guess.

## Patterns (from config.library)
- **Movie**: `Title (Year) {tmdb-ID}/Title (Year) {tmdb-ID}.ext`
- **Series**: `Title (Year) {tmdb-ID}/Season NN/Title SNNENN.ext`
  - multi-episode file: `Title S01E01-E02.ext`
  - specials: `Season 00` / `S00E01`
- **Anime**: same as series. Absolute episode numbers must be mapped to the database's
  season split (TMDB/TVDB/Bangumi) first; only use `S01E197` when the DB uses single-season
  continuous numbering. Never invent year/season/episode from an absolute number.
- IDs (TMDB/IMDb/TVDB) must come from real verification — never fabricate.

## Bonus content — the "double insurance"
Non-episode material (music CDs, DVD ISO, wav/cue/log/png, NCOP/NCED, CM/PV, Scans, Menus)
is **NOT** an episode and gets **NO** SxxEyy number. To make scrapers skip it entirely:
1. Move it all under **`Extras/`** inside the work folder.
2. Put an empty **`.ignore`** file inside `Extras/` — Emby/Jellyfin/Kodi skip the whole folder.

Main episodes stay in `Season NN/`; bonus stays in `Extras/` + `.ignore`.

## Attachments (keep & co-locate)
- Subtitles: same base name as video + `.zh.ass` / `.cht.ass` / `.srt` (auto-loaded by players).
- Danmaku: `<video basename>.xml` (dandanplay protocol = Bilibili danmaku XML).
- NFO / poster / fanart / season posters: keep alongside; single-episode NFO shares the base name.
- Font packs (.exe/.rar): keep under `Extras/字幕字体备份/`, never execute.

## Rename safety
- Rename **folder AND files together**, then read back to confirm both layers changed.
- Validate `1 <= episode <= season_count`; never emit negative/out-of-range numbers.
- 115 `fs_search` is fuzzy+global: confirm each fid by exact filename + size + mount-tree
  location before writing. Never batch-rename from a broad group-keyword search.

## Audit before organizing old libraries
Read-only enumerate; classify video / subtitle / metadata / bonus / other; report truly-empty
dirs, subtitle-only dirs, orphan subtitles. Subtitles are assets — pair them to episodes,
do not delete. Only metadata-only/empty dirs go to recycle.