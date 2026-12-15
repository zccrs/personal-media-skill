"""检测片头片尾(OP/ED)并注入 Jellyfin Intro Skipper。自包含，无外部临时依赖。

原理：JF/Emby 都不探测 strm 指向的远程视频（RunTimeTicks=0 / Container=strm），
      插件自身无法分析。本法绕开：
      本地 ffmpeg 读网盘 FUSE 挂载 → chromaprint 裸指纹 → 跨集比对找公共 OP/ED
      → POST /Episode/{id}/Segments 直接写入插件。时间点同时存本地 JSON。

🔴 缓存键必须用 md5 等稳定哈希，不能用内置 hash()（每进程随机化 ⇒ 跨运行永不命中）。
用法：APPLY=1 python detect_oped.py     # ONLY=关键词 限定剧；FORCE=1 强制重算
"""
import os, sys, glob, json, time, struct, hashlib, subprocess, collections, urllib.parse, fcntl

sys.path.insert(0, "~/.hermes/skills/personal-media/scripts")
from jellyfin_client import Jellyfin

# 文件锁：避免 cron 与手动跑并发写 state（后者会丢更新）
_LOCK = open("~/.hermes/state/.oped.lock", "w")
try:
    fcntl.flock(_LOCK, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    print("另一个检测进程在跑，本次退出", flush=True)
    sys.exit(0)

APPLY = os.environ.get("APPLY") == "1"
ONLY = os.environ.get("ONLY")
LIMIT_SHOWS = int(os.environ.get("LIMIT_SHOWS", "0"))
BASE = "<LIBRARY_ROOT>"
ROOTS = [BASE + "/" + x for x in ("动漫", "电视剧", "新番点播")]
OUT = "~/.hermes/state/oped_segments.json"
FPCACHE = "~/.hermes/state/fp_cache"
PCACHE = "~/.hermes/state/probe_cache.json"
os.makedirs(FPCACHE, exist_ok=True)
FRAME = 0.128

MOUNTS = {'ZEuS0rzx': '<QUARK_MOUNT>/<USER_DIR>', 'knW8qdkl': '<M115_MOUNT>/<USER_DIR>'}
MOUNT = '<QUARK_MOUNT>/<USER_DIR>'
SHARE_PREFIX = 'https://<OPENLIST_HOST>/sd/'
pcache = json.load(open(PCACHE)) if os.path.exists(PCACHE) else {}


def target(strm):
    """strm 的 http 直链 → 网盘 FUSE 挂载真实路径。非 http（占位卡）返回 None。"""
    try:
        h = open(strm, encoding="utf-8", errors="ignore").read().strip()
    except OSError:
        return None
    if not h.startswith(SHARE_PREFIX):
        return None
    sid, rel = h[len(SHARE_PREFIX):].split("/", 1)
    return os.path.join(MOUNTS.get(sid, MOUNT), urllib.parse.unquote(rel))


def probe(p):
    if p in pcache:
        return pcache[p]
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "format=duration:stream=width,height,pix_fmt",
                            "-of", "json", p], capture_output=True, timeout=120)
        d = json.loads(r.stdout or b"{}")
        s = (d.get("streams") or [{}])[0]
        dur = float((d.get("format") or {}).get("duration") or 0)
        if not dur or not s.get("width"):
            return None
        pix = s.get("pix_fmt") or ""
        info = {"dur": dur, "w": s["width"], "h": s["height"],
                "bits": 10 if ("10le" in pix or "10be" in pix or "p10" in pix) else 8}
        pcache[p] = info
        return info
    except Exception:
        return None


def load(p):
    b = open(p, "rb").read()
    return list(struct.unpack("<" + "I" * (len(b) // 4), b))


def fp(path, tail=False, dur=300):
    key = hashlib.md5(f"{path}|{tail}|{dur}".encode()).hexdigest() + ".raw"
    out = os.path.join(FPCACHE, key)
    if os.path.exists(out) and os.path.getsize(out) > 100:
        return load(out)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error"]
    cmd += ["-sseof", f"-{dur}"] if tail else ["-t", str(dur)]
    cmd += ["-i", path, "-map", "0:a:0", "-f", "chromaprint", "-fp_format", "raw", out, "-y"]
    try:
        subprocess.run(cmd, capture_output=True, timeout=300)
    except subprocess.TimeoutExpired:
        return []
    return load(out) if os.path.exists(out) else []


def runs(A, B, tol=8, minlen=60, gap=6):
    """找所有足够长的公共段，允许最多 gap 帧不匹配。"""
    idx = collections.defaultdict(list)
    for j, v in enumerate(B):
        idx[v].append(j)
    found, seen = [], set()
    for i, v in enumerate(A):
        for j in idx.get(v, ()):
            if (i, j) in seen:
                continue
            k = bad = 0
            while i + k < len(A) and j + k < len(B):
                if bin(A[i + k] ^ B[j + k]).count("1") <= tol:
                    bad = 0
                else:
                    bad += 1
                    if bad > gap:
                        k -= bad
                        break
                seen.add((i + k, j + k))
                k += 1
            if k >= minlen:
                found.append((i, j, k))
    found.sort(key=lambda x: -x[2])
    return found[:3]


def pick(h, ref, dur, tail=False):
    """逐级收紧容差，取长度合理(45~150s)的最长公共段，防误匹配整段。"""
    for tol in (8, 5, 3, 1):
        for i, _, k in runs(h, ref, tol=tol, minlen=200, gap=max(2, tol // 2)):
            L = k * FRAME
            if not (45 <= L <= 150):
                continue
            if tail:
                if not dur:
                    continue
                a, b = dur - 300 + i * FRAME, dur - 300 + (i + k) * FRAME
                if a > dur * 0.6:
                    return [round(max(0, a), 2), round(min(dur, b), 2)]
            elif (i + k) * FRAME < dur * 0.45:
                return [round(i * FRAME, 2), round((i + k) * FRAME, 2)]
    return None


j = Jellyfin()
uid = j.user_id()
q = urllib.parse.urlencode({"Recursive": "true", "IncludeItemTypes": "Episode",
                            "Fields": "Path", "Limit": "60000"})
c, d = j._req("GET", f"/Users/{uid}/Items?{q}")
by_path = {}
for x in d.get("Items", []):
    p = (x.get("Path") or "").replace("<NETDISK_ROOT>/<USER>/", "<NETDISK_ROOT>/")
    if p:
        by_path[p] = x["Id"]

state = json.load(open(OUT)) if os.path.exists(OUT) else {}
shows = []
for R in ROOTS:
    shows += sorted(glob.glob(R + "/*/*")) + sorted(glob.glob(R + "/*"))
shows = [s for s in dict.fromkeys(shows) if os.path.isdir(s)]
if ONLY:
    shows = [s for s in shows if ONLY in s]
if LIMIT_SHOWS:
    shows = shows[:LIMIT_SHOWS]
print(f"待处理剧集 {len(shows)} | 模式 {'APPLY' if APPLY else 'DRY'}", flush=True)

t0 = time.time()
stat = collections.Counter()
for show in shows:
    for season in sorted(glob.glob(show + "/Season *")):
        reals = []
        for s in sorted(glob.glob(season + "/*.strm")):
            p = target(s)
            if p and os.path.isfile(p) and s in by_path:
                reals.append((s, p))
        if len(reals) < 3:
            stat["集数不足"] += 1
            continue
        key = season.replace(BASE + "/", "")
        prev = state.get(key)
        prev_ok = bool(prev) and any(e.get("seg") for e in (prev.get("episodes") or {}).values())
        if prev and prev.get("done") and prev_ok and len(prev.get("episodes", {})) == len(reals) \
                and not os.environ.get("FORCE"):
            stat["已完成"] += 1
            continue  # 集数未变且已有检出 => 跳过；有新集或整季判空则重跑
        # 🔴 单一参考集不够：冷开场/无OP的参考会让整季判空；
        #    且不同集的 OP 位置/有无差别很大（Re:Zero 常跳过 OP）。
        #    建「参考池」：均匀取若干集的指纹，每集依次比对，任一命中即采用。
        n = len(reals)
        pool_idx = [i for i in dict.fromkeys(
            [n // 2, 1, 2, n // 4, 3 * n // 4, 0, n - 2]) if 0 <= i < n]
        pool = []
        for ri in pool_idx[:5]:
            rp = reals[ri][1]
            h, t = fp(rp), fp(rp, tail=True)
            inf = probe(rp)
            if h:
                pool.append((h, t, inf["dur"] if inf else 0))
        if not pool:
            stat["参考指纹失败"] += 1
            continue
        refdur = pool[0][2]
        segs = {}
        for s, p in reals:
            iid = by_path[s]
            inf = probe(p)
            dur = inf["dur"] if inf else refdur
            entry = {}
            h, t = fp(p), fp(p, tail=True)
            for rh, rt, rd in pool:
                if h and "Introduction" not in entry:
                    v = pick(h, rh, dur or rd)
                    if v:
                        entry["Introduction"] = v
                if t and dur and "Credits" not in entry and rt:
                    v = pick(t, rt, dur, tail=True)
                    if v:
                        entry["Credits"] = v
                if "Introduction" in entry and "Credits" in entry:
                    break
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
        json.dump(pcache, open(PCACHE, "w"), ensure_ascii=False)
        print(f"  {key[:60]} {len(reals)}集 用时{int(time.time()-t0)}s", flush=True)
json.dump(pcache, open(PCACHE, "w"), ensure_ascii=False)
print("统计:", dict(stat), flush=True)