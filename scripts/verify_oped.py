import sys, json
sys.path.insert(0, "~/.hermes/skills/personal-media/scripts")
from jellyfin_client import Jellyfin
j = Jellyfin()
d = json.load(open("~/.hermes/state/oped_segments.json"))
ok = tot = 0
for k, v in d.items():
    print(k)
    for fn, e in sorted(v["episodes"].items()):
        c, r = j._req("GET", f"/Episode/{e['id']}/Segments")
        got = r or []
        tot += 1
        if got:
            ok += 1
        desc = ", ".join("%s %.0f-%.0f" % (s["Type"], s["Start"], s["End"]) for s in got)
        print("  %-14s JF内片段 %d: %s" % (fn[-12:], len(got), desc))
print("\n✅ JF 回读验证: %d/%d 集有片头片尾数据" % (ok, tot))