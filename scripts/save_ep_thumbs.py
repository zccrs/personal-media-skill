"""把 JF 已抓到的单集剧照下载并存到本地媒体库（<strm基名>-thumb.jpg）。
JF 对 strm 条目不会自动把图写进媒体文件夹，所以由我们落盘。
判据：单集 Primary 与所属剧集 Primary 字节不同 => 是真剧照，不是海报兜底。
"""
import sys, os, glob, time, json, urllib.parse, urllib.request, hashlib
sys.path.insert(0, "~/.hermes/skills/personal-media/scripts")
from jellyfin_client import Jellyfin, CLIENT_HDR

APPLY = os.environ.get("APPLY") == "1"
j = Jellyfin()
uid = j.user_id()

def img(iid, itype="Primary"):
    u = f"{j.base}/Items/{iid}/Images/{itype}?maxWidth=1280"
    hdr = {"Authorization": CLIENT_HDR + (f', Token="{j.token}"' if j.token else "")}
    try:
        r = urllib.request.Request(u, headers=hdr)
        with urllib.request.urlopen(r, timeout=60) as f:
            return f.read()
    except Exception:
        return None

q = urllib.parse.urlencode({"Recursive": "true", "IncludeItemTypes": "Episode",
                            "Fields": "Path,SeriesId,ImageTags", "Limit": "30000"})
c, d = j._req("GET", f"/Users/{uid}/Items?{q}")
items = [x for x in d.get("Items", []) if "/媒体库/动漫/" in (x.get("Path") or "")]
print("动漫库单集:", len(items), "| 模式", "APPLY" if APPLY else "DRY")

series_cache = {}
saved = skipped = noimg = 0
t0 = time.time()
for n, x in enumerate(items, 1):
    p = x["Path"].replace("<NETDISK_ROOT>/<USER>/", "<NETDISK_ROOT>/")
    if not os.path.isfile(p):
        continue
    thumb = os.path.splitext(p)[0] + "-thumb.jpg"
    if os.path.exists(thumb):
        skipped += 1
        continue
    sid = x.get("SeriesId")
    if sid not in series_cache:
        b = img(sid)
        series_cache[sid] = hashlib.md5(b).hexdigest() if b else None
    b = img(x["Id"])
    if not b:
        noimg += 1
        continue
    if series_cache.get(sid) and hashlib.md5(b).hexdigest() == series_cache[sid]:
        noimg += 1          # 海报兜底，不是剧照
        continue
    if APPLY:
        open(thumb, "wb").write(b)
    saved += 1
    if n % 100 == 0:
        print(f"  {n}/{len(items)} 已存{saved} 无剧照{noimg} 用时{int(time.time()-t0)}s")
print(f"完成: 新存 {saved} | 已有 {skipped} | 无真剧照 {noimg}")