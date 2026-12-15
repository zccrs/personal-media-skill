"""回读验证：本地记录的 OP/ED 是否真的写进了 Jellyfin。"""
import sys, json, collections
sys.path.insert(0, "~/.hermes/skills/personal-media/scripts")
from jellyfin_client import Jellyfin

j = Jellyfin()
d = json.load(open("~/.hermes/state/oped_segments.json"))
stat = collections.Counter()
bad = []
for season, v in d.items():
    for base, e in v.get("episodes", {}).items():
        seg = e.get("seg") or {}
        if not seg:
            stat["本地无段"] += 1
            continue
        c, r = j._req("GET", f"/Episode/{e['id']}/Segments")
        # ⚠️ 该端点返回裸 list，不是 {"Items": [...]}
        arr = r if isinstance(r, list) else (r.get("Items") or [] if isinstance(r, dict) else [])
        got = {x.get("Type") for x in arr}
        for typ in seg:
            if typ in got:
                stat[f"{typ} 已生效"] += 1
            else:
                stat[f"{typ} 缺失"] += 1
                bad.append((season[:40], base[:40], typ))
print("验证结果:", dict(stat))
for b in bad[:8]:
    print("  ❌", b)