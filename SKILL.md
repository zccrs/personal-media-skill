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
- `scripts/vod_newep.py` — 追新集：遍历**已登记追番** → OpenList 免密分享列目录发现新集 →
  建 http strm 进点播库（多版本择优取一版）→ 记 vod_downloads 台账供 vod_notify 通知。
  `--apply` 落地，默认 dry-run。由 vod_follow_tick.sh 每 30 分钟调用。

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

## 🔴 小雅/AList 只当「片源 + tmdb 参考」，成品必须落自己的网盘

用户口径（2026-12-15 明确）：**小雅那台 AList 只是找片和核对 tmdb 的参考**。
若它那里有更好的版本，可以**通过它拿直链**，但**必须下载进我们自己的网盘**
（夸克优先、115 fallback）——因为**别人库里的资源随时会失效**，不能长期依赖。

⇒ 禁止把生产 strm 长期指向小雅；禁止用「小雅有」当作「已入库」。
⇒ 也不要做「两边重合度量化去重」这类分析，用户不需要。

**它的库长什么样**（便于找片）：`/动漫/合集（115）/<A-Z>/中文名 (年份) {tmdb-ID}/Season NN/`
命名与本技能规范一致，可直接按 tmdb ID 核对是否同一部；里面是**真视频**
（实测 `全职猎人 S01E01.mkv` 6.1GB，配套 `.ass`/`.nfo`/缩略图）。

**取直链**：`GET <base>/d/<URL编码后的路径>` → 302 → 上游 CDN 签名地址。
- 🔴 路径含中文/空格/`{}`/全角括号，**必须 `quote(path, safe="/")`**，
  否则 curl 报 `URL rejected: Malformed input to a URL function`。
- 🔴 `/p/`（代理）与 `/api/fs/search` 常被反代挡成 **403**，只能逐层 `POST /api/fs/list`。
- 🔴 `/dav/` 是 **401 Basic realm="alist"**：AList 的 WebDAV 要求该用户**设有密码**，
  `guest` 是空密码游客 ⇒ Basic 过不去。`/webdav/` 等返 200 但是 SPA 首页 HTML，不是 DAV。
- ⭐ **这解开了「自己拼 115 直链全 403 invalid signature」的死结**：签名必须由
  持 cookie 的服务端带正确 UA 生成，agent 自己拼拿不到有效签名。
- 实测下载速度 **18.3 MiB/s**（6.1GB 单集约 5 分钟），本地中转再上传网盘可行。

**入库路线**：拿到直链后 → 115 `clouddownload_task_add_url`（服务端直取，最省带宽）
或本地下载后上传夸克 → **按命名规范归位** → 回读字节数 → 全局扫库。
⚠️ 115 离线不会落到指定 cid，完成后必须 `fs_rename`+`fs_move` 归位并回读。

### 🔴🔴 大文件一律走网盘离线下载，禁止「本地下载→写挂载」绕路

用户口径（2026-12-15）：**视频等大文件必须用网盘自带的离线下载**
（115 `clouddownload_task_add_url`；夸克无离线则用 `saveas` 转存），
**不要先下到本地再往懒猫挂载目录写** —— 那等于同一份数据走两趟，
既占本地带宽又占磁盘，纯属绕路。

⇒ 🔴🔴 **元数据全部在本地，一个字节也不往网盘写** ——
包括 **nfo / 海报 / 背景图 / 字幕 / 弹幕 xml / strm**，全部在**本地**媒体库目录。
网盘只存**视频本体**，别无其他。
⇒ 所以「往挂载写小文件」**这个场景根本不存在**。不要再提、不要再给它留例外。
这是「元数据全本地、避免大量占用网盘 API」这条规则的**直接推论**，
不是另一条可选方案；把它写成「挂载直写只留给小文件」等于推翻已定方案。
⚠️ 离线下载需要网盘登录态；115 登录**优先非 web 端**（见下一节）。

### 🔴 115 登录要用非 web 端，否则被用户自己的浏览器顶掉

115 **每个 app 端有独立会话槽**。`login.py --app` 支持 10 个：
`web / android / ios / linux / mac / windows / tv / alipaymini / wechatmini / qandroid`
（脚本默认 `tv`）。
- 🔴 `web` 与用户浏览器**共用会话槽** ⇒ 用户在网页一登录就把 agent 顶掉，
  表现为 `user_info` 仍通、但 `fs_search` / 离线接口报 **`errNo 990001 登录超时`**。
- ⇒ **用 `tv` / `alipaymini` / `wechatmini` 等独立槽**，用户正常用手机和浏览器都不影响。
- 出码：`./.venv/bin/python scripts/login.py --app tv --no-open --qr-path <共享目录/新文件名.png> --timeout 300`
- 🔴🔴 **脚本原本把 token 接口写死成 `web`**（`TOKEN_URL=.../api/1.0/web/1.0/token/`），
  `--app` 只作用于最后换 cookie 的 `passportapi.../app/1.0/{app}/...`。
  后果：**二维码仍以 web 身份创建，App 扫出来还是提示「登录网页版」、照样会被顶掉**。
  修法（已打）：把 token 与二维码图片两个 URL 都参数化：
  ```python
  token_url = f"https://qrcodeapi.115.com/api/1.0/{app}/1.0/token/"
  qr_url    = f"https://qrcodeapi.115.com/api/1.0/{app}/1.0/qrcode?uid={quote(uid)}"
  ```
  各端 token 接口均实测可用（web/tv/alipaymini/wechatmini/android 均 `state:true`）。
  重装技能会把这两行改回去，需重新应用。
- ✅ **tv 端实测完全可用**：扫码后 `fs_search` 命中、离线任务接口正常（配额 2955/3000）。
  ⇒ `lib.py` 的「文件接口必须用 web」是作者假设，**不成立**。
- 登录成功唯一标志＝`~/.115-cookies` mtime 更新且非空；扫码后必须**实测 `fs_search`**
  确认该端能用于文件接口（`lib.py` 的 `FILE_LOGIN_HINT` 只是作者假设，不代表别的端不行）。

### 🔴🔴 115 挂载能力边界（只用于**读**，不要往里写）

切勿把「115 API 需要 cookie」误推成「读不了 115 里的文件」——**两条独立通道**。
`<M115_MOUNT>/...` 是 **`drwxrwxrwx` fuseblk**，实测：

| 操作 | 挂载直写 | 需 115 登录？ |
|---|---|---|
| 读 / `ls` / `ffprobe` | ✅ | **不需要** |
| **创建文件 / 覆写 / `mkdir -p`** | ✅ | **不需要** |
| 改名 / 移动（`mv`、`os.rename`） | ❌ | 需要（API 或 OpenList）|
| 删除（`rm`） | ❌ **返回 0 但文件还在（假成功）** | 需要 |

⭐ 曾实测「从小雅 `/d/` 直链边下边写进 115 挂载」20,971,520 B / 2.4s = 8.44 MiB/s，
字节回读一致 —— **只证明挂载可写，不是生产路线**。
🔴 **这条路已废弃**：大文件走离线下载，元数据在本地 ⇒ **没有任何往挂载写的场景**。
挂载只用来 **`ls` / 读 / `ffprobe` / 字节数核对**（这些不需 cookie，很有用）。
⚠️ `filedrop_move` 对 `.remotefs` 报 `mkdir <NETDISK_ROOT>/.remotefs: file exists`，
也写不了 ⇒ 删/改/移一律走 **115 API**（`fs_move` / `fs_rename` / `fs_delete`）。
🔴 **不要在网盘上建探针文件**：挂载上建的自己删不掉（`rm` 假成功），
会留在库里被扫到，还得额外走 API 清理。要探针就建在**本地**或**回收站**。

## 🔴🔴 追新集链条（vod_follow_tick.sh）的三个实测坑
1. **OpenList 分享列表有服务端缓存**：刚离线归位的新剧目录/新集，`fs/list` 用
   `refresh:false` 看不到（挂载上明明有）。**必须 `refresh:true`**。
2. **点播库按季度分库，库名=「2026年-秋季番」**，不叫「新番点播」：定向刷库按
   名字前缀匹配「新番点播」永远刷不到。vod_newep 把点亮过的季度记进
   `state/vod_newep_changed.json`，tick 按季度名刷。
3. **本地 strm 命名风格不一**：青之箱2024 目录里叫 `Ao no Hako - S01E01.strm`，
   2026 目录里叫 `青之箱 - S02E01.strm`。判「该集是否已点亮」必须按 `SxxExx`
   模式匹配目录内文件，不能按「文件夹名 - SxxExx」拼路径，否则会把已点亮的集
   当新集重写一遍。
4. **幂等**：`vod_follow.plan` 的 have 必须并入下载台账里已归位/12h内在途的集，
   否则 downloaded 恒为空 ⇒ 每轮 tick 把全部集重新提交离线（实测整天反复重下）。
   off_archive_auto 归位成功即回写 rec.downloaded。
5. **tick 末行 `vod_notify | grep -v` 无输出时 grep 返回 1** ⇒ cron 误报 error。
   必须 `|| true`。
6. **选版对比明细必须随 best_for 传出**：`vod_follow.best_for(cands)` 返回
   `(best, ranked)` 二元组——best=ranked[0][1]，ranked=完整打分列表。
   `vod_notify` 选定阶段与 `start_dl` 都消费 ranked[:3]，列出
   字幕组·分辨率·位深·码率·中字+理由；start_dl 把 top3 写进台账。
   蜜柑 RSS 只给体积不给码率 ⇒ mikan_episodes 按单集 24min 估算
   bitrate_kbps（标 bitrate_est，展示加 ~），否则码率列恒为 ?。
7. **弹幕刷新守卫在写入端**：`danmaku_apply.py` 覆盖前比较本地旧 XML 条数，
   `old >= merged` 一律保留本地（--force 才绕过）。只在 danmaku_refresh 里
   事后对比拦不住截断结果落盘。strm 无法 ffprobe 时用旧 XML 最大时间戳
   当裁剪上限，防 UP 主合集分P尾部弹幕倒灌。
8. **cron HOME=~/.hermes/home**：B站 cookies 兜底路径必须写绝对
   `~/.bili-cookies.txt`（config.yaml 与 danmaku_plan 兜底都已改），
   用 ~ 会静默跑空。另：`state/lzc_proxy.env` 只赋值不 export，手动跑
   mikan 相关脚本必须 `. 文件 && export LZC_PROXY_BEARER`，否则无票据
   走代理 6 次重试挂满 10 分钟。

## 🔴🔴 点播占位是**设计**，不是缺陷 —— 永远不要「批量补片」

用户原话：**「为啥25570条占位要补片？我说了这些是我添加为喜爱时再下载视频，日常没有视频。」**

点播库（`新番点播`）的定位是**全量目录超集**：条目常年在、**日常没有视频本体**。
只有用户**点❤收藏**（或播放占位卡）时才去取那一部的片源：

| 触发器 | 脚本 | 判据 |
|---|---|---|
| 收藏即追番 | `~/.hermes/scripts/vod_follow_tick.sh` | SenPlayer 点❤ → 选最优片源 → 115离线 → 归位改名 → **vod_newep 分享发现新集→建strm** → 定向扫库 |
| 播放触发 | `~/.hermes/scripts/vod_watch.sh` → `vod_watcher.py` | 播放了占位条目 |

⇒ **「25570 条占位无片源」不是待办、不是缺口、不是故障**，是正常状态。
把它列进「待做/需离线补源」是错的（2026-12-15 我犯过，被用户当场纠正）。
两个 cron 都是事件驱动，**没有任何批量补片入口**，也不许加。

## ✅✅ 免密分享直链：给**已在网盘**的片子点亮 strm（零下载）

2026-12-15 端到端实测打通。用途**只有一个**：网盘上**已经有**这部片子时，
把对应 strm 指向它，省掉一次下载。**不是**用来给两万占位「补片」的。

**三步拿到 URL**（OpenList v4.2.10，`https://<OPENLIST_HOST>`）：
1. 🔴 **分享 ID 当「路径」传给 `fs/list`**，不是调 `/api/share/get`（后者对游客返 401，
   我据此误判「分享必须登录」并被用户当场纠正）：
   `POST /api/fs/list {"path":"/@s/<分享ID>"}` → **200**，逐层下钻同样用 `/@s/<id>/子路径`。
2. `POST /api/fs/get {"path":"/@s/<id>/…/xxx.mkv"}` → `raw_url` 形如
   **`https://<OPENLIST_HOST>/sd/<分享ID>/<URL编码路径>`**，`sign` 为空（免密分享不需签名）。
3. 把这个 https URL 写进 strm → **全局扫库** → 定向刷新该条目 → 可播。

**实测铁证**（青之箱 S02E01，指向 115 真片）：
```
定向刷新后 RT=14260080000 → 23.8 分钟，DP=True DS=True TC=True
JF /Videos/{id}/stream?static=true → HTTP 206，262144 B，魔数 1a45dfa3
Content-Range: bytes 0-262143/812628089   ← 812MB 真片全长
```
速度：经标准 CONNECT 代理 **14.1 MiB/s**；同网段容器（aios）**直连即通**。

## 🔴🔴 Jellyfin 12.x 的 Web 是 React 重写版，路由没有 .html 后缀 —— 自动登录会「丢失」

给 Jellyfin 做的 LPK 靠 `application.injects` 的 `builtin://simple-inject-password`
自动填登录页账号密码；`when` 写的是旧 hash 路由，升到 12.x 后**全部失配**，
商店审核直接驳回「**自动登录丢失**」（实测审核单 25388）。

实测（Jellyfin 12.4.0，main.bundle 520KB）：
- `login.html` 在 main bundle 里 **0 次引用**；路由表变 `path:"login"` / `path:"wizard"` / `path:"userprofile"`，
  **全部不再带 .html 后缀**。
- 真实登录页地址：`/web/#/login?serverid=<id>&url=%2Fhome`。
- ⇒ `when` 必须改成 `/web/*#/login*` + `/web/*#/wizard*`（userprofile 同理去 `.html`）。
- ✅ **输入框选择器没变**：`#txtManualName` / `#txtManualPassword` / `.manualLoginForm`
  在 login chunk（`session-login-index-html.<hash>.chunk.js`）里依然存在。

定位手法（比盲猜快得多）：
1. `GET /web/index.html` → 拿 `<script>` 列当；`GET /web/main.*.bundle.js` 搜 `path:"…"` 拿整张路由表。
2. chunk 文件名得从 `runtime.bundle.js` 算：`s.u` 里有 id→名字表 + id→hash 表，
   拼成 `<名字>.<hash>.chunk.js`（不是 `<id>.chunk.js`，那样 404）。
3. 更直接：**用浏览器打开登录页读 `location.href`**（免登录访问即会重定向到登录页）。
   ⚠️ `browser_exec` 里 `os.chdir` 无效、`load_cfg()` 可能拿到空 `base` ⇒ 直接硬写 host。

改写 LPK 时记得：build 脚本要能**重复生成**这个修复（改 build.py 的替换逻辑，不改 build/ 产物），
否则重跑一次 build 就把修复冲掉了。

## ⭐ 点播目录里的小 mp4 是「占位卡」不是坏文件

`新番点播` 下有一千多个 **32KB / 8 秒**的 mp4（实测 1101 个在当季 + 27 个在下一季）。
它们是 `scripts/vod_placeholder.py` 故意造的**点播占位卡**（播放即由 `vod_watcher.py`
触发离线下载），**不是假 stub 也不是 bug** —— 普查时不要当坏文件清掉。
判别：`ffprobe` 有 `duration≈8s`、体积 30–65KB、文件名按 `SxxExx` 规范。
⚠️ 旧写法（本地路径占位 strm）才会被 JF 忽略而不可播；能播的叫占位卡。

## 🔴🔴 判可播只认「真去拉流」，`RunTimeTicks` 会骗人

批量把占位 strm 改成远程 URL 后，**扫库/定向刷新都可能不回填 `RunTimeTicks`**
（日志只见 `File changed, pruning extracted data`，没有 ffprobe 行），
于是 `RT=None`、`MediaSources` 为空，看起来「没生效」。
**但实际已经能播**。2026-12-15 实测 120 条改写后 RT 全 None，
而逐条 `GET /Videos/{id}/stream?static=true` + `Range: bytes=0-32767`
全部 **HTTP 206 + 真视频魔数 + 真实全长**（532MB / 2.4GB / 1.4GB…）。

⇒ **验收判据**：`HTTP 206` 且魔数 ∈ {`1a45dfa3`=MKV, `ftyp`=MP4} 且
`Content-Range` 的全长 > 1MB。**别只看 MKV**——网盘里大量 MP4（`ftypisom`），
只认 MKV 会把好文件误判成失败。
⇒ RT 缺失只影响时长显示，不影响播放；不要为了 RT 反复触发全库扫库。

### 🔴 三个必踩的坑
1. **路径式代理 `/proxy/1/<url>` 会把 `%20`/`%7B` 改写掉** ⇒ OpenList 报
   `500 failed get sharing link`。**必须用标准 CONNECT 代理 `curl -x http://user:pw@host:port`**。
   我曾因此误判「免密直链不可用」，还去试双重编码/cookie jar/加 sign，全是无效弯路。
2. **先改 strm 再扫库**。条目虽然早已存在（`File changed, pruning extracted data`），
   但旧内容是本地路径时 JF 直接丢弃、不会去试 URL。
3. 🔴 **按名字 `SearchTerm` 搜不到这些条目**（索引问题），会误判「没入库」。
   正确查法：`/Items?ParentId=<SeriesId>&Recursive=true&IncludeItemTypes=Episode&userId=`。
   实测搜「青之箱」只返回 115 的 10 集，而本地系列下实际有 **12 条 strm 条目**。

⚠️ `<OPENLIST_HOST>` 只解析到 IPv6 ULA `fc03:…`（= `<USER>.heiyu.space`），
agent 容器直连不通；同网段的 Jellyfin/aios 可直连。测连通性要在**同网段实例**上做。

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
- `<NETDISK_ROOT>` **根是本地盘**，只有 `.remotefs/` 是远程挂载。
- 用 `GET /Environment/DirectoryContents?Path=…` 问 **Jellyfin 自己**能读什么；
  它的路径比 agent 侧**多一层用户名目录**，且**返回的是列表不是 `{Items:[]}`**。
- 切库路径：`POST /Library/VirtualFolders/Paths` 的 **body 必须带 `Name`，且 body 的 Name
  才是目标库**（写错会静默加到别的库，返 204）；先加后删，全库回读 `Locations`。
- 本地 nfo 的标题/简介取 **Jellyfin 当前值**，否则会把已中文化的标题改回英文。
- 🔴🔴 **JF 与 Emby 的网盘挂载前缀不同**：JF 是 `<NETDISK_ROOT>/<USER>/<SHARE_DIR>/…`
  （**带 <USER>**），Emby 是 `<SHARE_DIR>/…`（不带）。
  给 JF 写 Emby 的路径 ⇒ 路径在它容器里不存在 ⇒ **库扫成 0 条目**（HTTP 全 204，不报错）。
  改路径前先 `GET /Library/VirtualFolders` 看**同服务器其它正常库**用的前缀，照抄。
- 🔴🔴 **JF 不认「季度」这一层目录**：本地三大库是 `<类>/<季度>/<作品>/Season NN`，
  比网盘多一层 ⇒ JF 把**季度目录当剧名**（出现「2016年-春季番」这种 Series）。
  **Emby 能正确穿透，JF 不能**。解法：把**每个季度子目录各加为一条库路径**
  （一个库可挂多条），JF 就看到 `<作品>/Season NN` 了。实测动漫 17 条路径 → 20 部剧名正确。
  点播库天生无此问题，因为它的库路径本来就指到季度目录。
- ⚠️ `POST /Library/VirtualFolders/LibraryOptions` 的 `PathInfos` 是**追加**不是替换 ⇒
  加完新路径要显式 `DELETE .../Paths?name=&path=<旧>` 删掉旧的，再回读 `Locations`。
- 🔴🔴 **JF 12.4 改库路径：`POST /Library/VirtualFolders/Paths` 返 404（路由不存在）**，
  但 `DELETE /Library/VirtualFolders/Paths?name=&path=` **却返 204 成功** ⇒
  照「先加后删」写脚本会**把库路径删空、内容全没**。实测踩过。
  ✅ 正确做法：`GET /Library/VirtualFolders` 取该库的 `LibraryOptions`，
  把 `PathInfos` 改成 `[{"Path": 新路径}]`，再
  `POST /Library/VirtualFolders/LibraryOptions` body=`{"Id": <ItemId>, "LibraryOptions": lo}`
  → **204**，回读 `Locations` 确认。这样还能保住刮削器设置。
  ⭐ 铁律：**加路径必须回读确认成功，再删旧路径**；不能只看 HTTP 码就往下走。
- 🔴 **换库路径会清空所有合集引用**（条目 ID 重建）⇒ 建组必须按名字重新解析 ID。
  切之前先快照合集成员名字（`jf_boxset_snapshot.py`），并算「三大库作品 ∩ 合集成员」
  评估影响面；若同名作品在别的库里另有副本，合集里仍会显示该标题，影响可忽略。
- 🔴🔴 **多版本策略（2026-12-15 用户拍板）：默认不做多版本。**
  追番/点播一律走 `quality.pick_best` **择优取一版**（干净4K修复 > 动漫10bit > 中字 >
  可信组 > 分辨率 > 码率）。**不要**主动「把某番所有字幕组都下下来」——我提过这个方案，
  用户明确否掉：「点播时多版本先不做，先用现在的方式选择最优的」。
  ⭐ **但如果因为用户的明确要求，某部实际下载了多个版本，就保留多版本**，
  不许去重、不许删旧版、不许合并成一版。此时按下面的命名规范让播放器能切换。
  代码侧已确认：`vod_core.py` / `off_archive_auto.py` / `quality.py` **没有任何去重或删版逻辑**。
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
   `<M115_MOUNT>/<库路径>/<剧目录>/Season NN/`。
   ⚠️ 路径视角：`/lzcapp/media/RemoteFS/<USER>/...` 是 **Jellyfin 容器内**视角，
   agent 侧是 `<NETDISK_ROOT>/.remotefs/...`，JF 的 Path 多一层 `<USER>` 要去掉。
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

### 🔴🔴 `TranscodingProfiles: []` 会把 10bit HEVC 全判「不可播」——这是最常见的假阴

只声明 `DirectPlayProfiles` 而把 `TranscodingProfiles` 留空，等于告诉服务端
**禁止转码**。于是 **HEVC Main10（10bit）+ FLAC** 的压制版一律
`DP=False / DS=False / SupportsTranscoding=False`，看起来像「文件坏了」。
而**动漫优先 10bit 正是画质偏好**，这类文件本来就该走转码 ⇒ 用这种 profile
验收必然得出「大部分不可播」的错误结论（实测 28 条抽样只有 9 条 True）。

辨别特征：`DP=False` 但 **`RunTimeTicks` 与 `Size` 都是真实值** ⇒ 文件读得到，
是 profile 声明问题。对照实验一眼看穿：

| 文件 | 容器 | 视频 | 音频 | 精简 profile |
|---|---|---|---|---|
| 灵笼 | mp4 | hevc Main **8bit** | aac | DP=True |
| 鬼灭之刃 | mkv | hevc **Main 10** | **flac** | DP=False |

正确 profile 必须带转码档：
```python
"TranscodingProfiles": [{"Container":"ts","Type":"Video","VideoCodec":"h264",
                        "AudioCodec":"aac","Context":"Streaming",
                        "Protocol":"hls","BreakOnNonKeyFrames":True}]
```
补上后同样 4 部全部 `SupportsTranscoding=True` 且生成 `TranscodingUrl`。

**决定性验收＝真去拉转码分片**（`SupportsTranscoding=True` 本身仍只是「计划可行」）：
1. `POST /Items/{id}/PlaybackInfo` 取 `MediaSources[0].TranscodingUrl`（形如 `/videos/<id>/master.m3u8?…`）
2. GET master → 取第一个非 `#` 行得 `main.m3u8?…`
3. GET variant → 数分片（整集实测 474 个）
4. GET 首个 `.ts` → **HTTP 200 + 首字节 `0x47`（MPEG-TS 同步字节）** 才算真能播

🔴 **相对 URL 必须 `urljoin` 到上一级目录**：`main.m3u8` 是相对 `/videos/<id>/` 的，
直接 `host + "/" + sub` 会拼成 `host/main.m3u8` → **404**，极易误判成「转码失败」。
每级都用 `urljoin(上一级的 resp.geturl(), 下一行)`。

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
`/Items` 的 `Path` 形如 `<NETDISK_ROOT>/<USER>/<SHARE_DIR>/…`，
agent 侧真实路径是 `<SHARE_DIR>/…`。
拿 Path 直接 `os.path.isdir()` 会全部判 False（脚本静默跑空、计划数 0）⇒
读写本地文件前先 `.replace("<NETDISK_ROOT>/<USER>/", "<NETDISK_ROOT>/")`。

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

## ⭐⭐⭐ 片头片尾（OP/ED）在 strm 库里的唯一可行解：自算指纹 + 注入插件 API

**根因**：JF/Emby 都**不探测 strm 指向的远程视频** ⇒ `RunTimeTicks=0`、
`Container=strm`、`Size=285`，Intro Skipper 自身的音频指纹分析永远跑不出结果
（日志 `ffmpeg did not exit within 10000ms; killing process`）。

**三条死路（都实测过，别再试）**：
1. 往本地 nfo 写 `<runtime>` → JF 的 episode nfo 解析器**不读**，且下次刷新会用它自己的
   nfo 覆盖掉（连 `lockdata=true` 也拦不住）；
2. `POST /Items/{Id}` 直接改 `RunTimeTicks` → 返回 204 但**不持久化**，回读仍 0；
3. 把 strm 内容换成网盘 FUSE 本地路径（Emby 支持本地 strm）→ 刷新后仍 `container=strm size=0`。

**✅ 可行解**：绕过服务端探测，自己算时间点再写进插件数据库。
- 指纹：`ffmpeg -t 300 -i <挂载路径> -map 0:a:0 -f chromaprint -fp_format raw out.raw`
  （ffmpeg **自带 chromaprint muxer**，无需 fpcalc/numpy；约 4.7s/集，2402 帧 ≈ 0.128s/帧）
- 片尾用 `-sseof -300` 取尾部；跨集比对找最长公共连续段（Hamming 容差 ≤8，允许 ≤6 帧间隙）
- **必须逐级收紧容差 (8→5→3→1) 并约束长度 45~150s**，否则会匹配到整个 300s 窗口（假阳）
- 写入：`POST /Episode/{itemId}/Segments`，body `{"Type":"Introduction"|"Credits","Start":秒,"End":秒}`
  → **201**；回读 `GET /Episode/{itemId}/Segments` → 200 列表。
  ⚠️ 路由前缀就是裸 `/Episode/...`，**不是** `/Plugins/Intros/Episode/...`（后者 404）。
- 实测山田 13 集：OP 一致 ≈92s、ED ≈91s（ED 结束于片尾前约 27s，后面是下集预告），12/13 写入成功。
- Emby 4.10.3.0 **没有**可注入的 MediaSegments API（`/Items/{id}/MediaSegments` 404，
  `/Videos/{id}/MediaSegments` 500 走转码）⇒ Emby 侧只能靠 Premiere 自分析。

## 🔴 单集剧照：JF 抓得到但**不会**写进媒体文件夹，必须自己落盘

- 开 `ImageFetchers Episode=[TheMovieDb]` + `SaveLocalMetadata=true` 后，JF 确实抓到真剧照
  （字节与剧集海报不同），但媒体目录里 `*-thumb.jpg` 始终 **0 张** —— strm 条目不落盘。
- 解法：`GET /Items/{id}/Images/Primary` 下载后自己写成 `<strm基名>-thumb.jpg`。
  **不需要 TMDB key**（JF 用内置 key，我们借它当代理）。
- 判「是真剧照还是海报兜底」：比对单集 Primary 与其 **SeasonId/SeriesId** 的 Primary md5，
  相同即兜底，跳过。
- 🔴 `jellyfin_client.CLIENT_HDR` 是**字符串不是 dict**！
  `urllib.request.Request(url, headers=CLIENT_HDR)` 会抛异常 ⇒ 必须
  `{"Authorization": CLIENT_HDR + f', Token="{j.token}"'}`。曾因这个 bug 误判「520 集全无真剧照」。

## 🔴 判重口径：跨库两条是**设计**，只有同库内拆条才是 bug

- 动漫库 + 点播库各有一条同作品 = 「点播永远最全」的超集设计，**不是重复**。
- 名称归一化**不得**把「第二季/第三季」并成一部（粗筛 73 组里绝大多数是这种误判）。
- 判定必须**两边都是真视频(http strm)且指向同一网盘文件**；把「两边都是占位卡」算重叠会
  因不同作品同集号而大量误判。收紧后同库真重复 = **0 组**。
- JF **丢弃 nfo 里的 anilist provider**（`<anilistid>` 不入库）⇒ 判重只能用 tmdb/tvdb id + 名称。

## 🔴 点播库按季度分独立媒体库 —— 新建年份目录必须同时建库

Re:Zero(2016) 合并后条目不出现，根因是点播只有 2021秋–2027冬 的季度库，
**没有「2016年-春季番」库** ⇒ 新目录不在任何库的扫描范围。
按现有季度库结构补建该库即可，**不要**去改目录年份迁就已有库。

## 🔴 开图片抓取器时必须清空 MetadataFetchers，且只对真视频库开

- 不清 `MetadataFetchers` 会覆盖已写好的中文标题/简介。
- 点播库有 2.5 万张占位卡，全开会造成海量无效请求 ⇒ 白名单只放 动漫/电影/电视剧。
- `ReplaceAllMetadata=true` 的定向刷新会**清空该集简介**（实测把山田 E01 的中文 plot 清成
  `<plot />`）⇒ 日常刷新一律用 `false`。
- Bangumi 与 TMDB **都没有**在播新番的分集简介（香格里拉 S02 / Re:Zero S04 / 冰之城墙 S02）
  ⇒ 这类缺口是「无源」，如实报告，不要编造，也不要为此长期开着 TMDB episode 抓取器
  （会拿英文标题覆盖 Bangumi 中文标题）。

## ⭐ 点播库的 `.mp4` 是占位卡，不是「视频下载到本地了」

725 个 `.mp4` 每个约 **35653 字节 / 8 秒**，合计 0.03 GiB。
JF 报它们 `h264/8bit` 是占位卡的真实流信息，**不是画质问题**，别当成需要换版的残留。
判「视频是否违规落本地」要看**总字节量**，不能只数扩展名。

### OP/ED 实施补充（踩过的坑）

- **`GET /Episode/{id}/Segments` 返回裸 list**，不是 `{"Items":[...]}`。
  按 dict 解析会得出「段全丢了」的假结论（我据此误判过一次，实际 57/57 都在）。
  正确：`arr = r if isinstance(r,list) else r.get("Items",[])`。
- **POST 是幂等的**：同一 itemId+Type 重复写返回同一个 `Id`，不会产生重复段。
- **指纹缓存键必须用 md5**，不能用内置 `hash()` —— 后者每进程随机化，
  跨运行永不命中，导致每次重跑都重新解码（实测慢 10 倍以上）。
  缓存落 `state/fp_cache/`，ffprobe 结果落 `state/probe_cache.json`。
- **增量判据**：state 里该季 `episodes` 条数 == 当前真 strm 条数 ⇒ 跳过；
  有新集则自动重跑整季。`FORCE=1` 强制重算。
- **state 的 key 是相对「媒体库」根**（含 `动漫/` 前缀），换 ROOT 时要迁移旧 key，
  否则已完成的季会被当成新季重跑。
- **合集归组兜底**：未开播新番 nfo 没有 `<premiered>`，JF 的 `PremiereDate` 为空。
  从路径里的 `YYYY年-<春|夏|秋|冬>季番` 反推季度（春4/夏7/秋10/冬1），
  再退到 `ProductionYear`。否则 88 部会被静默排除在季度合集外。
- **Emby 评分回填必须取完整实体**：`GET /Users/{uid}/Items/{id}`（39 字段）再
  `POST /Items/{id}`。用列表接口返回的 DTO 直接 POST 会 **400
  `Value cannot be null. (Parameter 'source')`**，且刷新不会从 nfo 补回来。
- **Emby 无可注入的片段 API**（`/Items/{id}/MediaSegments` 等均 404），
  其片头片尾依赖 Premiere 版自分析 ⇒ OP/ED 目前只在 Jellyfin 侧可用。

### 「已点亮但未登记追番」是真实缺口（2026-12-16 补）

点亮 ≠ 追番：strm 指向真视频只说明这一集能播，**不登记就不会追新集**。
`scripts/register_lit.py` 按 `vod_unfollowed.json` 把已点亮未登记的作品补进
`state/vod_follow.json`（只加登记，不补片、不删占位）。

- 追番季取 `max(seasons)`（老季已完结，追新集只关心最新季）。
- `downloaded` 必须预填已有集，否则每轮重复提交离线。
  ⚠️ 真视频可能在**动漫库**而点播库是占位 ⇒ 三个库都要扫，
  且目录名要用 `stem + "*"` 通配（动漫库带 `{tmdb-ID}` 后缀，点播库不带）。
- `vod_newep.py` 靠 `name`/`tmdb_id` 匹配分享目录，登记时这两个字段必须准确。

### OP/ED 检出率的两个决定性因素（2026-12-16 实测）

**① 参考集必须是「池」而不是单集。**
只用中间一集当参考时，若它恰好是冷开场(无OP)或无ED，**整季判空**。
实测 Re:Zero S01 参考 E13 无 OP ⇒ 25 集全判无；无职转生 S02 同样 0 检出。
改成均匀取 5 集组成参考池、每集依次比对任一命中即采用后：
无职转生 S02 **0 → 18 OP / 14 ED**，全库「整季无检出」**5 → 0**。
增量跳过条件也要跟着改：`prev_ok = 任一集有 seg`，整季判空的季必须重跑。

**② `POST /Episode/{id}/Segments` 的 body 是秒，不是 Ticks。**
正确：`{"Type": "Introduction"|"Credits", "Start": <秒float>, "End": <秒float>}`。
写成 `SegmentStartTicks`/`SegmentEndTicks` 会返回
`400 Start must be non-negative and End must be after Start.`（字段没绑上，全为 0）。

**③ 新集的 item id 会变。** 新集刚入库时解析到的 id 可能在重扫后变化，
导致本地有段但 JF 查不到。`scripts/fix_missing_seg.py` 按**路径**重新解析 id 并补注入。

**④ 检出率低不一定是 bug。** Re:Zero 大量集数冷开场占满、直接跳过 OP，
S02 只有个别集有常规 OP —— 这是作品本身的编排，不要为了凑数放宽长度/容差阈值。
