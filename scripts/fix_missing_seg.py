"""修复：本地有段但 JF 查不到的集（item id 变更），重新解析 id 并注入。"""
import os, sys, json, glob, urllib.parse
sys.path.insert(0, "~/.hermes/skills/personal-media/scripts")
from jellyfin_client import Jellyfin

j = Jellyfin()
uid = j.user_id()
ST = "~/.hermes/state/oped_segments.json"
d = json.load(open(ST))
q = urllib.parse.urlencode({"Recursive": "true", "IncludeItemTypes": "Episode",
                            "Fields": "Path", "Limit": "40000"})
c, r = j._req("GET", f"/Users/{uid}/Items?{q}")
by_path = {}
for x in r.get("Items", []):
    p = (x.get("Path") or "").replace("<NETDISK_ROOT>/<USER>/", "<NETDISK_ROOT>/")
    if p:
        by_path[p] = x["Id"]
BASE = "<LIBRARY_ROOT>"
fixed = miss = 0
for season, v in d.items():
    for bn, e in v.get("episodes", {}).items():
        if not e.get("seg"):
            continue
        p = os.path.join(BASE, season, bn)
        iid = by_path.get(p)
        if not iid:
            miss += 1
            continue
        if iid != e.get("id"):
            e["id"] = iid
        c, r = j._req("GET", f"/Episode/{iid}/Segments")
        arr = r if isinstance(r, list) else []
        have = {x.get("Type") for x in arr}
        for typ, (a, b) in e["seg"].items():
            if typ in have:
                continue
            cc, rr = j._req("POST", f"/Episode/{iid}/Segments",
                            body={"Type": typ, "Start": a, "End": b})
            if cc in (200, 201, 202, 204):
                fixed += 1
                print(f"  ✅ {bn[-22:]} {typ} {a:.1f}-{b:.1f}s")
json.dump(d, open(ST, "w"), ensure_ascii=False)
print(f"补注入 {fixed} 段 | 路径未匹配 {miss}")