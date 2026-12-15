"""让 JF 抓单集剧照并存进媒体库（本地），同时保护已写好的中文 nfo。
- ImageFetchers: Episode/Season/Series/Movie 走 TMDb
- MetadataFetchers: 全部清空 => 不覆盖我们的中文标题/简介
- SaveLocalMetadata: True => 图与 nfo 落媒体库
- EnableInternetProviders: True => 允许抓图
先整体备份 LibraryOptions。"""
import sys, json, os, time, urllib.parse
sys.path.insert(0, "~/.hermes/skills/personal-media/scripts")
from jellyfin_client import Jellyfin

BK = f"~/.hermes/state/plugin_cfg_backup/vfolders_{time.strftime('%Y%m%d_%H%M%S')}.json"
APPLY = os.environ.get("APPLY") == "1"
j = Jellyfin()
c, libs = j._req("GET", "/Library/VirtualFolders")
json.dump(libs, open(BK, "w"), ensure_ascii=False, indent=1)
print(f"✅ 已备份 {len(libs)} 个库配置 → {BK}")

IMG = ["The Movie Database"]
changed = 0
for lib in libs:
    name = lib.get("Name")
    if name not in ("动漫", "电影", "电视剧"):
        continue
    o = lib.get("LibraryOptions") or {}
    ct = lib.get("CollectionType") or "tvshows"
    types = ["Series", "Season", "Episode", "BoxSet"] if ct != "movies" else ["Movie", "BoxSet"]
    before = (o.get("SaveLocalMetadata"), o.get("EnableInternetProviders"),
              json.dumps(o.get("ImageFetchers") or {}, ensure_ascii=False)[:40])
    o["SaveLocalMetadata"] = True
    o["EnableInternetProviders"] = True
    o["ImageFetchers"] = {t: IMG for t in types}
    o["MetadataFetchers"] = {t: [] for t in types}      # 保护中文 nfo
    o["MetadataSavers"] = ["Nfo"]
    # 图片抓取上限
    tos = o.get("TypeOptions") or []
    for t in types:
        e = next((x for x in tos if x.get("Type") == t), None)
        if e is None:
            e = {"Type": t}
            tos.append(e)
        e["ImageFetchers"] = IMG
        e["MetadataFetchers"] = []
        e["ImageOptions"] = [{"Type": "Primary", "Limit": 1, "MinWidth": 320}]
    o["TypeOptions"] = tos
    after = (o.get("SaveLocalMetadata"), o.get("EnableInternetProviders"),
             json.dumps(o.get("ImageFetchers") or {}, ensure_ascii=False)[:40])
    if before != after:
        changed += 1
    print(f"  {name}: SaveLocal={o['SaveLocalMetadata']} Net={o['EnableInternetProviders']} "
          f"ImgFetch={types[0]}→TMDb MetaFetch=[]")
    if APPLY:
        cc, r = j._req("POST", "/Library/VirtualFolders/LibraryOptions",
                       {"Id": lib.get("ItemId"), "LibraryOptions": o})
        if cc not in (200, 204):
            print(f"    ❌ 写入失败 {cc} {str(r)[:120]}")

print(f"\n改动库数: {changed} | 模式: {'APPLY' if APPLY else 'DRY-RUN'}")
if APPLY:
    c, libs2 = j._req("GET", "/Library/VirtualFolders")
    ok = sum(1 for l in libs2 if (l.get("LibraryOptions") or {}).get("SaveLocalMetadata"))
    print(f"回读: SaveLocalMetadata=True 的库 {ok}/{len(libs2)}")