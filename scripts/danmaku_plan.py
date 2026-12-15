#!/usr/bin/env python3
"""生成弹幕 plan.json：把 B站某季的条目匹配到本地视频文件。

匹配规则（按优先级）：
  1) B站 title 形如 001 / 1 / 12 → 按集号匹配 SxxExx
  2) B站 title 形如 1上 / 1下 → 同一集的多段，按"上"的时长给"下"加偏移
  3) B站 title 是中文名（中章/终章 上/特别篇）→ 按集名匹配（用于 Specials）

用法：
  python danmaku_plan.py --series-dir "<挂载绝对路径>" \
      --season 1:22088 --season 0:22088 --out plan.json
  （--season 本地季号:B站season_id，可重复；季号0=Specials）
"""
import argparse
import http.cookiejar
import json
import os
import re
import sys
import urllib.request

def _cookies_path():
    """B站 cookies 路径：env BILI_COOKIES > config.yaml sources.bilibili.cookies_file > ~/.bili-cookies.txt

    ⚠️ cron 运行环境 HOME=~/.hermes/home，兜底不能用 ~（会静默跑空）。
    """
    p = os.environ.get("BILI_COOKIES")
    if p:
        return os.path.expanduser(p)
    cfgp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config.yaml")
    try:
        import yaml
        with open(os.path.normpath(cfgp), encoding="utf-8") as f:
            c = (yaml.safe_load(f) or {}).get("sources", {}).get("bilibili", {}) or {}
        if c.get("cookies_file"):
            return os.path.expanduser(c["cookies_file"])
    except Exception:
        pass
    return "~/.bili-cookies.txt"


def opener():
    cj = http.cookiejar.MozillaCookieJar()
    cj.load(_cookies_path(), ignore_discard=True, ignore_expires=True)
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    op.addheaders = [("User-Agent", "Mozilla/5.0 Chrome/120"),
                     ("Referer", "https://www.bilibili.com")]
    return op


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--series-dir", required=True)
    ap.add_argument("--season", action="append", default=[],
                    help="本地季号:B站番剧season_id[+集号偏移]，如 2:36429+13")
    ap.add_argument("--bv", action="append", default=[],
                    help="本地季号:B站BV号[+集号偏移]（UP主投稿，正版下架时用）")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    op = opener()

    plan = []
    for kind, spec in [("ss", s) for s in a.season] + [("bv", s) for s in a.bv]:
        base, _, off = spec.partition("+")
        lidx, sid = base.split(":")
        lidx, epoff = int(lidx), int(off or 0)
        if kind == "ss":
            res = json.loads(op.open(
                f"https://api.bilibili.com/pgc/view/web/season?season_id={sid}",
                timeout=30).read()).get("result") or {}
            beps = res.get("episodes") or []
        else:
            res = json.loads(op.open(
                f"https://api.bilibili.com/x/web-interface/view?bvid={sid}",
                timeout=30).read()).get("data") or {}
            beps = []
            for p in (res.get("pages") or []):
                part = str(p.get("part") or "").strip()
                m = re.match(r"^0*(\d+)", part)
                beps.append({"title": m.group(1) if m else str(p["page"]),
                             "cid": p["cid"],
                             "duration": (p.get("duration") or 0) * 1000,
                             "long_title": part})
        sdir = os.path.join(a.series_dir, "Specials" if lidx == 0 else f"Season {lidx:02d}")
        if not os.path.isdir(sdir):
            print(f"⚠️ 目录不存在: {sdir}")
            continue
        # ⭐ 必须把 .strm 也算作「视频」：strm 媒体库里视频本体在网盘，
        #    但弹幕 xml 是本地元数据，就放在 strm 旁边同名 .xml。
        #    只认 .mkv/.mp4 会让整个 strm 库「本地0视频」，弹幕全配不上。
        vids = [f for f in sorted(os.listdir(sdir))
                if f.lower().endswith((".mkv", ".mp4", ".strm"))]
        print(f"\n=== 本地季 {lidx} ↔ B站 {sid} ({res.get('title')}) "
              f"本地{len(vids)}视频 / B站{len(beps)}条目 ===")

        # 数字集号分组
        numeric = {}
        named = {}
        for e in beps:
            t = str(e.get("title") or "").strip()
            m = re.match(r"^0*(\d+)([上下]?)$", t)
            rec = {"cid": e["cid"], "dur": (e.get("duration") or 0) / 1000.0,
                   "part": m.group(2) if m else "", "label": t,
                   "long": str(e.get("long_title") or "")}
            if m:
                numeric.setdefault(int(m.group(1)), []).append(rec)
            else:
                named[t] = rec

        # 数字集 → 视频（⚠️ Specials 季必须跳过：S00E02 的编号与 B站 002 无关，
        # 特典只能按名字匹配，否则会把正片第2集的弹幕错配给"中章"）
        if lidx != 0:
            for ep, parts in sorted(numeric.items()):
                le = ep + epoff          # 本地集号 = B站集号 + 偏移
                pat = re.compile(rf"S{lidx:02d}E{le:02d}\b")
                hit = [v for v in vids if pat.search(v)]
                if not hit:
                    print(f"  ⚠️ B站{ep:02d}→本地E{le:02d} 无对应视频")
                    continue
                parts.sort(key=lambda x: {"": 0, "上": 0, "下": 1}[x["part"]])
                off, pl = 0.0, []
                for p in parts:
                    pl.append({"cid": p["cid"], "offset": off, "label": p["label"]})
                    if len(parts) > 1:
                        off += p["dur"]
                plan.append({"video": os.path.join(sdir, hit[0]), "parts": pl})
                print(f"  ✅ E{le:02d} ← B站{'+'.join(p['label'] for p in parts)} → {hit[0][:44]}")

        # 命名条目（Specials）→ 按集名匹配
        for t, rec in named.items():
            key = t.replace(" ", "")
            hit = [v for v in vids if key in v.replace(" ", "")]
            if not hit:
                print(f"  ⚠️ 命名条目 {t!r} 无对应视频")
                continue
            plan.append({"video": os.path.join(sdir, hit[0]),
                         "parts": [{"cid": rec["cid"], "offset": 0.0, "label": t}]})
            print(f"  ✅ {t} → {hit[0][:46]}")

    json.dump(plan, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\nplan 共 {len(plan)} 个视频 → {a.out}")


if __name__ == "__main__":
    main()