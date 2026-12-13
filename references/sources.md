# Per-source quirks

## Bilibili
- Search: `x/web-interface/wbi/search/type?search_type=video` (the non-wbi endpoint returns
  anti-crawl HTML). Send `Referer` + `Accept: application/json` + any literal `buvid3` UUID.
- Official bangumi: `search_type=media_bangumi` → `season_id`/`eps[].id`(=ep_id). Then
  `yt-dlp -F https://www.bilibili.com/bangumi/play/ep<id>` lists VIP/HDR formats.
- Formats: anonymous ~720p; logged-in 1080p standard (id 30080 avc1); VIP 1080p-high/4K.
  `300xx` and `1000xx` are two encodes of the same resolution — list both, pick higher bitrate.
- Danmaku: `pgc/view/web/season?ep_id=<id>` (with cookies) → `episodes[].cid` →
  `comment.bilibili.com/<cid>.xml` (raw deflate, `zlib.decompress(raw,-15)`). Netflix-exclusive
  titles have no Bilibili source ⇒ no danmaku, don't force it.
- 4K restored versions frequently appear here; verify clean (no ads/watermark).

## Emby / Jellyfin
- Auth: `POST /emby/Users/AuthenticateByName` with `X-Emby-Authorization: MediaBrowser
  Client="...", Device="...", DeviceId="...", Version="..."`. Private servers may whitelist
  clients — `Emby Web` + browser UA passes many.
- Browse: `GET /emby/Items?Recursive=true&SearchTerm=...&IncludeItemTypes=Series,Movie&Fields=MediaSources`.
- Download original (no transcode): `GET /emby/Videos/{id}/stream?static=true` — works even
  when `EnableContentDownloading=False` (the official `/Items/{id}/Download` may 403).
- `.strm` items are cloud pointers (container=strm, size=0): read the pointer URL, then fetch
  the underlying cloud file.
- **Time-limited access**: set `expires`; client auto-disables after that date or on any
  failure, and is skipped — never blocks downloads.

## nyaa
- Categories: anime `1_0`, live-action `4_0`, all `0_0`. Wrong category ⇒ 0 hits.
- Search English name AND Japanese original name AND romaji — best sources hide under JP names.
- List page rows carry title/size/seeders; read the table, don't open every detail page.
- RSS can silently return empty — fall back to HTML search before claiming "no resource".
- Release-group + translated-title beats filename beats secondary category tags for version ID.
  DBD-Raws / LoliHouse / U3-Project are ANIME groups — treat their entries as anime.
- `.torrent`: `curl -sL -o x.torrent https://nyaa.si/download/<id>.torrent`.

## Netdisk shares
- Aggregators: xiaokupan (`/s/<keyword>`), PanSou (`POST /api/search {"kw":...,"res":"merge"}`).
- Use anime/common translated names, not obscure ones (much higher hit rate).
- Real share links are often in `checkurl?url=` href params, not body text — URL-decode.
- Verify link validity before delivering; confirm the file names match the wanted form/version.
- Storage CLIs: quark (transfer/saveas/move/browse), 115 (offline download/upload). Read back
  filename + size after every operation; `search --keyword` may return size:0 unnamed fids — use browse.