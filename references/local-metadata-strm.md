# 元数据本地化 + strm 指网盘视频（小雅式架构）

## 🔴🔴 最重要的一条：Jellyfin 的 strm **不认文件系统路径**

Jellyfin 12.x 的 strm 内容必须是 **远程 URL（http/https）**。写本地/网盘文件路径会被直接忽略：

```
[WRN] MediaBrowser.Providers.MediaInfo.ProbeProvider:
      Ignoring invalid or non-remote .strm path in "…/xxx.strm"
```

实测 `POST /Items/{id}/PlaybackInfo`：
```
Container=strm  Protocol=File
SupportsDirectPlay=False  SupportsDirectStream=False
RunTimeTicks=None  Size=152      ← 这是 strm 文件自身大小，不是视频！
```

⇒ **目标文件存在 ≠ 能播**。必须用 `PlaybackInfo` 看
`SupportsDirectPlay/SupportsDirectStream` 与 `RunTimeTicks`，
不能只 `ls` 一下目标路径就宣布可播。

### 所以真实视频库不要用 strm

| 库类型 | 正确做法 |
|---|---|
| 已有真实视频（动漫/电视剧/电影） | **库路径直接指网盘视频目录**，不用 strm。元数据存 Jellyfin 内部库（关掉“写入媒体目录”） |
| 未下载的点播目录（展示用） | 本地 nfo+海报+strm 占位，**当目录用**；想看就下载，下载后到真实库里播 |
| 真要用 strm 播 | 必须有 **HTTP URL**，且该地址要 **Jellyfin 容器自己路由得到**。✅ 已用真实字节验证：AList `/d/` 直链（§12.0b）。❌ 懒猫 WebDAV link-local 直链不可播（§12.0 已废弃） |

本地化对**未下载的大目录**收益最大（成千上千 nfo/strm 不再反复读网盘）；
对已有真实视频的库，改 strm 反而**把能播的库改坏**。

---

扫库时逐文件读网盘 FUSE 会产生大量网盘 API 调用。元数据放本地可以减载，
但**视频本体必须让 Jellyfin 直接读到**（网盘目录或 HTTP URL）。
网盘视频文件、命名、目录规范一律不动（零删除、可回退）。

## 1. 先分清「本地盘」与「远程挂载」

懒猫网盘挂载点 `/lzcapp/document` 的**根是本地盘**（btrfs on NVMe）；
只有 `.remotefs/` 子目录才是各网盘的远程 FUSE。

```
/lzcapp/document/<共享目录>/…            ← 本地盘，读写零网盘 API
/lzcapp/document/.remotefs/QuarkUC-…/…    ← 夸克远程
/lzcapp/document/.remotefs/115-…/…        ← 115 远程
```

判据：`mount | grep lzcapp` + `df -h`。别把整个挂载点当远程。

## 2. ★ 用服务端自己的目录 API 确定它能读什么（不要猜）

agent 与 Jellyfin **不在同一挂载命名空间**：同一条路径两边写法不同，且 agent 看不到对方的挂载。
唯一可靠办法是问 Jellyfin 自己：

```
GET /Environment/DirectoryContents?Path=<路径>&IncludeFiles=true&IncludeDirectories=true
GET /Environment/Drives
```

实测映射（本环境）：

| agent 写入 | Jellyfin 读取 |
|---|---|
| `/lzcapp/document/<共享目录>/…` | `/lzcapp/document/<user>/<共享目录>/…` |
| `/lzcapp/document/.remotefs/<drive>/…` | `/lzcapp/media/RemoteFS/<user>/<drive>/…` |

**Jellyfin 侧多一层用户名目录**（`<user>`）。直接拿 agent 路径去查会 `HTTP 404 Error processing request.`——
那不是权限坏了，是路径前缀不对。

## 3. 迁移做法

本地建库根 `…/<共享目录>/媒体库/<分类>/`，每部剧：

- `tvshow.nfo` / `season.nfo`：**标题与简介取 Jellyfin 当前值**，不要复制网盘旧 nfo
  （否则会把已中文化的标题改回英文）。写 `<lockdata>true</lockdata>` 锁住。
- 海报/背景图：从网盘复制（一次性读，之后扫库不再碰网盘）。
- 每集一个 `<剧名> - SNNENN.strm`，内容 = 该集视频的 **懒猫 WebDAV HTTP 直链**
  （按段 URL 编码；🔴 不能写文件路径，见顶部与 §12.0）。
- 附属（字幕 `.ass/.srt`、弹幕 `.xml`）一并复制到本地同名位置。

视频仍在网盘。strm 必须指 **Jellyfin 容器路由得到的 HTTP 直链**（✅ AList `/d/`，见 §12.0b）；
文件下载到位后即可播。尚未下载的集指向**规范预期路径对应的 URL**，日后文件落到那个位置即自动可播。
⚠️ 不要指向懒猫 WebDAV 的 link-local 地址——Jellyfin 到不了，见 §12.0 废弃说明。

规模参考：166 部点播 + 7 部动漫 + 电影/电视剧，本地仅 **134MB**（几乎全是海报）。

## 4. 切库路径（加新 → 验 → 删旧）

```
POST   /Library/VirtualFolders/Paths?Name=<库名>&refreshLibrary=false
       body: {"Path": "<本地路径>", "Name": "<库名>"}      → 204
GET    /Library/VirtualFolders                → 回读确认两条都在
DELETE /Library/VirtualFolders/Paths?Name=<库名>&Path=<旧远程路径>&refreshLibrary=false → 204
```

先加后删，中间回读，避免库空窗。

### 🔴 body 的 `Name` 才是目标库，不是 query 的 `Name`

Jellyfin 12.x 的 `MediaPathDto` **必填 `Name`**：
- 只传 `{"Path": …}` ⇒ `400 … missing required properties including: 'Name'`
- 传错 `Name`（比如库叫 `115电视剧` 却传 `电视剧`）⇒ **返 204 但路径加到了另一个库**！
  这是静默误写，必须全库回读 `Locations` 才能发现。
- 正确：`body.Name` 与 query `Name` **写成同一个库名**。

误加后用 `DELETE …/Paths?Name=<被误加的库>&Path=<那条路径>` 撒回。

### 空库也要给本地路径

网盘侧为空的分类（没内容可迁移）会被迁移脚本跳过，留着远程路径 ⇒ 仍有网盘 API。
建个空本地目录再切过去即可（无数据风险）。注意先删远程后添失败会造成
`Locations: []` 的无路径库，**务必先加成功再删**。

### 完工判据

逐库回读 `Locations`，并**对每个真实视频库跑一次 `PlaybackInfo`** 确认
`SupportsDirectPlay=True` 且 `RunTimeTicks` 非空。路径全本地不等于完工。

### `/Environment/DirectoryContents` 返回的是 **列表**

不是 `{"Items":[…]}`，直接就是 `[{"Name","Path","Type"}, …]`。
按 dict 解析会得到“0 子目录”的假结论，进而误判路径不存在。

### 远程挂载会自己掉

115 的 FUSE 挂载可能在运行中变空（agent 侧 `ls` 也空）。此时：
- `POST …/Paths` 加该网盘路径会 **404**（Jellyfin 校验路径存在）
- 不要当成自己改坏了；先用 agent 侧 `ls` 对照确认是挂载掉了
- 挂载恢复后再切；夹在中间时保留本地路径比留空路径安全

## 5. 🔴 换路径会清空所有合集引用 —— 必须按名字重建

路径切换后 Jellyfin 删除旧条目、按新路径重建，**条目 ID 全变**。
所有 BoxSet（年份季度 / 周N更新）瞬间变成空壳（实测 26 个里 25 个空）。

⇒ 建组脚本**不能存 ID 复用**，必须每次按 `文件夹名`（Path 尾段）或剧名重新解析当前 ID。
切路径后务必重跑建组，并回读 `ChildCount` 确认非空。

## 6. ⭐ 多版本（字幕组切换）—— 必须同一文件夹的**真实文件**

🔴 旧结论「多版本可以跳网盘 strm」是**错的**：strm 指文件路径不可播（见顶部），
也不会合并。正确做法：把两个版本的**真实视频放同一个 Season 文件夹**：

```
115:/<媒体根>/视频/动漫/冰之城墙 (2026) {tmdb-283428}/Season 02/
  冰之城墙 - S02E01 - SweetSub&LoliHouse 10bit.mkv      410,573,918 B
  冰之城墙 - S02E01 - 桜都字幕组 简繁内封 10bit.mkv     265,250,769 B
  + 两份各自同名的弹幕 .xml
```

命名规律 `<剧名> - SNNENN - <版本标签>.<ext>`，Jellyfin **自动把后缀当版本名**。

### 已完整实证（这才是完工证据）
```
GET /Shows/{id}/Episodes?seasonId=…&Fields=MediaSources
  S2E1  MediaSources=2
     SweetSub&LoliHouse 10bit | 411MB | mkv
     桜都字幕组 简繁内封 10bit | 265MB | mkv

POST /Items/{epId}/PlaybackInfo?userId=…&MediaSourceId=<每个版本>
  ▶ SweetSub : DP=True 23.8分 PlaySession有
     内封字幕: 简体中文-默认-ASS / 繁體中文-ASS
  ▶ 桜都    : DP=True 25.8分 PlaySession有
     内封字幕: [桜都字幕组]简体-默认-ASS / 繁体-ASS
```
两版时长不同是正常的（片头/特典差异）。字幕轨能读出来 ⇒ 客户端真的能切。

### 🔴 PlaybackInfo 的 DeviceProfile 必须声明编解码器
只写 `DirectPlayProfiles:[{"Container":"mkv,mp4","Type":"Video"}]` 会让 mkv 得到
**假的 `SupportsDirectPlay=False`**（时长/体积却是真实的，很容易误判）。
必须同时给 `VideoCodec` 与 `AudioCodec`：
```json
{"Container":"mkv,mp4,mov,ts","Type":"Video",
 "VideoCodec":"h264,hevc,av1,vc1,mpeg4",
 "AudioCodec":"aac,ac3,eac3,dts,flac,mp3,opus,truehd,pcm_s16le"}
```
加上后同一集立刻 `DP=True DS=True`。判「能不能播」前先把 profile 写对。

### 跳网盘拿第二个版本：用 115 离线，不要搬文件
从蜜柑 RSS 拿同一字幕组的 `.torrent` → 115 离线 → 落到目标 Season。
实测 411MB **100 秒**下完，且字节数与夸克那版**完全一致**（410,573,918 B）⇒ 同片源铁证。
⚠️ 离线传了 `cid` 也可能落进自建的种子同名子目录，**完成后必须回读 + `fs_rename` + `fs_move`** 归位；
上传同名弹幕走秒传时返 `fileid=0`，**必须再回读确认条目真存在**。

## 7. 蜜柑 RSS 没有磁力，只有 .torrent 直链

`<enclosure url="https://mikanani.me/Download/<日期>/<hash>.torrent">`。
正则抓 `magnet:` 会全部抓空。正确链路：

1. 经代理下载 `.torrent`（带 Referer）
2. bencode 解码取 `info` 字典的**原始字节**，`sha1` → info_hash
3. 拼 `magnet:?xt=urn:btih:<hash>` → 交 115 离线

实测 265MB 的番 **100 秒下完**（对比本地 BT 冷种 46 小时）。

## 8. 蜜柑绝对集号 vs 季内集号

蜜柑常按**全系列绝对编号**。冰之城墙 S01 有 14 集 ⇒ 蜜柑 `[15]` = `S02E01`，**偏移 14**。
换算前先数清前一季集数，别直接把蜜柑集号当季内集号。

## 9. 「旧版…(待清理)」目录不是可选版本

网盘里 `旧版MP4(待清理)/` 这类目录是**已淘汰的旧片源**（实测 H.264 1322kbps vs 现行 HEVC 10bit 2296kbps），
属新旧替代关系，**不能当字幕组/版本选项提供给用户**。判定版本前先 ffprobe 实测规格。

## 10. 115 目录 cid：用路径查，别用搜索

`fs_search` 是模糊全局搜索，**搜不到目录**。用：

```
c.fs_dir_getid("/<媒体根>/视频/动漫")   → {'id': '<cid>'}
c.fs_mkdir({"cname": "<名>"}, pid=<父cid>)
c.fs_rename((fid, 新名)) ; c.fs_move(fid, pid=目标cid)
```

本环境 `storage.115.offline_cid` **就是 `动漫` 目录**，离线产物落在其下的种子同名子目录里。
写完必须回读：`fs_search` 返回项的 `cid` 是**父目录**、`fid` 是自身、`dp` 是显示路径。

## 11. 🔴 strm 指向的服务可能从来没建成

本环境曾有 1124 个 strm 指向 `http://vod.lzcapp:8099/vod?mikan=…`——
查证后确认**那个解析服务从未实现**（无 HTTP 服务代码、无监听、域名不合规）。
Jellyfin 接受 strm 且 `SupportsDirectPlay=True` **不代表 URL 可达**（播放前不拉 URL）。

定性方法（别只看容器内 curl）：
- `grep -rlnE 'HTTPServer|Flask|FastAPI|uvicorn|http.server'` 找服务端实现
- `ss -ltnp | grep <port>` 看监听
- 懒猫内部域名真实格式是 `<服务>.<包名>.lzcapp`，裸名不合规
- **容器解析不到其它应用内部域名是常态**，不能据此判服务挂了

~~改成本方案的「strm → 网盘真实文件路径」后，死链问题自然消除。~~
🔴 后续实测推翻：strm 拼**文件路径**会被 Jellyfin 忽略（non-remote），
正确修法是拼**Jellyfin 容器路由得到的 HTTP 直链**（✅ AList `/d/`，见 §12.0b；❌ 懒猫 WebDAV 已废弃，见 §12.0）。

## 12. 本轮点播库改造教训（2026-12-15，每条一句话规则 + 为什么）

### 12.0 ❌ 已废弃：懒猫 WebDAV HTTP 直链（曾误记为「已实测可播」）
**原方案**：strm 内容拼 `http://169.254.107.18:8080/dav/1/.remotefs/115-115-cloud-drive/<媒体根>/视频/<路径>.mkv`，路径按段 `quote`（保留 `/`），凭据从环境变量 `DAV_PW` 读、不写死。
**为什么废弃**：见下方更正块——Jellyfin 容器路由不到该 link-local 地址，TCP 层就超时。`vod_strm.py` 的 `dav_url()` 保留但**不要用它生成生产 strm**。

> 🔴🔴 **2026-12-15 晚更正：上面「已实测可播」是假阳性，WebDAV 直链方案实际不可播。**
> 当时的「实测」只看了 `PlaybackInfo` 元数据（正是 §11 警告的陷阱）。看门狗当晚做了真实播放验证：
> ① 所有 strm 条目 `Container=strm`、`MediaStreams=[]`、`RunTimeTicks=None`、DP/DS=False（青之箱与对照组好想告诉你一致）；
> ② 触发真实转码后 ffmpeg 日志：`Connection to tcp://169.254.107.18:8080 failed: Connection timed out`（复现 8 次）——
> **Jellyfin 容器根本路由不到 agent 侧的 link-local WebDAV 地址**（agent 容器自己 curl 是 200/206/207，网络命名空间不同）；
> ③ 在 URL 里嵌 Basic 凭据也无效（TCP 层就超时，与 401 无关）；
> ④ 在 agent 容器（100.64.0.10）起 HTTP 探针做中继测试：Jellyfin 的 ffmpeg 同样 `Connection timed out`，
> 探针服务器没收到任何请求 ⇒ **Jellyfin 也到不了 agent 容器，agent 侧中继方案不可行**。
> ⑤ Jellyfin 有公网出口（弹幕插件能连 B站拿 412）⇒ 可行的 strm 修复方向是**公网可达的 HTTP 文件服务**
> （如用户的 AList `alist.zcc.rs` 签名直链），或按 SKILL.md 主口径**把真实视频库指回网盘 FUSE 目录**
> （注意：换库路径会清空合集引用；且 §12.6 记录过远端目录拖死扫库的问题，需权衡）。
> **教训：判可播必须触发真实转码/拉流并读 FFmpeg.Transcode-*.log，PlaybackInfo 的 DP=True 一律不算数。**

### 12.0b ✅ 已用真实字节验证的 HTTP 文件服务：AList `/d/` 直链

局域网内若有 AList（本例 `http://192.168.3.2:5678`，`version=小雅魔改版`），
它的 **`/d/` 直链可给 Jellyfin 当 strm 目标**，因为 AList 在**服务端**生成上游签名。

| 路径 | 行为 |
|---|---|
| `/d/<路径>` | 302 → 上游真实地址（115 CDN 等），**guest 免认证可取** |
| `/p/<路径>` | 代理，流量过 AList 本机；本例被 nginx 挡 **403** |
| `/api/fs/search` | 本例也被 nginx 挡 **403**，只能逐层 `fs/list` |
| `/dav/` | **401 + `WWW-Authenticate: Basic realm="alist"`** |

**为什么 `/dav` 用不了而 `/d/` 能用**：AList 的 WebDAV 要求**该用户设有密码**；
`guest` 是 `password:""` 的免密游客，Basic 认证过不去（空密码/`Bearer guest`/加 UA 全 401）。
`/webdav/`、`/dav1/` 等返 200 但 `content-type: text/html`，是 SPA 首页兜底，**不是 DAV**。

**实测证据链**（真视频，非 strm）：
```
GET /d/动漫/合集（115）/Q/全职猎人 (2011) {tmdb-46298}/Season 1/…S01E01….mkv
→ HTTP 206 | Content-Range: bytes 0-131071/6110085617
→ 魔数 1a45dfa3（Matroska）| 落地 https://cdnfhnfile.115cdn.net/…
```

🔴 **这解开了「自己取 115 直链全 403 invalid signature」的死结**：签名必须由
持有 cookie 的服务端带正确 UA 生成，agent 自己拼 URL 拿不到有效签名。

🔴 **URL 必须按段编码**：路径含中文/空格/`{}`/全角括号，直接拼进 curl 会
`URL rejected: Malformed input to a URL function`；用 `quote(path, safe="/")`。

⚠️ **挂载归属要看清**：小雅那台的 `🏷️我的115分享`/`🌀我的夸克分享` 是**作者自己的
分享账号**，不是用户网盘；用户的 `<媒体根>` 目录不在其中。要挂用户自己的盘，
需在 AList 后台加存储（115 Cloud 驱动 + cookie，根文件夹 ID 留 0 即挂全盘根）。

### 12.1 季度目录 = 库根目录
**规则**：每个季度目录本身就是一个 Jellyfin 库的根目录（一季度一库），点播所有季度子目录必须都在同一个点播根目录之内（用户硬要求）。
**为什么**：季度即库根才能让每季独立扫库/独立展示，且统一根目录便于整体管理与迁移。

### 12.2 TV 库不解析多层嵌套，一库挂多个 Location
**规则**：剧集库不要把「2019年-夏季番」这类父目录挂成库路径，而是把每个季度子目录分别挂成同一库的多个 Location。
**为什么**：Jellyfin 的 TV 类型库不解析多层嵌套，父目录会被当成一部剧本身；电影库则支持年份子目录（自动跳过中间层），两者行为不同。

### 12.3 改 Locations 后旧条目要 prune，绝不 DELETE /Items
**规则**：改库 Locations 后必须「摘掉全部路径 → 扫库让 Jellyfin prune → 挂回路径 → 再扫」，绝对不要用 `DELETE /Items/{id}` 删残留条目。
**为什么**：旧路径仍存在时残留条目不会自动消失；而 DELETE /Items 会连磁盘文件一起删，违反零删除红线。

### 12.4 中英文同名目录会被合并
**规则**：不要给同一部番同时留中文、英文两份同名目录，发现重复要合并（文件移进中文目录、空壳进回收站）。
**为什么**：Jellyfin 会把两份目录合并成一个条目（显示名用中文、Path 指英文那份），磁盘上中文那份变成重复目录，占空间且误导核对。

### 12.5 建库超时后要补路径
**规则**：`POST /Library/VirtualFolders` 常超时（HTTP 0），建完必须回读，再用 `POST /Library/VirtualFolders/Paths?Name=<库名>&refreshLibrary=false`（body `{"Path":…,"Name":…}`）补路径并定向刷新。
**为什么**：超时时库记录已建成但 Locations 是空的，不补路径就永远物化不出 ItemId。

### 12.6 扫库卡 0% 先查远端路径
**规则**：扫库卡在 0% 时先把库里挂着的网络盘/远端目录撤掉，改成纯本地 strm 目录。
**为什么**：远端目录会拖死 scan；实测撤掉远端库后扫库立刻跑通。

### 12.7 定向 Refresh 对 strm 目录无效，用全局扫库任务
**规则**：strm 目录入库不要指望 `POST /Items/{itemId}/Refresh`，直接跑 ScheduledTasks 里 Name 为「扫描媒体库」的任务（`POST /ScheduledTasks/Running/<Id>`）。
**为什么**：定向 Refresh 常返回 204 但什么都没入库，只有全局扫描任务才真正物化条目。

### 12.8 Bangumi API 必须直连
**规则**：访问 `https://api.bgm.tv` 不走实例代理，直连。
**为什么**：走实例代理会超时，直连约 2 秒返回。

### 12.9 Bangumi 补中文简介要严格校验候选
**规则**：只接受 `cand.name == nfo 原名` 或 `cand.name_cn == nfo 中文名` 的候选，绝不取搜索结果第一条；判断简介是否中文要排除日文假名 `[\u3040-\u309f\u30a0-\u30ff]`（注意间隔号「・」U+30FB 中文也用，标题校验时应排除在外）。
**为什么**：取第一条实测会把《风起洛阳之神机少年》错配到《装鬼兵MDガイスト》；日文简介含汉字，只查汉字会把日文误判成中文。

### 12.10 nsfw 字段交叉核验
**规则**：用 Bangumi 搜索结果里的 `nsfw` 布尔字段交叉核验成人向过滤。
**为什么**：genre/人工名单可能漏标，nsfw 是站点侧的独立信号，可兜底。
