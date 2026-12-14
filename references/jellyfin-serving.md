# 把网盘媒体库外包给 Jellyfin，向 SenPlayer/Infuse 提供服务

目标：**各端不再自己扫目录**。网盘里整理好的目录交给一个自建媒体服务器统一刮削，
播放器（SenPlayer / Infuse / 官方客户端）只连服务器。这样多版本切换、收藏、
中文搜索、弹幕都由服务器统一提供，换播放器不用重新整理。

## 选型结论
| 需求 | Jellyfin | Emby |
|---|---|---|
| 免费 | Server 完全免费 | Server 免费，但硬件转码/部分功能要 Premiere |
| **弹幕** | ✅ `cxfksword/jellyfin-plugin-danmu`（兼容弹弹play，README 直接推荐 SenPlayer） | `fengymi/danmu` 已弃更 |
| 拼音搜索 | ❌ 无插件 | ✅ ViewMate / 神医助手 |
| 多版本切换 | ✅ 原生 MediaSources | ✅ 原生 |
| 季度合集 / 收藏 / 中文搜索 | ✅ 原生 Boxset / Favorites / 中文标题搜索 | ✅ |

**弹幕优先 ⇒ 选 Jellyfin**；拼音搜索可由播放器侧模糊匹配兜底。
不要用破解镜像（`amilys/embyserver`、`iceyheart/embycrk` 之类）。

## 通道与鉴权（最容易踩的三件事）
1. **优先用内部域名直连**，不要走带 SSO 的外网入口：
   `http://<app>.<package>.lzcapp:8096`。外网域名经反代会被 SSO 拦，API 返回 401。
2. **API key 没有用户上下文** ⇒ `/Items` 不带 `userId` 只会返回 Playlists（看起来"库是空的"）。
   必须先 `GET /Users` 取一个用户 id，之后所有查询都带 `userId=`。
3. 密钥经网盘临时文件投递 → 脚本读取 → 写进 `config.yaml`（**chmod 600** + gitignore）→ 删临时文件。
   不在聊天里收密码/密钥，日志只打印长度与 HTTP 码。

## 路径必须以服务器视角实测
助手侧挂载路径 ≠ 容器内路径。**不要假设**：
```
GET /Environment/Drives            → 列出容器能看到的根
GET /Environment/DirectoryContents?path=<根>   → 逐层确认
```
返回是**裸列表**（不是 dict），别按 dict 取键。
典型差异：助手侧 `/lzcapp/document/.remotefs/<网盘>/…`，容器内 `/lzcapp/media/RemoteFS/<user>/<网盘>/…`。

## 建库与硬化
`POST /Library/VirtualFolders?name=X&collectionType=movies|tvshows&refreshLibrary=false`
+ body `{"LibraryOptions":{"PathInfos":[{"Path":"<容器内绝对路径>"}], …}}`

必设四项：
- **关掉"保存元数据到媒体目录"**（否则会往用户网盘写 NFO/图片，污染整理结果）
- **关掉实时监控**（FUSE 没有可靠 inotify，开着只会空转）⇒ 改用 API 主动刷新
- **优先本地 NFO**（我们已经写好 tmdb id，别让刮削器再猜）
- **优先直连、关转码**（网盘顺序读实测 ~19 MB/s，够直连播放）

⚠️ `GET /Library/VirtualFolders` 只返回 3 个字段，**读不到 LibraryOptions**；
要回读设置得取 CollectionFolder 的 item（`/Items?userId=…&includeItemTypes=CollectionFolder`）。

外网访问用平台自带域名证书 —— **SenPlayer 拒绝自签证书**。

## 多版本合并（同一片子多个字幕组/画质）
服务器侧 `MediaSources` 就是播放器里的"版本切换"，**对所有客户端生效**，不是某个播放器的私有功能。

三个必要条件（缺一不合并，实测逐条验证过）：
1. **电影目录名不能带 `{tmdb-ID}`**。带后缀会被识别成两个独立条目。
   TMDB ID 写进 `movie.nfo` 一样能正确刮削。
   **剧集目录可以保留 `{tmdb-ID}`** —— 多版本发生在 `Season NN` 那一层，那层没有后缀。
2. 目录要**干净**：只放视频 + 元数据。遗留子目录（即便放了 `.ignore`）也会妨碍合并，要移走。
3. 命名 `名 (年份) - 版本名.ext`，例如 `- 4K优化版` / `- 1080P版` / `- DBD` / `- 豌豆`。

**旧条目粘滞**：改完目录后首次扫描常常仍不合并 —— 旧条目还在库里。
解法（非破坏性）：把目录移出媒体库 → 扫描（确认条目归零）→ 移回 → 再扫描。
FUSE 目录缓存会让"移回后的第一次扫描"认不出新路径，**必要时扫第二次**。

验证要看 `MediaSources`：
```
GET /Items?userId=<uid>&searchTerm=<片名>&includeItemTypes=Movie&fields=MediaSources,Path
```
不带 `fields=MediaSources` 会读到空列表，别据此判定"没合并"。

## 屏蔽非媒体目录
往目录里写一个 1 字节的 `.ignore`（内容 `\n`）即可让 Emby/Jellyfin/Kodi 整目录跳过。
典型对象：`Fonts/`、`旧版MP4(待清理)/`、`Extras/`。
网盘 FUSE **小文件可写**（`.ignore`、`.xml`、`.nfo` 都能直写并回读校验）；
**大文件移动/改名不行**：`mv` 会把文件误判成目录，`os.rename` 报 `Errno 22` ⇒ 走网盘 CLI 的 move。

## 弹幕（两条通道并存）
插件既**读本地同名 XML**，也能**联网抓 B站**。本地 XML 更可控，优先自己抓。

### 插件安装
- 仓库配置 `POST /Repositories` 的 body **必须是数组**（单对象返回 400）。先 GET 现有结构再提交。
- **容器常常抓不到 GitHub** ⇒ 用镜像前缀 `https://ghfast.top/https://github.com/...`。
- 选版本要看 `targetAbi`：服务器 10.10.x 用 danmu **2.2.0.0**（abi 10.9）。
- 装完状态是 `Restart` ⇒ 调重启 API 并轮询回线，才变 `Active`。
  重启安全的前提：媒体在网盘、配置在持久化 bind。

### 2.2.0.0 的真实接口（别猜）
- **只有读取端点** `GET /api/danmu/{itemId}`（还有 `/raw`）。
- **没有** `refresh` / `search` 端点（全 404）；README 描述的是更新版。
- Swagger 也没开（`/api-docs/swagger/v1/swagger.json`、`/swagger/v1/swagger.json` 都 404）
  ⇒ 路由只能从插件 README/源码取。
- 抓取由**计划任务**驱动：`GET /ScheduledTasks?isHidden=false` 找 `Key=DanmuScanLibrary`
  （"扫描媒体库匹配弹幕"），`POST /ScheduledTasks/Running/{Id}` 触发。
  **插件若装在库扫描之后，必须显式跑一次这个任务**，否则已有条目永远不处理。

### 关键配置：EnableEpisodeCountSame
默认 `true` = **本地集数必须与源站完全相同**才下载弹幕。
多季合并在一部剧下（或含特典）时集数对不上 ⇒ 全部静默跳过，表现为"只有个别片有弹幕"。
改成 `false`（POST 插件配置返回 204）并**回读确认**。

### 自己抓 B站弹幕（推荐，可控）
```
scripts/danmaku_plan.py   # 生成 plan.json：B站条目 ↔ 本地视频
scripts/danmaku_apply.py  # 抓 XML → 多段按偏移合并 → 写同名 .xml → 回读校验
```
用法：
```
python danmaku_plan.py --series-dir "<挂载绝对路径/剧名 (年份) {tmdb-ID}>" \
    --season 1:22088 --season 0:22088 --out plan.json
python danmaku_apply.py plan.json
```
`--season 本地季号:B站season_id[+集号偏移]`，季号 0 = Specials。

**匹配规则（踩过的坑）**
- B站 `title` 形如 `001`/`1`/`12` → 按集号匹配 `SxxExx`。
- B站把某集拆成 `1上`/`1下` 而我们的片源是完整集 ⇒ **两段都要抓**，
  "下"的弹幕时间轴加上"上"的时长（`duration` 字段，毫秒）再合并。
- **Specials（季号0）绝不能按数字集号匹配**！`S00E02` 的编号与 B站 `002` 无关，
  那样会把正片第2集的弹幕错配给"中章"。特典**只能按名字**匹配（中章/终章 上/特别篇）。
- 后半季的 B站编号可能**已经是全局连号**（如 14–25），这时**不要再加偏移**，否则双重偏移。

**B站 season_id 查法**（搜索接口 `search/type` 需 wbi 签名，常被反爬；搜索页 HTML 是 JS 渲染，都没用）：
```
GET https://api.bilibili.com/pgc/season/index/result?season_type=1&type=1&pagesize=50&page=N&area=-1&order=3&st=1
```
带 cookies 即可，返回 `data.list[]`（title / season_id / media_id）。
`season_type`：1=番剧 2=剧场版 3=纪录片 4=国创 5=电视剧 7=综艺。
**`area` 一定要用 -1**，否则漏项（国创不在番剧类里，曾据此误判"B站没有此番"）。
已知任一季后，`GET pgc/view/web/season?season_id=X` 的 `seasons[]` 会列出**全系列所有季**，一次拿全。

**B站确实没有源的**（别硬凑，弹幕错位比没有更糟）：
- 无职转生 —— 2021 年已从 B站下架，全类型索引查不到。
- 冰之城墙 —— Netflix 独占。
- Re:Zero 第一季 —— B站只有**新编集版 13 话**（2话合1，且有重剪），与原版 25 话不对应；
  但**第二季前半 13 + 后半 12 = 25 话能 1:1 对上本地第2季**。
- 尚未在 B站上线的剧场版（`episodes` 返回空数组）。

## 季度新番合集 / 收藏 / 搜索
- 季度合集＝原生 **Boxset**：`POST /Collections?name=<名>&ids=<seriesId>&userId=<uid>`。
  按 `PremiereDate` 归季度：1–3月=1月番 / 4–6=4月番 / 7–9=7月番 / 10–12=10月番。
- **回读合集内容要用 `recursive=false`**，否则会把季和单集都算进来（看着像"合集里有64个东西"）。
- 收藏＝原生 Favorites；中文搜索＝原生按中文标题搜。都不需要额外插件。

## 新视频如何触发刷新（关键自动化）
网盘是 FUSE，**没有可靠 inotify** ⇒ 不主动刷新，播放器永远看不到新片。
```
POST /Items/{id}/Refresh?metadataRefreshMode=Default&imageRefreshMode=Default&replaceAllMetadata=false
POST /Library/Refresh          # 兜底全库
```
一站式钩子：`scripts/jellyfin_sync.py`
```
python jellyfin_sync.py --name "<剧名>"      # 单部优先
python jellyfin_sync.py --all --quiet        # 全库，无变化静默（cron 用）
python jellyfin_sync.py --collections-only   # 只重建季度合集
```
它做四件事：刷新 → 等扫描结束 → 触发 `DanmuScanLibrary` → 重建季度合集。
接法：① 上传看门狗 cron 末尾调 `--name`；② 另挂每日 `--all --quiet` 兜底。
**目录级移动/改名后要再跑一次**（FUSE 缓存）。

## 验证清单（每条都要真回读）
- 条目数 / 单集数 / TMDB id 对不对
- 多版本：`fields=MediaSources` 看版本数与各版本 size
- 弹幕：`GET /api/danmu/{id}/raw` 数 `<d p=` 条数
- 合集：`recursive=false` 看成员
- 设置：取 CollectionFolder item 回读 LibraryOptions
- **统计覆盖率要按 `IndexNumber` 取正片首集**，不能用"首集" ——
  特典（炎柱杏寿郎/中章/番外篇）天然匹配不到弹幕，会把成功率算低。
