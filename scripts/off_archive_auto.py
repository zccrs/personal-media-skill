"""115 离线产物通用归位器（vod_follow 缺的后处理）。
读 vod_downloads.json + vod_follow.json → 查离线任务完成 → 在网盘里定位产物
→ 建「剧名 (年份) {tmdb-ID}/Season NN」→ move + 改名 → fs_search 精确回读。
默认 dry-run，--apply 才动。已归位的记 archived 标记，不重复处理。
"""
import sys, os, json, re, time

sys.path.insert(0, os.environ.get("SKILL_115_SCRIPTS",
                                 os.path.expanduser("~/.hermes/skills/115-netdisk/scripts")))
# 代理凭据只从环境变量读，绝不写死在代码里
from lib import get_client

APPLY = "--apply" in sys.argv
DL = "~/.hermes/state/vod_downloads.json"
FO = "~/.hermes/state/vod_follow.json"
LOG = "~/.hermes/cache/scratch/off_archive_auto.log"
# Jellyfin 115 各库的真实网盘路径（不是根目录同名目录！）
LIB = {"anime": "/<USER_DIR>/视频/动漫", "tv": "/<USER_DIR>/视频/电视剧",
       "movie": "/<USER_DIR>/视频/电影"}
RECY = 3583216691355584212   # 115 回收站，搜索命中要排除
MOUNT = "<M115_MOUNT>"  # agent 侧挂载根


def log(m):
    line = f"{time.strftime('%H:%M:%S')} {m}"
    print(line)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


cl = get_client()
dls = json.load(open(DL))
fos = json.load(open(FO))
tasks = {}
for pg in (1, 2):
    r = cl.clouddownload_task_list({"page": pg, "page_size": 100})
    for t in (r.get("tasks") or []):
        tasks[str(t.get("info_hash") or "").lower()] = t
log(f"离线任务 {len(tasks)} 条；下载记录 {len(dls)} 条")

todo = []
for key, d in dls.items():
    if d.get("channel") != "offline115" or d.get("archived"):
        continue
    t = tasks.get(str(d.get("hash") or "").lower())
    if not t:
        log(f"  {key}: 离线任务已不在列表，跳过")
        continue
    # 🔴 完成判据只认 status==2（下载成功）+ pick_code 非空。
    # percentDone 不可靠：实测秒传/收尾的任务 status_text=下载成功、pick_code 已有，
    # 但 percentDone 仍是 99 甚至 0，用它当门槛会把已下完的任务永远挂起。
    if int(t.get("status") or 0) != 2 or not t.get("pick_code"):
        log(f"  {key}: 未完成 status={t.get('status')} "
            f"{t.get('status_text')} {t.get('percentDone')}%，等待")
        continue
    todo.append((key, d, t))
log(f"待归位 {len(todo)} 条")


def find_file(t):
    """按任务名找网盘里的产物，用字节数校验。"""
    nm = str(t.get("name") or "")
    # 取标题里最有辨识度的一段（去掉压制组前缀后的主名+集号）
    toks = re.findall(r"[A-Za-z][A-Za-z .'_-]{3,30}-\s*\d{1,3}", nm)
    cands = []
    for kw in ([toks[0].strip()] if toks else []) + [nm[:40]]:
        try:
            s = cl.fs_search({"search_value": kw, "limit": 40})
        except Exception:
            continue
        for f in (s.get("data") or []):
            if f.get("fid") and str(f.get("n") or "").startswith(nm[:28]):
                cands.append(f)
        if cands:
            break
    if not cands:
        return None
    ts = int(t.get("size") or 0)
    cands.sort(key=lambda f: abs(int(f.get("s") or 0) - ts))
    return cands[0]


def cid_of(path):
    r = cl.fs_dir_getid(path)
    return int(r.get("id") or r.get("cid") or 0) if isinstance(r, dict) else int(r)


def ensure_dir(name, pid):
    s = cl.fs_search({"search_value": name, "limit": 60})
    for f in (s.get("data") or []):
        if f.get("n") == name and not f.get("fid") and int(f.get("pid") or f.get("cid") or 0) == pid:
            return int(f["cid"])
    if not APPLY:
        return 0
    r = cl.fs_mkdir({"cname": name}, pid=pid)
    return int(r.get("cid") or r.get("file_id") or 0)


def find_show_by_tmdb(tmdb, base):
    """🔴 先按 {tmdb-ID} 找已存在的剧目录并复用，避免同一部建出
    英文名/中文名两个目录。
    ⚠️ fs_search 对**目录**返回的 cid 是它自己的 id（文件才是父目录），
    所以不能拿 cid 跟 base 比来判归属，否则会把所有剧目录都误排除。
    多个命中时优先中文名，并跳过已进回收站的。"""
    if not tmdb:
        return None, None
    s = cl.fs_search({"search_value": f"tmdb-{tmdb}", "limit": 60})
    cands = []
    for f in (s.get("data") or []):
        n = str(f.get("n") or "")
        if f.get("fid") or f"{{tmdb-{tmdb}}}" not in n:
            continue
        dp = str(f.get("dp") or "")
        if str(RECY) in dp:
            continue
        cands.append((int(f["cid"]), n))
    if not cands:
        return None, None
    cjk = [c for c in cands if re.search(r"[\u4e00-\u9fff]", c[1])]
    return (cjk or cands)[0]


def cn_name(reg, d, folder_name):
    """中文剧名优先级：已有目录名 > Bangumi缓存 name_cn > follow的name_cn > 原名。"""
    if folder_name:
        return re.sub(r"\s*\(\d{4}\)\s*\{tmdb-\d+\}\s*$", "", folder_name).strip()
    nm = str(d.get("show") or "")
    hit = BGM.get(nm) or BGM.get(reg.get("name") or "") or {}
    return hit.get("name_cn") or reg.get("name_cn") or reg.get("name") or nm


base = cid_of(LIB["anime"])
BGM = {}
try:
    BGM = json.load(open("~/.hermes/cache/scratch/bgm_ratings.json"))
except Exception:
    pass

plan = []
for key, d, t in todo:
    reg = fos.get(d.get("reg_key") or d.get("show") or "", {})
    year = reg.get("year") or ""
    tmdb = reg.get("tmdb_id") or ""
    season = int(d.get("season") or 1)
    ep = int(d.get("ep") or 0)
    f = find_file(t)
    if not f:
        log(f"  ✗ {key}: 网盘里找不到产物（任务名 {str(t.get('name'))[:40]}）")
        continue
    # 🔴 先复用已存在的同 tmdb 目录，保证同一部只有一个文件夹、且沿用中文名
    exist_cid, exist_name = find_show_by_tmdb(tmdb, base)
    cn = cn_name(reg, d, exist_name)
    folder = exist_name or (f"{cn} ({year})" + (f" {{tmdb-{tmdb}}}" if tmdb else ""))
    tag = "LoliHouse] 1080p HEVC-10bit" if "LoliHouse" in str(f.get("n")) else "1080p]"
    # 🔴 扩展名必须跟随源文件：115 rename 会保留原扩展名，写死 .mkv 会把 MP4
    # 命成 .mkv 且回读不符（2026-12-16 E11 实测踩到）。
    ext = os.path.splitext(str(f.get("n")))[1].lower() or ".mkv"
    new = f"{cn} - S{season:02d}E{ep:02d} - [{tag}{ext}"
    log(f"  {key}: {str(f.get('n'))[:40]} → {folder}/Season {season:02d}/{new}")
    plan.append({"key": key, "fid": int(f["fid"]), "size": int(f.get("s") or 0),
                 "folder": folder, "show_cid": exist_cid, "season": season,
                 "ep": ep, "cn": cn, "new": new})

json.dump(plan, open("~/.hermes/cache/scratch/off_archive_plan.json", "w"),
          ensure_ascii=False, indent=1)
if not APPLY:
    log(f"DRY-RUN 结束，计划 {len(plan)} 条（加 --apply 执行）")
    sys.exit()

ok = 0
for p in plan:
    show_cid = p.get("show_cid") or ensure_dir(p["folder"], base)
    if not show_cid:
        log(f"  ✗ {p['key']}: 剧目录建失败"); continue
    sea_cid = ensure_dir(f"Season {p['season']:02d}", show_cid)
    if not sea_cid:
        log(f"  ✗ {p['key']}: Season 目录建失败"); continue
    r1 = cl.fs_move(p["fid"], pid=sea_cid)
    r2 = cl.fs_rename((p["fid"], p["new"]))
    if not (r1.get("state") and r2.get("state")):
        log(f"  ✗ {p['key']}: move={r1} rename={r2}"); continue
    # 🔴 回读：fs_search 对刚改名的文件有索引延迟（实测新名搜不到但文件已在），
    # 所以先重试搜索，仍缺则用挂载路径做权威核对（即时、字节精确）。
    kw = f"{p['cn']} - S{p['season']:02d}E{p['ep']:02d}"
    hit = []
    for attempt in range(3):
        time.sleep(1.0 + attempt)
        s = cl.fs_search({"search_value": kw, "limit": 60})
        hit = [x for x in (s.get("data") or [])
               if x.get("fid") and int(x["fid"]) == p["fid"]]
        if hit:
            break
    good = bool(hit) and hit[0].get("n") == p["new"] and \
        int(hit[0].get("s") or 0) == p["size"] and int(hit[0].get("cid") or 0) == sea_cid
    via = "fs_search"
    if not good:
        mp = os.path.join(MOUNT + LIB["anime"], p["folder"],
                          f"Season {p['season']:02d}", p["new"])
        if os.path.isfile(mp) and os.path.getsize(mp) == p["size"]:
            good, via = True, "mount"
    if good:
        dls[p["key"]]["archived"] = time.strftime("%Y-%m-%d %H:%M:%S")
        dls[p["key"]]["archive_fid"] = p["fid"]
        # 归位成功即记入追番 downloaded，避免下一轮重复提交离线
        rk = d.get("reg_key")
        if rk and rk in fos:
            ds = set(fos[rk].get("downloaded") or [])
            ds.add(p["ep"])
            fos[rk]["downloaded"] = sorted(ds)
        ok += 1
        log(f"  ✅ {p['key']} 归位并回读通过（{via}）")
    else:
        log(f"  ⚠️ {p['key']} 已 move/rename 但回读不符 kw={kw}: {str(hit)[:100]}")
json.dump(dls, open(DL, "w"), ensure_ascii=False, indent=1)
json.dump(fos, open(FO, "w"), ensure_ascii=False, indent=1)
log(f"完成 {ok}/{len(plan)}")