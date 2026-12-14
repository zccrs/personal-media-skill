#!/usr/bin/env python3
"""蜜柑计划（Mikan Project）季度番组与分集种子。

季度列表接口（从 mikan.min.js 逆出来的真实参数）：
  GET /Home/BangumiCoverFlowByDayOfWeek?year=2026&seasonStr=秋
  ⚠️ 参数是 seasonStr（春/夏/秋/冬），不是 seasonNum；
     /Home/BangumiCoverFlow 只返回 SVG 骨架（1129B），必须用 ByDayOfWeek。
分集种子：GET /RSS/Bangumi?bangumiId=<id>&subgroupid=<gid>
         或整番 /RSS/Bangumi?bangumiId=<id>

用法:
  python mikan.py season 2026 秋 [--out FILE]
  python mikan.py rss <bangumiId> [--sub <subgroupId>]
"""
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse

PROXY = os.environ.get("LZC_PROXY", "http://169.254.107.18:8080/proxy/1")
BEARER = os.environ.get("LZC_PROXY_BEARER", "")
BASE = "https://mikanani.me"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
SEASONS = {"春": 1, "夏": 2, "秋": 3, "冬": 4}


def get(path, timeout=60):
    url = BASE + path
    cmd = ["curl", "-s", "-m", str(timeout), "-A", UA,
           "-H", "X-Requested-With: XMLHttpRequest",
           "-H", "Referer: " + BASE + "/"]
    if BEARER:
        cmd += ["-H", "Proxy-Authorization: Bearer " + BEARER]
    cmd.append(PROXY + "/" + url)
    out = ""
    for attempt in range(6):
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 30)
        out = r.stdout or ""
        if len(out) > 1500:
            return out
        # 蜜柑/代理会瞬时限流（502 "proxy request failed"）。实测 6/12/18s 退避
        # 仍可能全撞在同一窗口，需要更长间隔（30s 级）才稳。
        time.sleep(10 + attempt * 20)
    return out


def season(year, season_str):
    """返回该季度全部番组：id/中文名/封面/最近更新日/星期。"""
    q = urllib.parse.urlencode({"year": year, "seasonStr": season_str})
    t = get("/Home/BangumiCoverFlowByDayOfWeek?" + q)
    if not t or "an-text" not in t:
        return []
    out, seen = [], set()
    # 以 an-text 为锚，向前找最近的 data-bangumiid / 封面 / 更新日
    for m in re.finditer(r'class="an-text"[^>]*>(.*?)</a>', t, re.S):
        name = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
        back = t[max(0, m.start() - 1200):m.start()]
        ids = re.findall(r'data-bangumiid="(\d+)"', back)
        if not ids:
            continue
        bid = ids[-1]
        if bid in seen:
            continue
        seen.add(bid)
        cov = re.findall(r'data-src="(/images/Bangumi/[^"]+)"', back)
        date = re.findall(r'class="date-text">([^<]+)<', back)
        dow = re.findall(r'data-dayofweek="(\d)"', t[:m.start()])
        out.append({
            "mikan_id": bid,
            "name_cn": name,
            "cover": (BASE + html.unescape(cov[-1])) if cov else "",
            "updated": date[-1].strip() if date else "",
            "weekday": (int(dow[-1]) + 1) if dow else None,
            "year": year, "season": season_str,
            "page": f"{BASE}/Home/Bangumi/{bid}",
        })
    return out


def rss(bangumi_id, subgroup_id=None):
    """该番组的分集种子（含全部字幕组）。"""
    q = {"bangumiId": bangumi_id}
    if subgroup_id:
        q["subgroupid"] = subgroup_id
    t = get("/RSS/Bangumi?" + urllib.parse.urlencode(q))
    out = []
    for it in re.findall(r"<item>(.*?)</item>", t, re.S):
        def g(tag):
            m = re.search(rf"<{tag}>(.*?)</{tag}>", it, re.S)
            return html.unescape(m.group(1).strip()) if m else ""
        title = g("title")
        link = g("link") or g("guid")
        enc = re.search(r'<enclosure[^>]*url="([^"]+)"', it)
        tor = html.unescape(enc.group(1)) if enc else link
        mag = re.search(r'href="(magnet:[^"]+)"', it)
        out.append({
            "title": title,
            "torrent": tor,
            "magnet": html.unescape(mag.group(1)) if mag else "",
            "size": g("contentLength") or g("size"),
            "pub": g("pubDate") or g("torrent>pubDate"),
            "page": link,
            "subgroup": g("subgroup") or g("author"),
        })
    return out


def parse_episode(title):
    """从种子标题猜集号：[Group] Name - 07 [1080p] / S02E07 / 第07话。"""
    t = title
    for p in (r"S\d\d E(\d{1,3})", r"S\d\dE(\d{1,3})",
              r"-\s*(\d{1,3})\s*(?:v\d)?\s*[\[\(]",
              r"第\s*(\d{1,3})\s*[话話集]",
              r"\[(\d{1,3})\s*(?:v\d)?\s*(?:END|Fin)?\]",
              r"\s(\d{1,3})\s*\["):
        m = re.search(p, t, re.I)
        if m:
            n = int(m.group(1))
            if 1 <= n <= 1800:
                return n
    return None


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "season"
    if cmd == "season":
        y = sys.argv[2] if len(sys.argv) > 2 else "2026"
        s = sys.argv[3] if len(sys.argv) > 3 else "秋"
        rows = season(y, s)
        print(f"{y}年{s}季：{len(rows)} 部")
        for r in rows[:15]:
            print(f"  [{r['mikan_id']}] {r['name_cn'][:32]}  更新{r['updated']}")
        if "--out" in sys.argv:
            p = sys.argv[sys.argv.index("--out") + 1]
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(rows, fh, ensure_ascii=False, indent=1)
            print("写入", p)
    elif cmd == "rss":
        bid = sys.argv[2]
        sub = None
        if "--sub" in sys.argv:
            sub = sys.argv[sys.argv.index("--sub") + 1]
        rows = rss(bid, sub)
        print(f"番组{bid}: {len(rows)} 条种子")
        for r in rows[:12]:
            print(f"  E{parse_episode(r['title'])} | {r['title'][:74]} | {r['size']}")