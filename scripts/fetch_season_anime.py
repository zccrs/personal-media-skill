#!/usr/bin/env python3
"""拉取本季新番清单（AniList季度 + Bangumi中文名），输出可用于建点播条目的元数据。

经实例代理访问（直连这两个域名在本环境会超时）。
用法: python fetch_season_anime.py [FALL|WINTER|SPRING|SUMMER] [year] [--out FILE]
"""
import json
import os
import subprocess
import sys
import urllib.parse

PROXY = os.environ.get("LZC_PROXY", "http://169.254.107.18:8080/proxy/1")
BEARER = os.environ.get("LZC_PROXY_BEARER", "")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
SCRATCH = os.path.expanduser("~/.hermes/cache/scratch")

QUERY = """query($season:MediaSeason,$year:Int,$page:Int){
Page(page:$page,perPage:50){
 pageInfo{hasNextPage}
 media(season:$season,seasonYear:$year,type:ANIME,
       format_in:[TV,TV_SHORT,ONA],sort:POPULARITY_DESC){
  id idMal episodes status averageScore popularity
  title{romaji native english}
  synonyms
  startDate{year month day}
  coverImage{extraLarge large}
  bannerImage
  description(asHtml:false)
  genres
  studios(isMain:true){nodes{name}}
  nextAiringEpisode{episode airingAt}
  externalLinks{site url}
 }}}"""


def curl(url, data=None, ctype=None):
    cmd = ["curl", "-s", "-m", "60", "-A", UA, "-o", "-", "-w", "\n%{http_code}"]
    if BEARER:
        cmd += ["-H", "Proxy-Authorization: Bearer " + BEARER]
    if data:
        cmd += ["-X", "POST", "-H", "Content-Type: " + (ctype or "application/json"),
                "--data-binary", data]
    cmd.append(PROXY + "/" + url)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    out = r.stdout.rsplit("\n", 1)
    body = out[0] if len(out) == 2 else r.stdout
    code = out[1].strip() if len(out) == 2 else "?"
    return code, body


def anilist(season, year):
    got, page = [], 1
    while True:
        body = json.dumps({"query": QUERY,
                           "variables": {"season": season, "year": year, "page": page}})
        c, b = curl("https://graphql.anilist.co", body)
        if c != "200":
            print(f"  AniList page{page} HTTP {c}", file=sys.stderr)
            break
        d = json.loads(b)
        pg = ((d.get("data") or {}).get("Page") or {})
        got += pg.get("media") or []
        if not (pg.get("pageInfo") or {}).get("hasNextPage"):
            break
        page += 1
        if page > 4:
            break
    return got


def bangumi_cn():
    """Bangumi 每日放送 → 日文原名到中文名的映射。"""
    c, b = curl("https://api.bgm.tv/calendar")
    m = {}
    if c != "200":
        print("  Bangumi HTTP", c, file=sys.stderr)
        return m
    for day in json.loads(b):
        wd = (day.get("weekday") or {}).get("cn")
        for it in (day.get("items") or []):
            ja, cn = it.get("name"), it.get("name_cn")
            if ja:
                m[ja] = {"cn": cn or ja, "weekday": wd, "bgm_id": it.get("id"),
                         "summary": (it.get("summary") or "")[:400],
                         "rating": ((it.get("rating") or {}).get("score"))}
    return m


def main():
    season = sys.argv[1] if len(sys.argv) > 1 else "FALL"
    year = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 2026
    out = None
    if "--out" in sys.argv:
        out = sys.argv[sys.argv.index("--out") + 1]

    media = anilist(season, year)
    cnmap = bangumi_cn()
    rows = []
    for m in media:
        t = m.get("title") or {}
        native = t.get("native") or ""
        cn = (cnmap.get(native) or {}).get("cn")
        # bangumi_cn() 在 name_cn 缺失时会兜底成日文原名（cn == native），同样算未命中
        if cn and cn == native:
            cn = None
        row = {
            "anilist_id": m.get("id"),
            "mal_id": m.get("idMal"),
            # 🔴 不再 silent fallback 到 english/romaji 冒充中文名：
            # 拿不到中文名时保留原始标题并标 needs_zh=True，交给后续补救流程
            # （Bangumi 搜索 / meta_zh）补中文，否则点播目录会 95% 是英文名。
            "title_cn": cn or t.get("romaji") or native,
            "needs_zh": not cn,
            "title_jp": native,
            "title_romaji": t.get("romaji"),
            "episodes": m.get("episodes"),
            "status": m.get("status"),
            "score": m.get("averageScore"),
            "popularity": m.get("popularity"),
            "start": m.get("startDate"),
            "cover": (m.get("coverImage") or {}).get("extraLarge"),
            "banner": m.get("bannerImage"),
            "genres": m.get("genres"),
            "studio": ((m.get("studios") or {}).get("nodes") or [{}])[0].get("name"),
            "next_ep": m.get("nextAiringEpisode"),
            "weekday": (cnmap.get(native) or {}).get("weekday"),
            "bgm_id": (cnmap.get(native) or {}).get("bgm_id"),
            "bgm_summary": (cnmap.get(native) or {}).get("summary"),
            "desc": (m.get("description") or "")[:600],
        }
        rows.append(row)

    pending = [r for r in rows if r["needs_zh"]]
    print(f"{year} {season}: {len(rows)} 部（Bangumi中文名命中 "
          f"{sum(1 for r in rows if r['bgm_id'])} 部，"
          f"缺中文名待补救 {len(pending)} 部）\n")
    for r in rows[:25]:
        ne = r.get("next_ep") or {}
        nxt = f" 下一集E{ne.get('episode')}" if ne else ""
        flag = "⚠待中文 " if r["needs_zh"] else ""
        print(f"  {flag}{str(r['title_cn'])[:22]:24s} ep={str(r['episodes']):>4} "
              f"{r['status']:12s} 分{str(r['score']):>3} {r.get('weekday') or '':4s}{nxt}")
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, ensure_ascii=False, indent=1)
        print("\n已写入", out)
        if pending:
            ppath = out + ".needs_zh.json"
            with open(ppath, "w", encoding="utf-8") as fh:
                json.dump(pending, fh, ensure_ascii=False, indent=1)
            print(f"⚠ {len(pending)} 部缺中文名（needs_zh）→ {ppath}，"
                  f"请用 Bangumi 搜索等补救流程补中文后再入库")
    elif pending:
        print(f"\n⚠ {len(pending)} 部缺中文名（needs_zh=True），未写 pending 文件"
              f"（加 --out 可导出 .needs_zh.json）", file=sys.stderr)


if __name__ == "__main__":
    main()