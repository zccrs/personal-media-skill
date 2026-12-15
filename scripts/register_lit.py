"""把「已点亮但未登记追番」的作品补登记，使其进入追新集流程。
只加登记，不动视频、不补片、不删占位。先备份登记表。
"""
import json, os, sys, glob, re, time, shutil

S = "~/.hermes/skills/personal-media/scripts"
sys.path.insert(0, S)
from jellyfin_client import Jellyfin

REG = "~/.hermes/state/vod_follow.json"
UNF = "~/.hermes/cache/scratch/vod_unfollowed.json"
BASE = "<LIBRARY_ROOT>"
APPLY = os.environ.get("APPLY") == "1"

reg = json.load(open(REG))
unf = json.load(open(UNF))
shutil.copy(REG, REG + ".bak_" + time.strftime("%Y%m%d_%H%M%S"))

j = Jellyfin()
uid = j.user_id()
import urllib.parse
q = urllib.parse.urlencode({"Recursive": "true", "IncludeItemTypes": "Series",
                            "Fields": "Path,ProviderIds", "Limit": "9000"})
c, d = j._req("GET", f"/Users/{uid}/Items?{q}")
by_name = {}
for x in d.get("Items", []):
    p = (x.get("Path") or "").replace("<NETDISK_ROOT>/<USER>/", "<NETDISK_ROOT>/")
    by_name[os.path.basename(p.rstrip("/"))] = x

added = []
for w in unf.get("lit_works", []):
    if w.get("registered"):
        continue
    folder = w["folder"]
    nm = re.sub(r"\s*\(\d{4}\).*", "", folder).strip()
    if nm in reg:
        continue
    # 取最新一季作为追番季（老季已完结，追新集只关心最新季）
    sn = max(w["seasons"])
    nfo = os.path.join(BASE, "新番点播", w["quarter"], folder, "tvshow.nfo")
    tm = w.get("tmdb_id") or ""
    if not tm and os.path.exists(nfo):
        t = open(nfo, encoding="utf-8-sig").read()
        m = re.search(r"<tmdbid>(\d+)</tmdbid>", t) or re.search(r"\{tmdb-(\d+)\}", folder)
        tm = m.group(1) if m else ""
    jf = by_name.get(folder)
    rec = {"name": nm, "jellyfin_id": (jf or {}).get("Id", ""),
           "mikan_id": None, "anilist_id": None, "tmdb_id": tm,
           "season": sn, "ep_offset": 0, "in_vod": True,
           "registered": time.strftime("%Y-%m-%d %H:%M:%S"),
           "downloaded": [], "cover": "", "overview": "",
           "note": "已点亮作品补登记（追新集用）"}
    # downloaded 预填已有集（真视频可能落在动漫库或点播库，两处都扫），避免重复提交离线
    stem = re.sub(r"\s*\(\d{4}\).*", "", folder).strip()
    for lib in ("新番点播", "动漫", "电视剧"):
        for d2 in glob.glob(os.path.join(BASE, lib, w["quarter"], stem + "*",
                                         f"Season {sn:02d}")):
            for f in glob.glob(d2 + "/*.strm"):
                try:
                    if open(f, encoding="utf-8", errors="ignore").read().strip().startswith("http"):
                        m = re.search(r"S\d+E(\d+)", os.path.basename(f))
                        if m:
                            rec["downloaded"].append(int(m.group(1)))
                except OSError:
                    pass
    rec["downloaded"] = sorted(set(rec["downloaded"]))
    added.append((nm, sn, tm, len(rec["downloaded"]), bool(rec["jellyfin_id"])))
    if APPLY:
        reg[nm] = rec

print(f"待补登记 {len(added)} 部 | 模式 {'APPLY' if APPLY else 'DRY'}")
for nm, sn, tm, nd, ok in added:
    print(f"  {nm[:32]:34s} S{sn:02d} tmdb={tm or '-':8s} 已有{nd:3d}集 JF={'✓' if ok else '✗'}")
if APPLY:
    json.dump(reg, open(REG, "w"), ensure_ascii=False, indent=1)
    print(f"✅ 登记表 {len(reg)} 部")