"""检测片头片尾并注入 Jellyfin Intro Skipper。
原理：JF 不探测 strm 远程视频 => 插件自身无法分析。
本法绕开：本地 ffmpeg 读网盘 FUSE 挂载 → chromaprint 指纹 → 跨集比对找公共 OP/ED
→ 通过 Intro Skipper 的 POST /Episode/{id}/Segments 直接写入。
时间点同时存本地 JSON（元数据本地自足）。
"""
import os, sys, glob, json, time, subprocess, collections, urllib.parse
sys.path.insert(0, "~/.hermes/skills/personal-media/scripts")
sys.path.insert(0, "~/.hermes/cache/scratch")
from oped_multi import fp, runs, FRAME
from jellyfin_client import Jellyfin

APPLY = os.environ.get("APPLY") == "1"
ONLY = os.environ.get("ONLY")            # 只处理含此关键词的剧
LIMIT_SHOWS = int(os.environ.get("LIMIT_SHOWS", "0"))
ROOT = "<LIBRARY_ROOT>/动漫"
OUT = "~/.hermes/state/oped_segments.json"
MOUNTS = json.load(open("~/.hermes/cache/scratch/mounts.json")) \
    if os.path.exists("~/.hermes/cache/scratch/mounts.json") else None

# 复用 fill_runtime 的 strm→挂载 解析
src = open("~/.hermes/cache/scratch/fill_runtime.py").read().split("strms = sorted")[0]
ns = {}
exec(src, ns)
target, probe = ns["target"], ns["probe"]

j = Jellyfin()
uid = j.user_id()
q = urllib.parse.urlencode({"Recursive": "true", "IncludeItemTypes": "Episode",
                            "Fields": "Path", "Limit": "30000"})
c, d = j._req("GET", f"/Users/{uid}/Items?{q}")
by_path = {}
for x in d.get("Items", []):
    p = (x.get("Path") or "").replace("<NETDISK_ROOT>/<USER>/", "<NETDISK_ROOT>/")
    if p:
        by_path[p] = x["Id"]

state = json.load(open(OUT)) if os.path.exists(OUT) else {}
shows = sorted(glob.glob(ROOT + "/*/*"))
if ONLY:
    shows = [s for s in shows if ONLY in s]
if LIMIT_SHOWS:
    shows = shows[:LIMIT_SHOWS]
print(f"待处理剧集 {len(shows)} | 模式 {'APPLY' if APPLY else 'DRY'}", flush=True)

def pick(h, ref, dur, tail=False):
    """逐级收紧容差，取长度合理(45~150s)的最长公共段"""
    for tol in (8, 5, 3, 1):
        rs = runs(h, ref, tol=tol, minlen=200, gap=max(2, tol // 2))
        for i, _, k in rs:
            L = k * FRAME
            if not (45 <= L <= 150):
                continue
            if tail:
                if not dur:
                    continue
                a = dur - 300 + i * FRAME
                b = dur - 300 + (i + k) * FRAME
                if a > dur * 0.6:
                    return [round(max(0, a), 2), round(min(dur, b), 2)]
            else:
                if (i + k) * FRAME < dur * 0.45:
                    return [round(i * FRAME, 2), round((i + k) * FRAME, 2)]
    return None


def detect(p, ref_p, rh, rt, dur, refdur):
    h, t = fp(p), fp(p, tail=True)
    entry = {}
    if h:
        v = pick(h, rh, dur or refdur)
        if v:
            entry["Introduction"] = v
    if t and dur:
        v = pick(t, rt, dur, tail=True)
        if v:
            entry["Credits"] = v
    return entry


t0 = time.time()
stat = collections.Counter()
for show in shows:
    for season in sorted(glob.glob(show + "/Season *")):
        strms = sorted(glob.glob(season + "/*.strm"))
        reals = []
        for s in strms:
            p = target(s)
            if p and os.path.isfile(p) and s in by_path:
                reals.append((s, p))
        if len(reals) < 3:
            stat["集数不足"] += 1
            continue
        key = season.replace(ROOT + "/", "")
        if key in state and state[key].get("done"):
            stat["已完成"] += 1
            continue
        # 参考集：取中间的一集
        ref_s, ref_p = reals[len(reals) // 2]
        rh, rt = fp(ref_p), fp(ref_p, tail=True)
        if not rh or not rt:
            stat["参考指纹失败"] += 1
            continue
        info = probe(ref_p)
        refdur = info["dur"] if info else 0
        segs = {}
        for s, p in reals:
            iid = by_path[s]
            inf = probe(p)
            dur = inf["dur"] if inf else refdur
            entry = detect(p, ref_p, rh, rt, dur, refdur)
            segs[os.path.basename(s)] = {"id": iid, "dur": dur, "seg": entry}
            if APPLY and entry:
                for typ, (a, b) in entry.items():
                    if b - a < 20:
                        continue
                    cc, rr = j._req("POST", f"/Episode/{iid}/Segments",
                                    body={"Type": typ, "Start": a, "End": b})
                    if cc not in (200, 201, 202):
                        print("  写入失败", os.path.basename(s), typ, cc, str(rr)[:60], flush=True)
            stat["有OP" if "Introduction" in entry else "无OP"] += 1
            stat["有ED" if "Credits" in entry else "无ED"] += 1
        state[key] = {"done": True, "episodes": segs}
        json.dump(state, open(OUT, "w"), ensure_ascii=False)
        print(f"  {key[:60]} {len(reals)}集 用时{int(time.time()-t0)}s", flush=True)
print("统计:", dict(stat), flush=True)