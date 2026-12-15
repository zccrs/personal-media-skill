"""补回被清空/本就缺失的单集简介（只处理 episode nfo，不动 season.nfo）。
来源：Bangumi 缓存 -> Bangumi API -> 保留原样（不编造）。
"""
import os, re, glob, json, sys, time, urllib.parse, urllib.request

APPLY = os.environ.get("APPLY") == "1"
ROOT = "<LIBRARY_ROOT>/动漫"
cache = json.load(open("~/.hermes/cache/scratch/bgm_eps_cache.json"))
print("Bangumi 缓存条目:", len(cache))
UA = {"User-Agent": "personal-media/1.0 (https://github.com/<USER>/personal-media-skill)"}


def has_cn(s):
    return bool(re.search(r"[\u4e00-\u9fff]", s or "")) and not re.search(r"[\u3040-\u30ff]", s or "")


def bgm_fetch(sid):
    u = f"https://api.bgm.tv/v0/episodes?subject_id={sid}&type=0&limit=200"
    try:
        r = urllib.request.Request(u, headers=UA)
        with urllib.request.urlopen(r, timeout=40) as f:
            return json.load(f).get("data", [])
    except Exception:
        return []


def bgm_search(name):
    u = f"https://api.bgm.tv/search/subject/{urllib.parse.quote(name)}?type=2&responseGroup=small&max_results=8"
    try:
        r = urllib.request.Request(u, headers=UA)
        with urllib.request.urlopen(r, timeout=40) as f:
            for it in json.load(f).get("list", []) or []:
                if it.get("id"):
                    return str(it["id"])
    except Exception:
        pass
    return None


gaps = []
for nf in glob.glob(ROOT + "/*/*/*/*.nfo"):
    if os.path.basename(nf) in ("tvshow.nfo", "season.nfo"):
        continue
    t = open(nf, encoding="utf-8-sig").read()
    if re.search(r"<plot>\s*\S", t):
        continue
    m = re.search(r"S(\d+)E(\d+)", os.path.basename(nf))
    if not m:
        continue
    gaps.append((nf, int(m.group(1)), int(m.group(2)), t))
print("缺简介单集:", len(gaps), "| 模式", "APPLY" if APPLY else "DRY")

# 按剧分组，取 tvshow.nfo 的 bangumiid
byshow = {}
for nf, s, e, t in gaps:
    show = os.path.dirname(os.path.dirname(nf))
    byshow.setdefault(show, []).append((nf, s, e, t))

filled = miss = 0
for show, eps in byshow.items():
    tn = os.path.join(show, "tvshow.nfo")
    sid = None
    if os.path.isfile(tn):
        m = re.search(r"<bangumiid>(\d+)</bangumiid>", open(tn, encoding="utf-8-sig").read())
        if m:
            sid = m.group(1)
    if not sid:
        nm = re.sub(r"\s*\(\d{4}\).*", "", os.path.basename(show))
        sid = bgm_search(nm)
        time.sleep(1)
    data = cache.get(str(sid)) if sid else None
    if not data and sid:
        data = bgm_fetch(sid)
        time.sleep(1)
    if not data:
        print("  无 Bangumi 数据:", os.path.basename(show)[:40], f"({len(eps)}集)")
        miss += len(eps)
        continue
    idx = {}
    for ep in data:
        n = ep.get("sort") or ep.get("ep")
        try:
            n = int(float(n))
        except (TypeError, ValueError):
            continue
        desc = (ep.get("desc") or "").strip()
        cn = (ep.get("name_cn") or "").strip()
        if desc or cn:
            idx[n] = (cn, desc)
    for nf, s, e, t in eps:
        got = idx.get(e)
        if not got or not has_cn(got[1]):
            miss += 1
            continue
        cn, desc = got
        desc = desc.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        t2 = re.sub(r"<plot\s*/>", f"<plot>{desc}</plot>", t)
        if t2 == t:
            t2 = re.sub(r"<plot>\s*</plot>", f"<plot>{desc}</plot>", t)
        if t2 != t:
            if APPLY:
                open(nf, "w", encoding="utf-8").write(t2)
            filled += 1
print(f"\n✅ 补齐 {filled} | 仍缺 {miss}")