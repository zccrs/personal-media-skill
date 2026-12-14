#!/usr/bin/env python3
"""新番点播：为未下载的新番建「可浏览、可点播」的 Jellyfin 条目。

原理：Jellyfin 必须有媒体文件才会建条目，所以放一个 8 秒占位卡视频
（写明"播放即开始下载"），配齐 NFO/海报，让它在 SenPlayer 里和本地番一样能浏览。
用户点播放 → vod_watcher.py 从 /Sessions 检测到 → 自动搜索下载 → 替换为真实文件。

用法:
  python vod_placeholder.py --season-json FILE --limit 5 --dest <网盘目录> [--apply]
  python vod_placeholder.py --pick "番名关键词" --dest <目录> [--apply]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request

FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
FONT_R = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
W, H = 1920, 1080


def safe(name):
    return re.sub(r'[\\/:*?"<>|]', ' ', str(name)).strip()


def card(png, title, sub, hint):
    """渲染占位卡（深色背景 + 中文标题 + 点播提示）。"""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (W, H), (16, 18, 26))
    d = ImageDraw.Draw(img)
    # 顶部色条
    d.rectangle([0, 0, W, 10], fill=(90, 140, 240))
    f_t = ImageFont.truetype(FONT, 76)
    f_s = ImageFont.truetype(FONT_R if os.path.exists(FONT_R) else FONT, 40)
    f_h = ImageFont.truetype(FONT, 52)

    def wrap(text, font, maxw):
        lines, cur = [], ""
        for ch in str(text):
            if d.textlength(cur + ch, font=font) > maxw:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            lines.append(cur)
        return lines[:3]

    y = 300
    for ln in wrap(title, f_t, W - 240):
        d.text(((W - d.textlength(ln, font=f_t)) / 2, y), ln, font=f_t, fill=(240, 244, 255))
        y += 100
    y += 20
    for ln in wrap(sub, f_s, W - 300):
        d.text(((W - d.textlength(ln, font=f_s)) / 2, y), ln, font=f_s, fill=(150, 160, 185))
        y += 56
    y += 50
    for ln in wrap(hint, f_h, W - 240):
        d.text(((W - d.textlength(ln, font=f_h)) / 2, y), ln, font=f_h, fill=(120, 200, 140))
        y += 70
    img.save(png)


def make_mp4(png, mp4, seconds=8):
    """静态卡 → H.264 + 静音 AAC（播放器兼容性最稳）。"""
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
           "-loop", "1", "-i", png,
           "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
           "-t", str(seconds), "-r", "10",
           "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
           "-movflags", "+faststart", mp4]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    return r.returncode == 0 and os.path.exists(mp4)


def fetch_cover(url, dst):
    if not url:
        return False
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        data = urllib.request.urlopen(req, timeout=40).read()
        if len(data) < 2000:
            return False
        with open(dst, "wb") as fh:
            fh.write(data)
        return True
    except Exception:
        return False


def aired_count(row):
    """已播出集数：优先 nextAiringEpisode.episode-1，否则用总集数（已完结）。"""
    ne = row.get("next_ep") or {}
    if ne.get("episode"):
        return max(0, int(ne["episode"]) - 1)
    if str(row.get("status")) in ("FINISHED",):
        return int(row.get("episodes") or 0)
    return int(row.get("episodes") or 0)


def detect_season(row):
    """从标题推导季号（第二季/Season 2/第2期/2nd Season），默认1。"""
    cn = str(row.get("title_cn") or "")
    jp = str(row.get("title_jp") or "")
    ro = str(row.get("title_romaji") or "")
    m = re.search(r"第\s*([一二三四五六七八九十\d]+)\s*[季期]", cn + " " + jp)
    if m:
        z = m.group(1)
        zh = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
        return zh.get(z, None) or (int(z) if z.isdigit() else 1)
    m = re.search(r"Season\s*(\d+)", ro, re.I) or re.search(r"(\d+)(?:nd|rd|th|st)\s+Season", ro, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"第(\d+)期", jp)
    if m:
        return int(m.group(1))
    return 1


def build_one(row, dest, apply=False, tmp=os.path.expanduser("~/.hermes/cache/scratch")):
    title = safe(row.get("title_cn") or row.get("title_romaji"))
    year = (row.get("start") or {}).get("year") or ""
    sn = detect_season(row)
    show_dir = os.path.join(dest, f"{title} ({year})" if year else title)
    sea_dir = os.path.join(show_dir, f"Season {sn:02d}")
    n = aired_count(row)
    if n <= 0:
        return None, "尚未开播"

    plot = (row.get("bgm_summary") or row.get("desc") or "").strip()
    plot = re.sub(r"<[^>]+>", "", plot)
    plot = re.sub(r"\(Source:[^)]*\)", "", plot).strip()
    info = (f"【点播条目·尚未下载】{row.get('weekday') or ''}放送 · "
            f"共{row.get('episodes') or '?'}集 · 已播{n}集 · "
            f"AniList评分{row.get('score') or '-'} · {row.get('studio') or ''}\n"
            f"播放任意一集即自动开始下载该集，完成后刷新即可观看。\n\n{plot}")

    if not apply:
        return show_dir, f"[dry] {title} → {n}集占位"

    os.makedirs(sea_dir, exist_ok=True)
    # 海报
    cov = os.path.join(show_dir, "poster.jpg")
    got_cover = fetch_cover(row.get("cover"), cov)
    # tvshow.nfo
    with open(os.path.join(show_dir, "tvshow.nfo"), "w", encoding="utf-8") as fh:
        fh.write('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<tvshow>\n'
                 f"  <title>{title}</title>\n"
                 f"  <originaltitle>{row.get('title_jp') or ''}</originaltitle>\n"
                 f"  <year>{year}</year>\n"
                 f"  <plot>{info}</plot>\n"
                 f"  <uniqueid type=\"anilist\" default=\"true\">{row.get('anilist_id')}</uniqueid>\n"
                 + (f"  <uniqueid type=\"mal\">{row['mal_id']}</uniqueid>\n" if row.get("mal_id") else "")
                 + f"  <rating>{(row.get('score') or 0) / 10}</rating>\n"
                 + "".join(f"  <genre>{g}</genre>\n" for g in (row.get("genres") or [])[:4])
                 + f"  <studio>{row.get('studio') or ''}</studio>\n"
                 "  <status>Continuing</status>\n</tvshow>\n")

    # 占位视频（每集一个，共用同一张卡以省空间）
    png = os.path.join(tmp, f"vod_card_{row.get('anilist_id')}.png")
    card(png, title,
         f"{row.get('weekday') or ''}放送 · 共{row.get('episodes') or '?'}集 · 已播{n}集 · 评分{row.get('score') or '-'}",
         "▶ 播放本集 = 提交点播，自动开始下载")
    src_mp4 = os.path.join(tmp, f"vod_ph_{row.get('anilist_id')}.mp4")
    if not make_mp4(png, src_mp4):
        return show_dir, "❌ 占位视频生成失败"

    data = open(src_mp4, "rb").read()
    made = 0
    for ep in range(1, n + 1):
        base = f"{title} - S{sn:02d}E{ep:02d}"
        mp4 = os.path.join(sea_dir, base + ".mp4")
        with open(mp4, "wb") as fh:
            fh.write(data)
        with open(os.path.join(sea_dir, base + ".nfo"), "w", encoding="utf-8") as fh:
            fh.write('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                     "<episodedetails>\n"
                     f"  <title>第{ep}集（点播后下载）</title>\n"
                     f"  <season>{sn}</season>\n  <episode>{ep}</episode>\n"
                     "  <plot>本集尚未下载。播放即提交点播请求，"
                     "系统会自动搜索并下载，完成后刷新媒体库即可观看。</plot>\n"
                     "</episodedetails>\n")
        made += 1
    return show_dir, f"✅ {title} {made}集占位 ({len(data)//1024}KB/集) 海报{'✓' if got_cover else '✗'}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season-json")
    ap.add_argument("--pick", help="只建标题含该关键词的")
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--dest", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--state", default=os.path.expanduser("~/.hermes/state/vod_requests.json"))
    a = ap.parse_args()

    rows = json.load(open(a.season_json, encoding="utf-8"))
    if a.pick:
        rows = [r for r in rows if a.pick in str(r.get("title_cn"))
                or a.pick in str(r.get("title_jp"))
                or a.pick.lower() in str(r.get("title_romaji", "")).lower()]
    else:
        rows = [r for r in rows if str(r.get("status")) == "RELEASING"]
        rows.sort(key=lambda r: -(r.get("score") or 0))
        rows = rows[:a.limit]

    os.makedirs(a.dest, exist_ok=True)
    state = {}
    if os.path.exists(a.state):
        state = json.load(open(a.state, encoding="utf-8"))
    for r in rows:
        d, msg = build_one(r, a.dest, a.apply)
        print(" ", msg)
        if a.apply and d:
            state[os.path.basename(d)] = {
                "anilist_id": r.get("anilist_id"), "mal_id": r.get("mal_id"),
                "title_cn": r.get("title_cn"), "title_jp": r.get("title_jp"),
                "title_romaji": r.get("title_romaji"),
                "episodes": r.get("episodes"), "dir": d, "requested": [],
            }
    if a.apply:
        os.makedirs(os.path.dirname(a.state), exist_ok=True)
        with open(a.state, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=1)
        print("\n点播映射表:", a.state, f"({len(state)}部)")


if __name__ == "__main__":
    main()