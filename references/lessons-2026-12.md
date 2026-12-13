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