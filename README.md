# personal-media

A **config-driven personal video library skill** for AI agents (Hermes / OpenClaw style).
It aggregates **all** your video sources, picks the **best quality** across them, and
files everything into a clean, scraper-friendly library — then delivers to your storage
in priority order.

> Generic by design. Your servers, tokens, cloud-drive paths and account names live in
> `config.yaml` (git-ignored). The repo ships only `config.example.yaml`.

## Features
- **Multi-source aggregation** — Bilibili (4K restored + danmaku), Emby/Jellyfin
  (original-quality files + metadata), nyaa (BDRip), netdisk-share aggregators.
- **Quality-first selection** — clean 4K restoration ▸ anime 10bit ▸ Chinese subs ▸
  trusted group ▸ resolution ▸ bitrate. Rejects ads/watermark/CAM/TS/VOSTFR-only.
- **Auto library layout** — `Title (Year) {tmdb-ID}/Season NN/Title SNNENN.ext`,
  bonus content under `Extras/` + `.ignore` (scraper skips it), subtitles/danmaku/NFO
  co-located with the video.
- **Storage priority** — e.g. quark → 115 fallback; byte-count read-back after every write.
- **Graceful degradation** — optional sources (like a time-limited Emby) auto-disable
  on expiry/unreachable and never block a download.
- **Safety** — no permanent deletion (recycle folder), subtitles treated as assets,
  strict episode-number validation, folder+file rename together with read-back.

## Quick start
```bash
cp config.example.yaml config.yaml   # fill in your sources / storage / layout
pip install pyyaml
# rank sources for a title
python scripts/sources.py config.yaml "山田"
# Emby browse / download
python scripts/emby_client.py config.yaml "山田"
# quality demo
python scripts/quality.py
# layout demo
python scripts/organize.py
```

## Layout
```
SKILL.md                  agent workflow (generic)
config.example.yaml       template config (publish this)
config.yaml               YOUR config (git-ignored, never publish)
scripts/                  sources / emby_client / quality / organize / verify / danmaku
references/               quality criteria, naming, per-source quirks
```

## Config sections
- `sources:` bilibili / emby / nyaa / netdisk_shares — each `enabled`, all optional.
- `storage:` `priority` list + per-target settings (quark / 115 / local staging).
- `library:` categories + naming patterns + `extras_dir` + `ignore_file`.
- `quality:` preference flags + trusted groups + reject tags.
- `recycle:` safe-delete folder.

## Emby notes
- Some private servers whitelist clients — set `sources.emby.client` (e.g. `Emby Web`)
  and a browser `user_agent`.
- Download uses `/Videos/{id}/stream?static=true` (original file, no transcode), which
  works even when the account's content-download permission is disabled.
- Set `expires` for time-limited access; the source auto-disables afterwards.

## License
MIT