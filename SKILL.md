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
- `scripts/content_filter.py` — 入库过滤（低分 / 儿童幼儿向 / 成人向），人工名单按名字匹配。
- `scripts/vod_new_quarter.py` — 自动开新季度：抓新番 → 过滤 → 建季度目录 → 建季度库 →
  更新显示顺序 → 扫库。`--apply` 落地，`--use-cache` 离线验证，`--quarter Y SEASON` 指定季。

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

## 🔴 点播过滤：儿童/幼儿向排除名单（kids-shows-exclude.json）
名单文件：[references/kids-shows-exclude.json](references/kids-shows-exclude.json)（`names` 数组，人工审阅维护）。
- **为什么需要名单**：元数据 genre 严重漏标 —— 实测 2319 条里只有 6 条标了「儿童」，
  只靠 genre 过滤会漏掉绝大多数儿童/幼儿向番。
- **怎么用**：对 Jellyfin 显示名做 strip 后与 `names` **完全匹配**即排除；
  同时叠加 genre 含 儿童/幼儿/Kids/Children 的自动规则兜底。
- **配合评分门槛**：与「评分 < 5 不放」的过滤规则一起用 —— 先过儿童名单，再过评分门槛。
- **维护**：新增番剧命中儿童/幼儿向、或改名/出新名时，把新显示名追加进 `names`。

## References
- `references/quality-criteria.md` — how to judge quality (4K-restored/clean/10bit/HDR/bitrate).
- `references/naming-and-structure.md` — scraper-friendly layout + Extras/.ignore.
- `references/sources.md` — per-source quirks (Bilibili formats, Emby static stream, nyaa categories, netdisk).
## 实战教训
详见 [references/lessons-2026-12.md](references/lessons-2026-12.md)（nyaa镜像多题名/.torrent直取/subhd扫码门/TMDB web_extract/115 fs_files死路+挂载缓存假阳性/夸克撞名返回已有目录+无delete+rename需schema/B站多点抽帧干净度否决/弹幕cid链路/特殊字符路径引号）。

## ★ 元数据本地化（分清两种库，别一律上 strm）
完整做法与踩坑见 [references/local-metadata-strm.md](references/local-metadata-strm.md)，要点：
- 🔴🔴 **Jellyfin 的 strm 只认远程 URL，不认文件系统路径**。写网盘/本地路径会被
  `Ignoring invalid or non-remote .strm path` 直接忽略，`PlaybackInfo` 里
  `Size` 是 strm 文件自身大小、`RunTimeTicks=None` ⇒ **根本不能播**。
- ⇒ **已有真实视频的库（动漫/剧/电影）库路径直接指网盘目录，不用 strm**；
  本地化只适用于**未下载的展示目录**（成千 nfo/strm 不再反复读网盘）。
- ⇒ 真要用 strm 播，必须有 **HTTP 文件服务**（AList/小雅/nginx）提供 URL。
- `/lzcapp/document` **根是本地盘**，只有 `.remotefs/` 是远程挂载。
- 用 `GET /Environment/DirectoryContents?Path=…` 问 **Jellyfin 自己**能读什么；
  它的路径比 agent 侧**多一层用户名目录**，且**返回的是列表不是 `{Items:[]}`**。
- 切库路径：`POST /Library/VirtualFolders/Paths` 的 **body 必须带 `Name`，且 body 的 Name
  才是目标库**（写错会静默加到别的库，返 204）；先加后删，全库回读 `Locations`。
- 本地 nfo 的标题/简介取 **Jellyfin 当前值**，否则会把已中文化的标题改回英文。
- 🔴 **换库路径会清空所有合集引用**（条目 ID 重建）⇒ 建组必须按名字重新解析 ID。
- ⭐ **多版本必须两个文件在同一个 Season 文件夹**，命名 `<剧名> - S02E01 - <版本标签>.mkv`；
  跟网盘无关，跟 strm 无关。跳盘时用 **115 离线把另一版也拉到同一目录**（100 秒级），
  比跳盘搬运快得多。每版各配同名弹幕 `.xml`。
- ⚠️ 115 离线**不会落到指定 cid**，会自建目录 ⇒ 完成后必须 `fs_rename` + `fs_move` 归位并回读。

### 🔴🔴 115 离线归位的三个必踩坑（全部实测）
1. **完成判据只认 `status == 2`（下载成功）＋ `pick_code` 非空，`percentDone` 不可信。**
   实测秒传/收尾任务 `status_text=下载成功`、`pick_code` 已有效，
   但 `percentDone` 仍是 **99 甚至 0** ⇒ 拿它当门槛会把已下完的任务**永远挂起**。
2. **`fs_search` 对目录项返回的 `cid` 是它自己的 id**（只有**文件**项的 cid 才是父目录）
   ⇒ 不能用 `cid == base` 判「是否直接在库根下」，否则把所有剧目录全误排除，
   于是「按 tmdb 找已有目录」失效、建出**英文名重复目录**
   （`Blue Box Season 2 (2026){tmdb-207347}` vs `青之箱 (2024){tmdb-207347}`）。
   正确：按 `{tmdb-ID}` 匹配目录名，多命中**优先中文名**并排除回收站 cid。
3. **`fs_search` 对刚改名的文件有索引延迟** ⇒ 回读会返回空、误判归位失败。
   搜索词还**不能带 `[`** 等符号（用「剧名 - SxxExx」）。
   铁律：搜索重试 3 次仍缺，就用 **agent 侧挂载路径**做权威核对（即时、字节精确）：
   `/lzcapp/document/.remotefs/115-115-cloud-drive/<库路径>/<剧目录>/Season NN/`。
   ⚠️ 路径视角：`/lzcapp/media/RemoteFS/<user>/...` 是 **Jellyfin 容器内**视角，
   agent 侧是 `/lzcapp/document/.remotefs/...`，JF 的 Path 多一层 `<user>` 要去掉。
4. **重复目录合并而非删除**：把英文目录里的剧集 `fs_move`＋`fs_rename` 进中文目录，
   逐条回读通过后，**空壳目录移进回收站**（`3583216691355584212`），绝不删。
- 蜜柑 RSS **没有磁力**，只有 `.torrent` 直链；标题里 `&` 是 HTML 转义的，匹配前要 unescape。
- 蜜柑常用**全系列绝对集号**，换算季内集号要减去前一季集数。
- `旧版…(待清理)` 目录是汰汰片源，**不是可选版本**。
- 🔴 判能否播只认 `PlaybackInfo` 的 `SupportsDirectPlay/DirectStream` + 真实 `RunTimeTicks`；
  光看目标文件存在、或 `Transcode=True`，都不证明能播。测试用的 DeviceProfile 要声明
  编解码器与转码档，否则会假阴。
- 🔴🔴 **DeviceProfile 的 `SubtitleProfiles` 必须把 `ass`/`ssa` 声明为 `Method:"Embed"`**
  （客户端原生渲染）。只写 `Encode` ＝告诉服务端「字幕必须烧制」⇒ **所有内封 ASS 的
  字幕组压制版全部 `DirectPlay=False`**，而 mov / 无字幕的 mkv 却正常 ——
  极易误判成「网盘坏了 / 文件坏了」。实测：修正前 动漫4/8 电影3/8 115动漫2/8，
  补 `Embed` 后 **全部 8/8、7/7，零失败**。辨别特征：`DP=False` 但 `RunTimeTicks`
  与 `Size` 都是真实值 ⇒ 文件没问题，是 profile 声明问题。
  `DirectPlayProfiles` 索性不写 VideoCodec/AudioCodec（空＝全接受）最稳。
- 远程挂载会自己掉（agent 侧 `ls` 也空），此时加网盘路径返 404；不是自己改坏了。

## 🔴 扫库卡顿的头号元凶：弹幕插件的自动联网搜索
扫库慢得离谱时，**先读服务端日志尾部按组件计数**，不要一上来就怪网盘：
```
GET /System/Logs/Log?name=log_YYYYMMDD.log   头 Range: bytes=-400000
```
（Range 必带，否则 `IncompleteRead`；认证用客户端自己的 `Authorization: MediaBrowser …, Token=`）
实测：40 万字节里 **33,306 行**都是 `Jellyfin.Plugin.Danmu.LibraryManagerEventsHelper`，
内容是 `api接口触发风控，中止执行` + `HTTP 412` + `BilibiliApi.SearchAsync` ——
插件在给**每部新番挨个搜 B站**，被风控挡住后反复重试，把扫库拖死。
修法（`POST /Plugins/{id}/Configuration`，改前先 GET 全量再改再回读）：
- `DownloadOption.EnableAutoDownload = False`
- `Scrapers` 里除 bilibili 全部 `Enable=False`（优酷/爱奇艺/腾讯/芒果/人人对动漫无用）
✅ 关掉后**本地同名 XML 照常供弹**（实测 7200/3600 条不变）——因为读本地 XML 与联网刮削是两条路。

## 🔴 Jellyfin 会按 TMDB 去重，条目数 < 文件夹数是正常的
同一部番若按不同来源标题建了多个文件夹（英文名 vs 中文名），Jellyfin 只展示一条：
```
Devils' Crest (隐) ↔ 恶魔纹章 (显)   同 tmdb 328010
Welsh & Shedar(隐) ↔ 苍蓝传承 (显)   同 tmdb 335788
```
- ⇒ **不要拿「文件夹数」当扫库完工目标**，永远达不到，会白等到超时。
  完工判据用「扫库任务 State==Idle」或「计数连续 4 轮不变」。
- 诊断时注意：`/Items?IncludeItemTypes=Series&Recursive=true` **带 userId 与不带 userId
  结果不同**（实测 162 vs 189）；被隐藏的不是丢了，用 `SearchTerm=` 能搜到，
  `/Items/{id}/Ancestors` 也能证明它在库里。别误判成「没建出来」。
- 同理，掉挂载的旧路径条目也会残留在 DB 里并被隐藏，挂载恢复后自愈。

## ★ 国产动画的 AniList 标题是拼音，正确中文在 nfo 原名里
`fetch_season_anime.py` 拿 AniList 的 `title.romaji`，国产番就是拼音：
（2026-12-15 起：拿不到 Bangumi 中文名时**不再兜底 english/romaji**，
而是保留原始标题并标 `needs_zh=True`，`--out` 时另导出 `<out>.needs_zh.json` 待补救清单。）
`Bai Ri Cheng Wang` / `Wanmei Shijie 7` / `Xi Yangyang Yu Hui Tailang …`
而 `tvshow.nfo` 的 `<originaltitle>` 正是正确中文（百日成王 / 完美世界 第七季）。
批量转中文的安全做法：取 originaltitle → **先剔除假名**（日文）→ **再剔除日文专用汉字**
`戦殻隊闇譚禍機動絶…`（`BLEACH 千年血戦篇`、`攻殻機動隊`、`闇芝居`、`幼女戦記Ⅱ` 无假名但是日文）
→ 剩下的才是简体中文，同步改**文件夹名 + nfo `<title>` + Jellyfin `Name`（并锁 Name）**。
实测 103 部候选 → 35 部无假名 → **31 部真中文**，4 部日文汉字被正确剔除。
去重认 id 时注意：自建 nfo 里存的是 **`uniqueid type="anilist"`，没有 tmdbid**，
用 tmdb 正则去匹配会得 0 命中。

## ⭐ 中文化的权威源是 Bangumi 的 name_cn，不是字形猜国别
靠「剔除假名 + 剔除日文专用汉字」判 originaltitle 是不是中文，**一定会漏**
（`組`/`島` 不在常见过滤表里 ⇒ `3年Z組銀八先生`、`淡島百景` 被误当中文）。
正确做法：**Bangumi 搜索返回的 `name_cn` 就是权威中文名**，日文番也有正式中译：
```
Chibi Godzilla no Gyakushuu → 小哥斯拉的逆袭
Dokodemo Makibao          → 热斗小马
Duel Masters LOST …       → 决斗大师 LOST ～忘却的太阳～
```
搜索双关键词兜底：Jellyfin 当前名 → nfo `<originaltitle>`（中/日），命中率 30%→46%→67%。
🔴 **建好合集之后不要再改文件夹名**：改路径会让 Jellyfin 重建条目 ID，
**冲掉所有合集引用**。客户端看到的是条目 `Name`，文件夹名用户不可见 ⇒
只改 **Jellyfin `Name` + nfo `<title>` + 锁 Name**，零风险。

### 🔴🔴 批量改名必须「索引来自数据文件 + dry-run 逐条对照」，否则整批错位
实测事故：助手**手工数打印出来的行**给译文编索引，漏掉一条刻意跳过的条目后
**从第 16 位起整体错位一位**，把「赛博朋克：边缘行者」写到了 `Cosmo Samurai 2` 上、
「和班上第二可爱的女生」写到了 `ChroNoiR Episode.0` 上，污染 150+ 条。
铁律：
1. **索引只能由脚本从数据文件 enumerate 打印**，绝不手工数行；
2. 落地前**必须 dry-run 打印「原名 [年份] → 译名」逐条肉眼核对**是否同一部作品；
3. **重名条目**（`BIRDIE WING` 两条、`TOMICA & TOM` 两条）靠**路径里的年份**区分季，
   不能靠名字匹配；
4. 回滚锚点＝**文件夹名去掉 ` (年份)`**（＝改动前的原始名，改名操作从不动它）。
   受损条目用「当前 Name ∈ 我的译文集合」定位，再还原成文件夹名，然后重做。
5. 假名校验正则写 `[\u3041-\u3096\u30a1-\u30fa]`，**不要用 `[\u3040-\u30ff]`**——
   后者把中文也用的间隔号「・」(U+30FB) 误判成假名，会拒收「真・进化果实剧场」。
6. 乐队/企划名（`BanG Dream!`、`D4DJ`、`hololiveERROR`、`FLCL`）**保留拉丁原名**，
   中文圈本就这么叫，硬译反而错。

### 🔴 jellyfin_client._req 的第 3 个位置参数是 body，不是 params
`_req(method, path, body=None, ...)` —— GET 时传字典会被当 JSON body **整体忽略**，
`ParentId` 失效 ⇒ 返回**根级系统文件夹**（`collections`/`Playlists`），
于是「剩余非中文只有 1 条」这种假结论就出来了。
**查询串必须 urlencode 后拼进 path**：`j._req("GET", "/Items?" + urlencode({...}))`。

## ⭐ 评分源：mikanime 就是蜜柑，真评分在 Bangumi
- **`mikanime.tv` == `mikanani.me` == 蜜柑计划**（同站备用域名，页面字节数几乎一致），
  不是独立站点，**页面上没有评分**，只给一个 `bgm.tv/subject/<id>` 链接。
- AniBT 只有 HTML 星标，无 API。
- ⇒ 评分链路：**蜜柑提供 bgm_id → `GET https://api.bgmi.tv/v0/subjects/<id>` 取
  `rating.score` / `rating.total`**（走实例代理 + 浏览器 UA）。无 bgm_id 时用
  `POST /v0/search/subjects` body `{"keyword":名,"filter":{"type":[2]}}`。
- 写进 Jellyfin 的 **`CommunityRating`**（float）；TMDB 对动漫的分普遍偏高，
  实测 `Bartender 神之杯 7.3→6.3`、`BEASTARS FINAL 7.8→7.3` ⇒ 有 Bangumi 分就**覆盖**。
- 限速 0.3s + 缓存 JSON，重跑只补新增。

## 🔴 季度合集的计数与完整性
- `ChildCount` 只数**直接子项**。嵌套结构下父组的直接子项是 7~8 个「周N更新」子组，
  所以 `ChildCount=7` **不代表只有 7 部番**。数番剧必须
  `GET /Items?userId=&ParentId=<boxset>&Recursive=true&IncludeItemTypes=Series`。
- 只按「有更新日」建子组会**漏掉整季大部分番**（历史季度蜜柑没有更新日数据）⇒
  必须按季度归属表把**整季全部**加进父组，更新日子组只是额外便利。
- 跨季番同时进多个季度组是正常的 ⇒ 引用总数 > 实际部数（实测 2393 引用 / 2407 条目）。
- 历史季度**没有更新日子组**（AniList 不给该字段），只有年份季度分组。

## 🔴 intro-skipper：排除路径要跟着库路径走
- `PathExclusions` 存的是**绝对路径**。库搬过家后旧排除项等于没排除 ⇒
  插件会去分析点播目录里成千个**占位 strm**（分析不了，纯耗 CPU）。
  改库路径后必须同步改 `PathExclusions`，写后回读。
- **动漫关掉 `ScanPreview` / `ScanCommercial`**：压制版没有广告，预告检测极易误判
  （实测 Re:Zero 新编集版出现 **29 分钟的「Preview」**）。保留
  `ScanIntroduction` / `ScanCredits` / `ScanRecap`。
- 片段字段名是 **`Type`**（不是 SegmentType），值 `Intro`/`Outro`/`Preview`/`Recap`。
- 🔴 **两个读端点范围不同**：`/MediaSegments/{itemId}` 返回**全部**片段；
  `/MediaSegmentsApi/{itemId}` 只返回**某 provider 的**片段 ⇒ 用后者会误判「已删除」。
- **删除端点**：`DELETE /MediaSegmentsApi/{segmentId}?type=<Type>&itemId=<itemId>` → 200。
  缺 `type`/`itemId` 返 400 校验错；`DELETE /MediaSegments/{segId}` 是 405。
- 判功能可用要看真实视频的片段：实测 `和山田Lv999 S1E1 Intro 38-128s / Outro 1277-1367s`。

## ⚠️ Jellyfin 返回的 Path 多一层用户名目录
`/Items` 的 `Path` 形如 `/lzcapp/document/<user>/<共享目录>/…`，
agent 侧真实路径是 `/lzcapp/document/<共享目录>/…`。
拿 Path 直接 `os.path.isdir()` 会全部判 False（脚本静默跑空、计划数 0）⇒
读写本地文件前先 `.replace("/lzcapp/document/<user>/", "/lzcapp/document/")`。

## 🔴 扫库卡死的第二个元凶：TheIntroDB 逐集联网

`intro-skipper` 之外，**TheIntroDB 插件**也会对每一集发 HTTPS 请求。
本环境到 `api.theintrodb.org` 的 **SSL 握手会失败**，每集都要等超时 ⇒
扫库进度到 95% 后变爬行（实测 4 分钟只推进 24%）。

关掉这 5 个开关（`EnableIntro/EnableRecap/EnableCredits/EnablePreview/EnableOnDemandFetch`）
后同一个库几分钟扫完。**做片头片尾时再开回来**，改完必须停扫库再重开。

## 🔴 新建目录后 Jellyfin 报 DirectoryNotFound ≠ 网络问题

网盘 FUSE 的**视图有延迟**：agent 侧刚建的目录，Jellyfin 侧几分钟后才可见。
此时扫库日志是 `System.IO.DirectoryNotFoundException: Could not find a part of the path`，
**不是** strm 取不到流。两种报错要分清：

| 日志 | 含义 | 处置 |
|---|---|---|
| `DirectoryNotFoundException` | 文件/目录在 JF 视图里还不可见 | 等几分钟重扫 |
| `ffprobe failed - streams and format are both null` | 真的取不到流 | 查 URL 可达性/认证 |

⚠️ 用新建的测试库做可播性对照实验时，**必须先确认 JF 能看见文件**，
否则会把「视图延迟」误判成「网络不通」。

## ⭐ 媒体库显示顺序在 Configuration.OrderedViews

不在 `LibraryOptions`，也不在 DisplayPreferences。
`GET /Users/{uid}` → `Configuration.OrderedViews`（ItemId 数组），
改完 `POST /Users/{uid}/Configuration` 整个配置对象回写（204）。
`DisplayPreferences` 的 `CustomPrefs` 是空的，别在那里找。

## ⭐ 新季度必须自动开库，否则下一季不会自己出现

`fetch_season_anime.py` **只抓元数据**，不建目录也不建库。
`vod_new_quarter.py` 补上这一环：算当前季+下一季（提前 45 天）→ 抓 AniList（**连接间歇性失败，必须重试**）
→ `content_filter` 过滤 → 建 `XXXX年-X季番` 目录 → 建同名季度库 → 更新 OrderedViews → 扫库。

⚠️ 两个坑：
- **未开播的不建占位**（`build_one` 对 `aired_count<=0` 返回「尚未开播」）。
  所以新一季刚建库时只有少数已开播的条目，这是正常的，随开播由 cron 补齐。
- **抓取为空时不要建空库**，否则客户端多一堆空季度。

挂 cron 每周跑即可（`~/.hermes/scripts/vod_quarter_weekly.py`，无新季度时 stdout 空 = 静默）。

## ⭐ 入库过滤要用人工名单，不能只信 AniList 的 genres

`content_filter.py` 是常驻模块：低分 <5 / 儿童幼儿向 / 🔞成人向。
**AniList 的 genres 极不可靠** —— 2319 部里只有 6 部标了儿童向，
靠 genre 会漏掉绝大多数。所以名单由人工逐条判定后固化在 `references/`，
**按名字匹配，禁止手工数索引**。

验收口径：**查「当前库里还有没有名单上的作品」**，而不是数回收站有多少
（回收目录可能是英文名，按中文名匹配会严重少算）。

## 🔴🔴 换库路径后必须跑「全局扫库」，定向刷新不会 prune 旧条目

把库路径从本地 strm 目录切到网盘真视频目录后：
- `POST /Items/{libraryId}/Refresh`（定向刷新）**只更新已有条目，不会删掉指向旧 strm 的集**。
  实测等 7 分钟 `RunTimeTicks` 仍全 None，`Fields=Path` 一看全还是 `.strm`。
- 必须 `POST /ScheduledTasks/Running/{扫描媒体库的Id}`（**全局**扫库）才会 prune。
  实测电视剧 12 集立刻变成 12/12 RT 有值 + 全部指向 `.mkv` + `DP/DS=True`。
- ⚠️ **切路径与触发扫库不能交错**：若上一轮全局扫库仍 Running 时改了另一个库的路径，
  那个库本轮不会被重扫 ⇒ 必须等 Idle 后再触发一次。
- 本地 strm 目录**原样留着当备份**即可（零数据删除），只要它不在任何库路径下就不再被扫。
- 完工判据仍是 `State==Idle` 或计数连续多轮不变；网盘 FUSE 上逐个 probe 很慢
  （实测 1016 集要几十分钟，计数 40→43→64→126 稳步涨是正常的，别当卡死）。

## 🔴 播放不通会连带拖死弹幕与片头片尾，别当三个独立故障

`RunTimeTicks=None`（读不到视频）时：
- 弹幕匹配扫描**卡在个位数百分比**爬不动；
- 媒体分段扫描**Completed 但 0 个分段**（无法做音频指纹）。

⇒ 先修播放。实测播放一通，弹幕插件立刻自行恢复，日志出现
`[bilibili] 成功匹配` + `弹幕下载成功`（累计 834 条）。不要先去调插件配置。

## 🔴 Jellyfin 12.x 日志端点变了

- 列表：`GET /System/Logs`（**`/Logs` 返 404**）。
- 下载：`GET /System/Logs/Log?name=<log_YYYYMMDD_NNN.log>`，
  **必须带 `Authorization: MediaBrowser …, Token="…"` 头**；
  只用 `?api_key=` 查询参数会 **401**（与 `/Items` 不同）。
- `/System/Logs/<name>` 是 404，别猜。
- 异常续行（`MediaBrowser.Common.FfmpegException: …`）**没有时间戳**，
  按时间过滤要先定位它上面那条 `[ERR]` 行，否则会把历史错误全算成新增。

## 🔴 成人过滤必须叠加 AniList `isAdult`，只看 genres 会漏僧侣档

ComicFesta「僧侣档」短篇在 AniList 上 genres 只有 `Ecchi/Comedy`，
但 **`isAdult=True`** ⇒ 只按「genres 含 Hentai」会漏。
判定改为 **genres 含 Hentai **或** `isAdult=True`** 即排除。
简介里出现 `complete edition with explicit scenes` / `Comic Festa Anime Zone`
是同一类作品的铁证。注意同系列的**电视删减版**可能 `isAdult=False`，
这类边界作品交用户决定，不自行删除。

## 🔴 夸克网盘 FUSE 不支持 rename，改名必须走官方 CLI

- 挂载上 `os.rename` **同目录改名与跨目录移动都返回 `Errno 22`**；
  `mv` 报「不能移动到自身的子目录」（FUSE stat 误判）。
- 官方 CLI 有 `rename` / `rename-revert`（`renameFilesBatch` → `/open/v1/file/rename/batch`），
  `rename --items-file <json>` 批量改名并返回 **batch_id，可整批撤销**。
- ⚠️ `help` 首屏会截断，**必须 `help | tail`** 看全，否则会误判「没有 rename」。
- 回读优先用挂载 `ls`（`browse --all` 对 170 个目录分页会超时）。
- 动手前先证「CLI 授权账号 == 挂载账号」：`browse --parent-fid 0` 与挂载根目录
  逐项比对，全一致才写。

## 🔴 Bangumi 必须直连，走代理会超时

`api.bgm.tv` 经实例代理稳定超时（25s/20s/15s 全失败），**直连 200、约 2 秒**。
而 AniList 相反：直连不通、只能走代理。两者别用同一套网络策略。
