#!/usr/bin/env python3
"""种子标题 → 标准候选 → 用技能自带 quality.pick_best 择优（不另造评分轮子）。

候选字段对齐 quality.py 的约定：resolution/bit_depth/codec/chinese_subs/
group/seeders/restored_4k/clean/size_bytes。
"""
import os
import re

import yaml

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def prefs():
    try:
        c = yaml.safe_load(open(os.path.join(SKILL_DIR, "config.yaml"),
                                encoding="utf-8")) or {}
        return c.get("quality") or {}
    except Exception:
        return {}


def size_bytes(s):
    m = re.search(r"([\d.]+)\s*(TiB|GiB|MiB|KiB|TB|GB|MB|KB|B)", str(s), re.I)
    if m:
        v = float(m.group(1))
        u = m.group(2).upper().replace("IB", "B")
        return int(v * {"B": 1, "KB": 1024, "MB": 1024**2,
                        "GB": 1024**3, "TB": 1024**4}[u])
    try:
        return int(s)
    except Exception:
        return 0


def human_size(n):
    try:
        n = float(n)
    except Exception:
        return str(n or "?")
    for u in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or u == "TiB":
            return f"{int(n)}B" if u == "B" else f"{n:.1f}{u}"
        n /= 1024


def parse(title, seeders=0, size="", url="", source="nyaa"):
    t = title
    tl = t.lower()
    g = re.match(r"\s*[\[【]([^\]】]+)[\]】]", t)
    group = g.group(1) if g else ""
    res = ""
    m = re.search(r"(2160|1080|720|480)[pP]", t)
    if m:
        res = {"2160": "3840x2160", "1080": "1920x1080",
               "720": "1280x720", "480": "854x480"}[m.group(1)]
    elif re.search(r"\b4k\b", tl):
        res = "3840x2160"
    depth = 10 if re.search(r"10\s*bit|10bit|hi10|ma10p|hevc-10", tl) else 8
    codec = ("hevc" if re.search(r"hevc|x265|h\.?265", tl) else
             "av1" if re.search(r"\bav1\b", tl) else
             "h264" if re.search(r"avc|x264|h\.?264", tl) else "")
    zh = bool(re.search(r"chs|cht|简|繁|中文|中字|双语|multisub|multi-sub|"
                        r"简日|简繁|gb|big5", tl))
    # 简体优先（用户口径），繁体单独标记
    zh_simplified = bool(re.search(r"chs|简体|简日|简繁|gb\b|中文", tl))
    restored = bool(re.search(r"remaster|restored|修复|重制|bdrip.*4k", tl))
    clean = None
    if re.search(r"水印|广告|watermark|\bads\b|hardsub.*promo", tl):
        clean = False
    return {
        "source": source, "title": t, "group": group,
        "resolution": res, "bit_depth": depth, "codec": codec,
        "chinese_subs": zh, "zh_simplified": zh_simplified,
        "restored_4k": restored, "clean": clean,
        "seeders": int(seeders or 0), "size_bytes": size_bytes(size),
        "size": size, "url": url,
    }


def rank(cands, is_anime=True, want_simplified=True):
    """用 quality.pick_best 排序；同分时简体中字优先、体积适中优先。"""
    import quality
    p = prefs()
    scored = quality.pick_best(cands, p, is_anime=is_anime)
    out = []
    for sc, c, why in scored:
        if sc < 0:
            continue
        bonus = 0
        if want_simplified and c.get("zh_simplified"):
            bonus += 60_000
        # 单集别选超大原盘（>8GB 多为 BDMV/合集）
        if c.get("size_bytes", 0) > 8 * 1024**3:
            bonus -= 300_000
        out.append((sc + bonus, c, why))
    out.sort(key=lambda x: -x[0])
    return out


if __name__ == "__main__":
    demo = [
        "[SweetSub&LoliHouse] 冰之城墙 / Koori no Jouheki - 25 [WebRip 1080p HEVC-10bit][简日内封]",
        "[SweetSub][冰之城墙][Koori no Jouheki][25][WebRip][1080P][AVC 8bit][简日双语]",
        "[桜都字幕组] 冰之城墙 / Koori no Jouheki [24][1080P][简繁内封]",
        "[Feibanyama] Blue Box S02E06 [BILIBILI WebRip 2160p H265 Veryslow EAC3]",
        "[Erai-raws] Ao no Hako Season 2 - 10 [1080p NF WEBRip AAC][MultiSub]",
    ]
    cs = [parse(d, seeders=50, size="500 MiB") for d in demo]
    for sc, c, why in rank(cs):
        print(f"{sc:>12.0f} | {c['resolution']:>9} {c['bit_depth']}bit "
              f"zh={c['chinese_subs']}简={c['zh_simplified']} | {c['title'][:62]}")