"""自动开新季度：抓 AniList 新番 → 过滤 → 建季度目录 → 建 Jellyfin 季度库 → 更新排序 → 扫库。

为什么需要它：fetch_season_anime.py 只抓元数据，季度目录和季度库原先是手工建的，
所以 2027 年 1 月新番不会自动出现。本脚本把这一环补上，挂 cron 每周跑即可。

季度划分（AniList）：WINTER 1-3 月 / SPRING 4-6 / SUMMER 7-9 / FALL 10-12
目录与库名统一 `YYYY年-X季番`（冬/春/夏/秋）。

用法：
    python vod_new_quarter.py                 # dry-run，看会做什么
    python vod_new_quarter.py --apply         # 真的建
    python vod_new_quarter.py --apply --quarter 2027 WINTER   # 指定季度
提前量：默认处理「当前季度 + 下一季度」，下一季度提前 45 天开始建（新番开播前就有位置）。
"""
import sys, os, re, json, datetime, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jellyfin_client as J
from content_filter import ContentFilter

APPLY = "--apply" in sys.argv
VOD_AGENT = "/lzcapp/document/<共享目录>/媒体库/新番点播"
VOD_JF = "/lzcapp/document/<user>/<共享目录>/媒体库/新番点播"
SCRATCH = os.path.expanduser("~/.hermes/cache/scratch")
PY = os.path.expanduser("~/.local/share/hermes-agent/venv/bin/python")
SEASONS = [("WINTER", "冬", 1), ("SPRING", "春", 4), ("SUMMER", "夏", 7), ("FALL", "秋", 10)]


def quarter_of(d):
    for i, (en, cn, m) in enumerate(SEASONS):
        nxt = SEASONS[(i + 1) % 4][2]
        if m <= d.month < (nxt if nxt > m else 13):
            return d.year, en, cn
    return d.year, "WINTER", "冬"


def next_quarter(y, en):
    i = [s[0] for s in SEASONS].index(en)
    j = (i + 1) % 4
    return (y + 1 if j == 0 else y), SEASONS[j][0], SEASONS[j][1]


def targets(today):
    y, en, cn = quarter_of(today)
    out = [(y, en, cn)]
    ny, nen, ncn = next_quarter(y, en)
    # 下一季度起始月
    nm = dict((s[0], s[2]) for s in SEASONS)[nen]
    start = datetime.date(ny, nm, 1)
    if (start - today).days <= 45:
        out.append((ny, nen, ncn))
    return out


def fetch(y, en, use_cache=False):
    """抓一季。⚠️ 本环境到 AniList/Bangumi 的连接是间歇性的（同样 URL 有时 000/502，
    重试就好），所以必须重试；已有缓存时优先用缓存，避免网络抖动导致季度建不出来。"""
    out = os.path.join(SCRATCH, f"season_{y}_{en.lower()}.json")
    if use_cache and os.path.exists(out):
        rows = json.load(open(out, encoding="utf-8"))
        rows = rows.get("rows") or [] if isinstance(rows, dict) else rows
        if rows:
            print(f"  用缓存 {len(rows)} 部")
            return rows
    for attempt in range(4):
        r = subprocess.run([PY, os.path.join(HERE, "fetch_season_anime.py"), en, str(y), "--out", out],
                           capture_output=True, text=True, timeout=600)
        if os.path.exists(out):
            rows = json.load(open(out, encoding="utf-8"))
            rows = rows.get("rows") or [] if isinstance(rows, dict) else rows
            if rows:
                return rows
        print(f"  抓取第 {attempt + 1} 次为空，重试…")
    print("  ✗ 抓取 4 次均失败:", (r.stdout or r.stderr)[-160:])
    return []


def ensure_library(j, name, path_jf):
    c, folders = j._req("GET", "/Library/VirtualFolders")
    if any(f["Name"] == name for f in folders):
        return None, "已存在"
    from urllib.parse import urlencode
    c, _ = j._req("POST", "/Library/VirtualFolders?" + urlencode(
        {"name": name, "collectionType": "tvshows", "refreshLibrary": "false"}),
        {"LibraryOptions": {"PathInfos": [{"Path": path_jf}]}})
    c, folders = j._req("GET", "/Library/VirtualFolders")
    f = next((x for x in folders if x["Name"] == name), None)
    if f and not (f.get("Locations") or []):
        j._req("POST", "/Library/VirtualFolders/Paths?" + urlencode({"Name": name, "refreshLibrary": "false"}),
               {"Name": name, "Path": path_jf})
    return (f or {}).get("ItemId"), f"建库 HTTP {c}"


def reorder(j):
    """动漫 电影 电视剧 → 季度（新→旧）→ 其它。"""
    uid = j.user_id()
    c, folders = j._req("GET", "/Library/VirtualFolders")
    c, user = j._req("GET", f"/Users/{uid}")
    cfg = (user or {}).get("Configuration") or {}
    M = {"冬": 1, "春": 4, "夏": 7, "秋": 10}
    head, q, tail = [], [], []
    for f in folders:
        n = f["Name"]
        if n in ("动漫", "电影", "电视剧"):
            head.append((n, f["ItemId"]))
        elif re.fullmatch(r"\d{4}年-[春夏秋冬]季番", n):
            q.append((int(n[:4]) * 100 + M[n[6]], f["ItemId"]))
        else:
            tail.append((n, f["ItemId"]))
    head.sort(key=lambda x: ["动漫", "电影", "电视剧"].index(x[0]))
    q.sort(key=lambda x: -x[0])
    cfg["OrderedViews"] = [i for _, i in head] + [i for _, i in q] + [i for _, i in tail]
    c, _ = j._req("POST", f"/Users/{uid}/Configuration", cfg)
    return c


def main():
    today = datetime.date.today()
    cf = ContentFilter()
    j = J.Jellyfin(); j.login()
    import vod_placeholder as VP
    todo = targets(today)
    if "--quarter" in sys.argv:
        i = sys.argv.index("--quarter")
        qy, qen = int(sys.argv[i + 1]), sys.argv[i + 2].upper()
        qcn = dict((s[0], s[1]) for s in SEASONS)[qen]
        todo = [(qy, qen, qcn)]
    print("今天", today, "| 目标季度:", [f"{y}年-{cn}季番" for y, en, cn in todo])
    created = 0
    for y, en, cn in todo:
        name = f"{y}年-{cn}季番"
        qdir = os.path.join(VOD_AGENT, name)
        rows = fetch(y, en, use_cache="--use-cache" in sys.argv)
        keep, drop = [], {}
        for r in rows:
            ok, why = cf.check(title_cn=r.get("title_cn"), title_original=r.get("title_romaji"),
                               rating=(r.get("score") or 0) / 10 if r.get("score") else None,
                               genres=r.get("genres"))
            if ok:
                keep.append(r)
            else:
                drop[why.split("(")[0]] = drop.get(why.split("(")[0], 0) + 1
        print(f"\n[{name}] 抓到 {len(rows)} 部 → 保留 {len(keep)} | 剔除 {drop}")
        if not APPLY:
            print(f"  [dry] 会建目录 {qdir} 与同名季度库")
            continue
        if not keep:
            # 抓取为空（网络抖动或该季尚未公布）⇒ 不建空目录/空库，下次再试
            print("  跳过：本季无可入库作品（未公布或抓取失败），不建空库")
            continue
        os.makedirs(qdir, exist_ok=True)
        built = 0
        for r in keep:
            try:
                d, msg = VP.build_one(r, qdir, apply=True, tmp=SCRATCH)
                if d:
                    built += 1
            except Exception as e:
                print("   ✗", r.get("title_cn"), type(e).__name__)
        iid, how = ensure_library(j, name, os.path.join(VOD_JF, name))
        print(f"  占位 {built} 部 | 库 {how} {iid or ''}")
        created += 1
    if APPLY and created:
        print("排序写入 HTTP", reorder(j))
        j._req("POST", "/Library/Refresh")
        print("已触发扫库")


if __name__ == "__main__":
    main()