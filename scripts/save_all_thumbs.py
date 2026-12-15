"""全库单集/电影剧照落盘：<基名>-thumb.jpg。
JF 对 strm 不自动写图到媒体文件夹，故由本地落盘。
判据：条目 Primary 与其父(剧集/季) Primary 字节不同 => 真剧照。
"""
import sys, os, time, urllib.parse, urllib.request, hashlib, collections
sys.path.insert(0, "~/.hermes/skills/personal-media/scripts")
from jellyfin_client import Jellyfin, CLIENT_HDR

APPLY = os.environ.get("APPLY") == "1"
j = Jellyfin()
uid = j.user_id()
HDR = {"Authorization": CLIENT_HDR + (f', Token="{j.token}"' if j.token else "")}


def img(iid):
    try:
        r = urllib.request.Request(f"{j.base}/Items/{iid}/Images/Primary?maxWidth=1280", headers=HDR)
        with urllib.request.urlopen(r, timeout=60) as f:
            return f.read()
    except Exception:
        return None


q = urllib.parse.urlencode({"Recursive": "true", "IncludeItemTypes": "Episode,Movie",
                            "Fields": "Path,SeriesId,SeasonId", "Limit": "40000"})
c, d = j._req("GET", f"/Users/{uid}/Items?{q}")
items = []
for x in d.get("Items", []):
    p = (x.get("Path") or "").replace("<NETDISK_ROOT>/<USER>/", "<NETDISK_ROOT>/")
    if p.startswith("<NETDISK_ROOT>/") and os.path.isfile(p):
        items.append((x, p))
print("可落盘条目:", len(items), "| 模式", "APPLY" if APPLY else "DRY", flush=True)

cache = {}
stat = collections.Counter()
t0 = time.time()
for n, (x, p) in enumerate(items, 1):
    thumb = os.path.splitext(p)[0] + "-thumb.jpg"
    if os.path.exists(thumb):
        stat["已有"] += 1
        continue
    b = img(x["Id"])
    if not b:
        stat["无图"] += 1
        continue
    parent = x.get("SeasonId") or x.get("SeriesId")
    if parent:
        if parent not in cache:
            pb = img(parent)
            cache[parent] = hashlib.md5(pb).hexdigest() if pb else None
        if cache[parent] and hashlib.md5(b).hexdigest() == cache[parent]:
            stat["海报兜底"] += 1
            continue
    if APPLY:
        open(thumb, "wb").write(b)
    stat["新存"] += 1
    if n % 200 == 0:
        print(f"  {n}/{len(items)} {dict(stat)} 用时{int(time.time()-t0)}s", flush=True)
print("完成:", dict(stat), flush=True)