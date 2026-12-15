#!/usr/bin/env python3
"""按季度铺全部新番到 Jellyfin（.strm 方案，无需任何视频文件）。

实测结论（2026-12-14）：Jellyfin 仅凭 64 字节 .strm 就能建出正常剧集+分集，
MediaSources.Protocol='Http'，播放时会跟随 302 —— 这正是小雅 alist 的机制。
所以不再需要占位卡 mp4。

.strm 内容是懒猫 WebDAV 的 HTTP 直链（实测 SupportsDirectPlay=True）：
  http://169.254.107.18:8080/dav/1/.remotefs/115-115-cloud-drive/<媒体根>/视频/<路径>.mkv
文件下载到位后即可播；凭据从环境变量 DAV_USER / DAV_PW 读，不写死。
（旧方案「strm 拼网盘文件路径」已实测不可播：Jellyfin 报
 Ignoring invalid or non-remote .strm path，DirectPlay=False。）

用法:
  python vod_strm.py --year 2026 --season 秋 --apply
  python vod_strm.py --year 2026 --season 秋 --limit 5 --apply
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

STATE = os.path.expanduser("~/.hermes/state/vod_strm.json")
WORK = os.path.expanduser("~/.hermes/workspace/video_library_reorg")
# ★ strm 目标：懒猫 WebDAV 的 HTTP 直链（实测可播）。
# 🔴 Jellyfin 的 strm 只认远程 URL：写本地/网盘文件路径会被
#    「Ignoring invalid or non-remote .strm path」忽略，DirectPlay=False 不可播。
# 实测可用形式（PlaybackInfo 返回 SupportsDirectPlay=True / DirectStream=True）：
#   http://169.254.107.18:8080/dav/1/.remotefs/115-115-cloud-drive/<媒体根>/视频/<路径>.mkv
# 路径按段 URL 编码（quote，保留 /）。凭据只从环境变量读，绝不写死在代码里。
DAV_BASE = os.environ.get("VOD_DAV_BASE", "http://169.254.107.18:8080/dav/1")
DAV_ROOT = os.environ.get(
    "VOD_DAV_ROOT", "/.remotefs/115-115-cloud-drive/<媒体根>/视频/动漫")
DAV_USER = os.environ.get("DAV_USER", "")
DAV_PW = os.environ.get("DAV_PW", "")  # 为空则拼不带凭据的直链


def dav_url(rel_path):
    """把 DAV_ROOT 下的相对路径拼成 WebDAV HTTP 直链，路径按段 URL 编码。"""
    full = DAV_ROOT.rstrip("/") + "/" + rel_path.lstrip("/")
    encoded = urllib.parse.quote(full, safe="/")
    auth = ""
    if DAV_PW:
        auth = (urllib.parse.quote(DAV_USER, safe="") + ":"
                + urllib.parse.quote(DAV_PW, safe="") + "@")
    scheme, rest = DAV_BASE.split("://", 1)
    return f"{scheme}://{auth}{rest.rstrip('/')}{encoded}"


def load(p, d):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return d


def save(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)


def norm(s):
    s = re.sub(r"第\s*[一二三四五六七八九十\d]+\s*[季期].*", "", str(s))
    s = re.sub(r"Season\s*\d+.*", "", s, flags=re.I)
    s = re.sub(r"\s*(第[一二三四五六七八九十\d]+部分|Part\s*\d+|Cour\s*\d+).*", "",
               s, flags=re.I)
    return re.sub(r"[\s·・:：!！?？\-—_/]+", "", s).lower()


def detect_season(row):
    # 蜜柑行用 name_cn，AniList 行用 title_*；漏了 name_cn 会把「第二季」判成 S01
    for k in ("title_cn", "title_jp", "title_romaji", "name_cn", "display"):
        v = str(row.get(k) or "")
        m = re.search(r"第\s*([一二三四五六七八九十\d]+)\s*[季期]", v)
        if m:
            z = m.group(1)
            zh = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
                  "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
            return zh.get(z) or (int(z) if z.isdigit() else 1)
        m = re.search(r"(?:Season\s*|S)(\d+)", v, re.I)
        if m:
            return int(m.group(1))
        m = re.search(r"(\d+)(?:nd|rd|th|st)\s+Season", v, re.I)
        if m:
            return int(m.group(1))
    return 1


def safe(s):
    return re.sub(r'[\\/:*?"<>|]', " ", str(s)).strip()


def xml_esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def clean_desc(s):
    s = re.sub(r"<[^>]+>", "", str(s or ""))
    return re.sub(r"\s+", " ", s).strip()


def merge(al_rows, mk_rows, aliases):
    """AniList（元数据全）为主，蜜柑（中文名+番组ID）补充。"""
    mk_by_norm = {}
    for m in mk_rows:
        mk_by_norm.setdefault(norm(m["name_cn"]), m)
    out = []
    for a in al_rows:
        names = [a.get("title_cn"), a.get("title_romaji"), a.get("title_jp")]
        names += [aliases.get(n) for n in list(names) if n in aliases]
        hit = None
        for n in names:
            if not n:
                continue
            nn = norm(n)
            if nn in mk_by_norm:
                hit = mk_by_norm[nn]
                break
            for k, v in mk_by_norm.items():
                if len(nn) > 2 and (k in nn or nn in k):
                    hit = v
                    break
            if hit:
                break
        # 展示名：优先蜜柑中文名（用户看中文），否则 AniList 中文/罗马字
        disp = (hit or {}).get("name_cn") or a.get("title_cn") or a.get("title_romaji")
        # 季号交给 Season NN 目录承载，标题里不再重复「第二季 / Season 2」
        disp = re.sub(r"\s*第\s*[一二三四五六七八九十\d]+\s*[季期]\s*$", "", str(disp))
        disp = re.sub(r"\s*Season\s*\d+\s*$", "", disp, flags=re.I).strip()
        r = dict(a)
        r["display"] = safe(disp)
        r["mikan_id"] = (hit or {}).get("mikan_id")
        r["mikan_name"] = (hit or {}).get("name_cn")
        r["season_num"] = detect_season(a) if not hit else detect_season(hit)
        out.append(r)
    # 蜜柑有、AniList 没有的（长篇/国产等）也要展示
    al_norms = {norm(r["display"]) for r in out}
    for m in mk_rows:
        if norm(m["name_cn"]) not in al_norms:
            d = re.sub(r"\s*第\s*[一二三四五六七八九十\d]+\s*[季期]\s*$", "", m["name_cn"])
            d = re.sub(r"\s*Season\s*\d+\s*$", "", d, flags=re.I).strip()
            out.append({"display": safe(d), "title_cn": m["name_cn"],
                        "mikan_id": m["mikan_id"], "mikan_name": m["name_cn"],
                        "season_num": detect_season(m), "episodes": None,
                        "cover": m.get("cover"), "start": {"year": m.get("year")},
                        "desc": "", "genres": [], "score": None,
                        "anilist_id": None, "status": None})
    return out


def build_one(r, dest, apply=False):
    title = r["display"]
    year = (r.get("start") or {}).get("year") or ""
    sn = int(r.get("season_num") or 1)
    total = r.get("episodes")
    # 长篇/未公布集数：先建 1 集占位，等接上 RSS 再按实际补
    n = int(total) if total and 1 <= int(total) <= 100 else 1
    folder = f"{title} ({year})" if year else title
    show_dir = os.path.join(dest, folder)
    sea_dir = os.path.join(show_dir, f"Season {sn:02d}")
    if not apply:
        return {"folder": folder, "eps": n, "season": sn,
                "mikan_id": r.get("mikan_id")}
    os.makedirs(sea_dir, exist_ok=True)
    plot = clean_desc(r.get("desc") or r.get("bgm_summary") or "")
    genres = "".join(f"  <genre>{xml_esc(g)}</genre>\n"
                     for g in (r.get("genres") or []))
    score = r.get("score")
    rating = f"  <rating>{round(float(score)/10, 1)}</rating>\n" if score else ""
    aid = r.get("anilist_id")
    nfo = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<tvshow>\n'
           f"  <title>{xml_esc(title)}</title>\n"
           f"  <originaltitle>{xml_esc(r.get('title_jp') or title)}</originaltitle>\n"
           f"  <plot>{xml_esc(plot)}</plot>\n"
           f"  <year>{year}</year>\n"
           f"  <premiered>{year}-{(r.get('start') or {}).get('month') or 1:02d}-"
           f"{(r.get('start') or {}).get('day') or 1:02d}</premiered>\n"
           + rating + genres +
           f"  <studio>{xml_esc(r.get('studio') or '')}</studio>\n"
           f"  <status>{'Continuing' if r.get('status') == 'RELEASING' else 'Ended'}</status>\n"
           + (f'  <uniqueid type="anilist" default="true">{aid}</uniqueid>\n' if aid else "")
           + (f"  <tmdbid>{r['tmdb_id']}</tmdbid>\n" if r.get("tmdb_id") else "")
           + "</tvshow>\n")
    with open(os.path.join(show_dir, "tvshow.nfo"), "w", encoding="utf-8") as fh:
        fh.write(nfo)
    mid = r.get("mikan_id") or ""
    for ep in range(1, n + 1):
        base = f"{title} - S{sn:02d}E{ep:02d}"
        # 🔴 strm 内容必须是 WebDAV HTTP 直链（按段 URL 编码），不能拼文件路径
        url = dav_url("/".join([folder, f"Season {sn:02d}", base + ".mkv"]))
        with open(os.path.join(sea_dir, base + ".strm"), "w", encoding="utf-8") as fh:
            fh.write(url + "\n")
        with open(os.path.join(sea_dir, base + ".nfo"), "w", encoding="utf-8") as fh:
            fh.write('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                     "<episodedetails>\n"
                     f"  <title>第{ep}集</title>\n"
                     f"  <season>{sn}</season>\n  <episode>{ep}</episode>\n"
                     "</episodedetails>\n")
    # 海报
    cov = r.get("cover")
    pp = os.path.join(show_dir, "poster.jpg")
    if cov and not os.path.exists(pp):
        import mikan
        cmd = ["curl", "-sL", "-m", "60", "-A", mikan.UA, "-o", pp]
        if mikan.BEARER:
            cmd += ["-H", "Proxy-Authorization: Bearer " + mikan.BEARER]
        cmd.append(mikan.PROXY + "/" + cov)
        try:
            subprocess.run(cmd, capture_output=True, timeout=90)
        except Exception:
            pass
        if os.path.exists(pp) and os.path.getsize(pp) < 3000:
            os.remove(pp)
    return {"folder": folder, "eps": n, "season": sn, "mikan_id": mid}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", default="2026")
    ap.add_argument("--season", default="秋")
    ap.add_argument("--dest", required=True)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--no-poster", action="store_true")
    a = ap.parse_args()
    al = load(f"{WORK}/season_{a.year}fall.json", [])
    mk = load(f"{WORK}/mikan_{a.year}fall.json", [])
    aliases = {}
    try:
        import yaml
        c = yaml.safe_load(open(os.path.join(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))), "config.yaml"),
            encoding="utf-8")) or {}
        aliases = (c.get("vod") or {}).get("aliases") or {}
    except Exception:
        pass
    rows = merge(al, mk, aliases)
    if a.no_poster:
        for r in rows:
            r["cover"] = None
    if a.limit:
        rows = rows[:a.limit]
    # 全季重建：state 是「本次铺了哪些」的清单，必须从零开始。
    # 累积旧 key 会让改名/修季号后的旧目录残留成重复条目（实测 154→183）。
    st = {}
    ok = 0
    for i, r in enumerate(rows, 1):
        try:
            info = build_one(r, a.dest, a.apply)
            st[info["folder"]] = dict(info, anilist_id=r.get("anilist_id"),
                                      display=r["display"],
                                      year=(r.get("start") or {}).get("year"),
                                      total_eps=r.get("episodes"),
                                      status=r.get("status"))
            ok += 1
            if i % 10 == 0 or i == len(rows):
                save(STATE, st)
                print(f"[{i}/{len(rows)}] {info['folder']} "
                      f"S{info['season']:02d} {info['eps']}集 "
                      f"mikan={info['mikan_id']}", flush=True)
        except Exception as e:
            print(f"⚠️ {r['display']}: {e}", flush=True)
    save(STATE, st)
    print(f"{'已建' if a.apply else '预览'} {ok}/{len(rows)} 部 → {a.dest}")


if __name__ == "__main__":
    main()