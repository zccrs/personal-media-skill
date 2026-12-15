#!/usr/bin/env python3
"""Quality scoring & best-source selection across heterogeneous candidates.

A candidate is a dict with any of:
  source, title, resolution (e.g. '1920x1080' or width/height), bitrate_kbps,
  codec ('h264'|'hevc'|'av1'), bit_depth (8|10), hdr (bool),
  restored_4k (bool), clean (bool|None), chinese_subs (bool), group, size_bytes,
  duration_s, seeders (for BT), url.

Preference order (configurable via config.quality):
  1. clean 4K restoration/remaster (if prefer_4k_restored & require_clean)
  2. anime 10bit (if anime_prefer_10bit)
  3. Chinese subtitles available (prefer_chinese_subs beats raw size)
  4. trusted release group
  5. highest resolution, then highest bitrate (tiebreak)
Rejects: ads/watermark/CAM/TS/VOSTFR-only, unclean restorations.
"""
import re

RES_RE = re.compile(r"(\d{3,4})\s*[xX×]\s*(\d{3,4})")


def _res(c):
    if c.get("width") and c.get("height"):
        return int(c["width"]), int(c["height"])
    m = RES_RE.search(str(c.get("resolution", "")))
    if m:
        return int(m.group(1)), int(m.group(2))
    r = str(c.get("resolution", "")).lower()
    for tag, h in (("2160", 2160), ("4k", 2160), ("1080", 1080), ("720", 720), ("480", 480)):
        if tag in r:
            return int(h * 16 / 9), h
    return 0, 0


def _pixels(c):
    w, h = _res(c)
    return w * h


def is_rejected(c, prefs):
    tags = " ".join(str(c.get(k, "")) for k in ("group", "title", "tags", "release")).lower()
    for bad in prefs.get("reject_tags", []):
        b = bad.lower()
        # 词边界匹配，否则短标签会误杀正常词：
        #   "TS" 命中 "sweeTSu b"（SweetSub 是知名字幕组）
        #   "ads" 命中 "downloADS"
        # 仍要拦住 CAMRip / TSRip 这类复合词，故允许 rip/src 后缀。
        if re.search(r"(?<![a-z0-9])" + re.escape(b) + r"(?:rip|src)?(?![a-z0-9])", tags):
            # VOSTFR only rejected when chinese subs preferred and none present
            if b == "vostfr" and c.get("chinese_subs"):
                continue
            return True
    if prefs.get("require_clean", True) and c.get("clean") is False:
        return True
    if c.get("restored_4k") and c.get("clean") is False:
        return True
    return False


def score(c, prefs, is_anime=False):
    """Higher is better. Returns (score, reasons[])."""
    if is_rejected(c, prefs):
        return (-1e9, ["rejected"])
    s, why = 0.0, []
    px = _pixels(c)
    # 1. clean 4K restoration
    if prefs.get("prefer_4k_restored", True) and c.get("restored_4k") and c.get("clean", True):
        s += 1_000_000; why.append("clean-4K-restored")
    # 2. anime 10bit
    if is_anime and prefs.get("anime_prefer_10bit", True) and int(c.get("bit_depth") or 8) >= 10:
        s += 200_000; why.append("10bit")
    # 3. chinese subs（要压过码率差，否则高码率无中字版会赢）
    if prefs.get("prefer_chinese_subs", True) and c.get("chinese_subs"):
        s += 400_000; why.append("zh-sub")
    # 4. trusted group
    g = str(c.get("group", ""))
    if any(t.lower() in g.lower() for t in prefs.get("trusted_groups", [])):
        s += 80_000; why.append("trusted-group")
    # 5. 分辨率是**主导项**：直接用像素数。
    #    1080p=2.07M、4K=8.29M，差 6.2M ≫ 10bit 的 200k
    #    ⇒ 同分辨率内 10bit 稳赢；但 8bit 若高一档分辨率（"更多的领先"）仍能反超。
    s += px
    # 6. 码率：权重 20 ⇒ 8bit 要比 10bit 高出 10,000 kbps 以上才可能翻盘，
    #    只是"码率更好些"翻不了（用户口径：同 1080p 动漫 10bit 优先）。
    br = float(c.get("bitrate_kbps") or 0)
    if prefs.get("highest_bitrate_tiebreak", True):
        s += br * float(prefs.get("bitrate_weight", 20))
    # HDR is a separate dimension, small bonus (not a quality ceiling)
    if c.get("hdr"):
        s += 5_000; why.append("HDR")
    # BT availability: dead torrents sink to bottom
    if c.get("seeders") is not None and int(c["seeders"]) == 0:
        s -= 500_000; why.append("0-seeders")
    return s, why


def pick_best(candidates, prefs, is_anime=False):
    scored = []
    for c in candidates:
        sc, why = score(c, prefs, is_anime)
        scored.append((sc, c, why))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored


def comparison_table(candidates, prefs, is_anime=False):
    rows = []
    for sc, c, why in pick_best(candidates, prefs, is_anime):
        w, h = _res(c)
        rows.append({
            "source": c.get("source"), "title": c.get("title"),
            "resolution": f"{w}x{h}" if w else "?",
            "codec": c.get("codec"), "bit_depth": c.get("bit_depth"),
            "bitrate_kbps": c.get("bitrate_kbps"), "hdr": c.get("hdr"),
            "zh_subs": c.get("chinese_subs"), "group": c.get("group"),
            "score": round(sc, 1), "why": ",".join(why),
            "rejected": sc < 0,
        })
    return rows


if __name__ == "__main__":
    demo = [
        {"source": "netdisk", "title": "Yamada netdisk", "resolution": "1920x1080",
         "codec": "h264", "bit_depth": 8, "bitrate_kbps": 1500, "chinese_subs": True},
        {"source": "emby", "title": "Yamada emby", "resolution": "1920x1080",
         "codec": "hevc", "bit_depth": 10, "bitrate_kbps": 6000, "chinese_subs": True,
         "group": "VCB-Studio"},
        {"source": "bilibili", "title": "Yamada 4K restored", "resolution": "3840x2160",
         "codec": "hevc", "bit_depth": 10, "bitrate_kbps": 17000, "restored_4k": True,
         "clean": True, "chinese_subs": True},
        {"source": "bilibili", "title": "fake 4K with ads", "resolution": "3840x2160",
         "restored_4k": True, "clean": False, "bitrate_kbps": 800},
    ]
    prefs = {"prefer_4k_restored": True, "require_clean": True, "anime_prefer_10bit": True,
             "prefer_chinese_subs": True, "trusted_groups": ["VCB-Studio"],
             "reject_tags": ["VOSTFR", "ads"]}
    import json
    print(json.dumps(comparison_table(demo, prefs, is_anime=True), ensure_ascii=False, indent=2))