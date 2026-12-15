"""Emby 评分补齐（自包含）：Emby 无分而本地 nfo 有有效 <rating> 的，回填并回读。
🔴 必须 GET /Users/{uid}/Items/{id} 取完整实体再 POST /Items/{id}；
   列表接口的 DTO 字段不全，直接 POST 会 400 Value cannot be null (Parameter 'source')。
"""
import sys, os, re
sys.path.insert(0, "~/.hermes/skills/personal-media/scripts")
from emby_local_client import EmbyLocal

APPLY = os.environ.get("APPLY") == "1"
e = EmbyLocal()
uid = e.users()[0]["Id"]
c, d = e._req("GET", "/Items", params={"Recursive": "true", "IncludeItemTypes": "Series,Movie",
                                      "Fields": "Path,CommunityRating", "Limit": "40000", "userId": uid})
todo = []
for x in d.get("Items", []):
    if x.get("CommunityRating") is not None:
        continue
    p = (x.get("Path") or "").replace("/<USER>", "", 1)
    nf = os.path.join(p, "tvshow.nfo" if x.get("Type") == "Series" else "movie.nfo")
    if not os.path.isfile(nf):
        continue
    m = re.search(r"<rating>([\d.]+)</rating>", open(nf, encoding="utf-8-sig").read())
    if m and float(m.group(1)) > 0:
        todo.append((x["Id"], x.get("Name", ""), float(m.group(1))))
print(f"可补分 {len(todo)} | 模式 {'APPLY' if APPLY else 'DRY'}")
ok = bad = 0
for iid, nm, r in todo:
    if not APPLY:
        continue
    c, full = e._req("GET", f"/Users/{uid}/Items/{iid}")
    if not isinstance(full, dict):
        bad += 1
        continue
    full["CommunityRating"] = r
    e._req("POST", f"/Items/{iid}", body=full)
    c2, d2 = e._req("GET", "/Items", params={"Ids": iid, "Fields": "CommunityRating", "userId": uid})
    g = (d2.get("Items") or [{}])[0].get("CommunityRating")
    good = g is not None and abs(float(g) - r) <= 0.05
    ok += good
    bad += (not good)
    if not good:
        print("  ❌", nm[:34], r, "->", g)
print(f"成功 {ok} | 失败 {bad}")