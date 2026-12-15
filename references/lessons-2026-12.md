# 实战教训（2026-12 整理会话沉淀）

## 资源检索
- **nyaa 必查镜像域 + 多题名**：主站 RSS 单英文题名会漏字幕组发布（实测主站 75 条 0 中字，镜像 `nyaa.iss.ink` 命中喵萌奶茶屋&LoliHouse 简繁版）。检索要覆盖中/日/英题名 + 字幕组名（Nekomoe kissaten / LoliHouse / 喵萌奶茶屋）。
- **.torrent 直取**：`curl https://nyaa.si/download/<id>.torrent`（镜像备选），python bencode 解析 + hashlib 算 info hash + 列文件清单。web_extract 拿不到磁链时走这条。
- **0-seeders 重罚**：种子做种数 0 = 拿不到，择优时直接降权。
- **subhd 离线死路**：`/api/sub/prepare-download` 返回 success:true，但 `/down/<id>` 是微信扫码门（verified:false），离线不可下载。字幕站 JS 渲染/挑战页用 web_extract。
- **OpenSubtitles REST 需 key**（无 key 404）；搜索页 403。

## 元数据
- **TMDB API 401 / curl 网页 404** 时：`web_extract https://www.themoviedb.org/tv/<id>-<slug>?language=zh-CN`（实测 16547 chars 可用）。海报/背景经实例代理 .18 取 `https://image.tmdb.org/t/p/original/<path>`。NFO 手写。
- 年份/ID 优先级：web_extract TMDB 页 → web_search → AniList GraphQL(curl) → 文件名年份；TMDB API 末位。

## 115 通道
- **写 = webapi.115.com 稳定**；`upload_file` 必须全关键字（第 3 位置参数是 share_id）。
- **读浏览 proapi fs_files 持续 405 + 超时 = 死路**，改用 `fs_search` 精确唯一串（全局模糊 + 条数上限 + 文件行 pid=None + 索引滞后）。
- **挂载 ls / 挂载树缓存会假失败 + 假阳性**（陈旧快照显示改名前旧名）⇒ 回读与全库扫描必须走 API，禁用 mount_tree 快照判定。
- mkdir 用 API 返回的 cid（搜索取 cid 会误判"未建"）。
- 集号校验 `1<=ep<=总集数`，禁 `E-23`；改名后立即 API 回读文件名。

## 夸克通道
- **create-folder 撞名返回已有目录 fid** ⇒ 上传变成 (1) 重复！建目录前先 browse 确认是否已存在同名作品。
- **无 delete/trash/recycle 命令**；重复/旧版文件用 `move <fids> --target-fid <备份目录>` 移走（不删数据）。
- **rename 需 schema_version 包装**（plain array 报 UNSUPPORTED_SCHEMA）；可靠替代：旧文件 move 走后重传 canonical 名 + 把 (1) 版 move 到备份。
- create-folder 必须 `--parent-fid <fid> --dir-path "<单层名>"`（绝对路径会建到平行树）。
- browse 真实数据落 `browse/*.jsonl`（stdout 仅预览）；fid 每次重新加密。
- 所有子命令带 `--session-input/--session-id` 且 pty=true；输出加 `grep -v lzc-sitecustomize`。

## 干净度 / 择优
- **干净度否决权高于分辨率**：B站 4K 修复常有 UP主水印/IP属地/混剪/无关内容拼接（实测八音盒 4K 片头水印、山田丸子小颖 P1@25分=败犬女主 OST 静态图）。
- **多点抽帧覆盖全时段**（OP/中段对白/片尾），单点会漏灌水。
- **分P数 ≠ 集数**；时长偏离理论时长 = 身份/结构红旗（山田正常 23.7分，灌水版 40-43分）。
- 择优顺序：干净 4K修复/重制 > 动漫 10bit > 中字 > 可信组 > 分辨率 > 码率。
- 验证下载用低码率 `-f "worstvideo[height>=360]+worstaudio/worst"` 省流量。

## 字幕 / 弹幕 / 附属
- 字幕后缀按原始组标记判定：Nekomoe&VCB `.JPSC/.JPTC`、Koeisub `.sc/.tc`、喵萌 `_sc/_tc` ⇒ 统一 `.sc.ass/.tc.ass`。
- 7z 字幕包提取简繁 ASS；Fonts.7z 随作品交付（外挂 ASS 渲染需字体）；MKV 内封字体附件可直接渲染内封字幕。
- **弹幕链路**：B站 view API（`x/web-interface/view?aid=`）取 `data.pages[].cid` → `comment.bilibili.com/<cid>.xml`（raw deflate，`zlib.decompress(raw,-15)`）→ 存 `<视频基名>.xml` 同目录同名。番剧走 `pgc/view/web/season?ep_id=`。
- 特典（CD/SP/Scans/Menus/ISO）进 Extras + 放空 `.ignore`（1 字节 b'\n'，0 字节被拒 402）让刮削器整目录跳过；不编集号。

## Shell / 进程
- 含 `[` `]` `&` 的目录名必须用 shell 变量赋值 + 双引号包裹（裸 glob 会 exit 2）。
- BT 真实进度看 `du -sh`；`.aria2` 存在 = 未下完；aria2 乱序 ⇒ 单集未下完不可 ffprobe；`--select-file` 可只取字幕/字体；补 tracker 提速。
- 后台输出取 `cat ~/.hermes/logs/process-results/proc_<id>.json`；terminal 单次硬上限 ~420s；长任务 background=true + 短轮询；notify 省略。
- 禁后台进程与改名脚本并发写同一 json。

## 🔴 删除/移动作品目录的安全铁律（2026-12-14 误移事故）
- **绝不拿 fs_search 模糊返回的第一个含 `{tmdb` 目录就 move**。fs_search 是模糊全局搜索，搜「人民的名义」会返回幼女战记/放学后失眠的你等无关作品。曾因此误把幼女战记+放学后失眠的你移进回收站（已立即还原回原动漫库目录）。
- **move 前必须严格校验目录名包含目标作品关键词或精确 tmdb-ID**（人民的名义=tmdb-71100，药屋=tmdb-220542），双重判据命中才认；单集文件(含S0XE)与回收站内目录排除。
- 115 `fs_move` 是**异步**的：连续 move 多个目录会报「移动[X]操作尚未执行完成，请稍后再试」，每次 move 间隔 ≥8s 并对失败重试。
- 115 列目录 `fs_files` 与 webapi `/files` 均被阿里云 WAF 拦 **405**（死路）；`fs_search` 索引会**间歇抽风**（返回空/不全），取不到 cid 时挂自动重试 cron（scripts/delete_retry.py + wrapper，严格匹配版），索引恢复即完成，**只进回收站绝不永久删**。
- 误移还原：`org115.move(cid, 原父目录cid)`，回读 `search` 确认 pid 回到原位才算成功。

## 大批量补全（2026-12-14）
- DBD-Raws 有 Re:Zero/鬼灭 全季+剧场版 **简繁外挂 HEVC-10bit BDRip 合集**（nyaa.si RSS 可查，id 在 `<guid>`/download 链接而非 view link）。鬼灭游郭篇无 DBD 中文合集 ⇒ 用 Erai-raws 多语字幕版。
- ~186GiB 用 sequential aria2 队列（download_queue.sh，.done_<id> 标记）+ LLM 看门狗 cron 整理上传夸克（mapping.json 种子→作品）。aria2 falloc 预分配让 du 偏大，真实进度看日志百分比。

## 2026-12-15 青之箱 S1 归档：扫库等待与部分 listing
- 🔴 本服务器扫库任务 Key 是 **`RefreshLibrary`**（不是 RefreshMediaLibrary）。
  `wait_scan` 旧默认 key 找不到任务会**立即返回 True**（假完工）。已修为两个 key 都匹配。
- 全库扫描会陷进「新番点播」几千个 strm 的探测泥潭（每个 strm 一条 WRN + TheIntroDB 联网调用），
  48% 卡几十分钟。单部归档后用**定向 item refresh**（POST /Items/{seriesId}/Refresh）才是快路径；
  全库交给每日 04:30 兜底 cron。停掉跑飞的全库扫描：DELETE /ScheduledTasks/Running/{taskId}。
- 🔴 FUSE 挂载在负载下会返回**部分目录 listing** ⇒ 一次定向 refresh 只入库一部分新集
  （实测 5→8→11→14→17→21→25）。**循环 refresh 直到集数达标**，每轮等 RefreshLibrary Idle。
- `/Environment/DirectoryContents` 必须带 **IncludeFiles=true&IncludeDirectories=true**，
  否则对任何路径（连 / ）都返回 []，极易误判成「挂载掉了」。
- 日志端点有时忽略 Range 头返回整个文件（urllib IncompleteRead）⇒ 用 curl 下载再 grep。
- 弹幕不必等 DanmuScanLibrary 全库跑完：同名 XML 上传后 `/api/danmu/{eid}/raw` 即时可取
  （实测 20 集 2414~3600 条全通）。

## 2026-12-15 cron 凭据断供事故（看门狗修复）
- 11:05 的脚本重构把 `LZC_PROXY_BEARER` 改成硬依赖（`${VAR:?}`），但 cron 环境与网关 environ 都不带该变量 ⇒ 新番点播触发器（每分钟）、收藏即追番（每30分钟）、商店审核监控全部连续失败；代理无 Bearer 实测 401，有 Bearer 200。
- 修法（ additive，不碰硬校验语义）：新建 `~/.hermes/state/lzc_proxy.env`（0600，仅含 LZC_PROXY_BEARER），在 vod_watch.sh / vod_follow_tick.sh 的 export 行前加「env 为空则 source 该文件」兜底。env 优先，将来 cron 配置供 env 时自动让位。
- 验证：12:04 点播触发器 cron 实跑恢复 silent；vod_follow_tick.sh 以 `env -u LZC_PROXY_BEARER` 手动跑 exit 0。
- ⚠️ store_review_watch.py / anirss_store_check.py 同根因仍坏（Python 直读 os.environ，无兜底），属商店域，留给对应会话用同一 env 文件修。
- 教训：把凭据从代码挪到 env 时，必须同时确认 cron 执行环境真的供应该 env，否则等于全线停摆；改完要等一次真实 cron 触发验证，不能只 bash -n。
