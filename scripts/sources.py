#!/usr/bin/env python3
"""Multi-source gathering with graceful degradation.

Queries every ENABLED source, collects candidates, and ranks them with quality.py.
An unavailable/expired source is logged and skipped — it never blocks the rest.

Adapters return candidate dicts (see quality.py). The bilibili/nyaa adapters here
are thin helpers built on yt-dlp / curl; extend them as needed. Emby is fully
implemented in emby_client.py.
"""
import json, re, subprocess, urllib.parse, urllib.request, ssl
from emby_client import from_config as emby_from_config
import quality

_CTX = ssl.create_default_context()
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"


def _curl(url, timeout=25, headers=None, data=None):
    cmd = ["curl", "-s", "-m", str(timeout), "-A", _UA]
    for k, v in (headers or {}).items():
        cmd += ["-H", f"{k}: {v}"]
    if data is not None:
        cmd += ["-X", "POST", "-d", data]
    cmd.append(url)
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 5).stdout
    except Exception:
        return ""


# -- Emby -------------------------------------------------------------------
def gather_emby(cfg, term, log):
    emby_cfg = (cfg.get("sources") or {}).get("emby") or {}
    if not emby_cfg.get("enabled", True):
        return []
    c = emby_from_config(cfg)
    if not c.available():
        log(f"emby skipped: {c.disabled_reason}"); return []
    if not c.authenticate():
        log(f"emby skipped: {c.disabled_reason}"); return []
    out = []
    for it in c.search(term):
        for mi in c.media_info(it):
            out.append({"source": "emby", "title": it.get("Name"),
                        "year": it.get("ProductionYear"), "item_id": it.get("Id"),
                        "type": it.get("Type"),
                        "width": mi.get("width"), "height": mi.get("height"),
                        "codec": mi.get("codec"), "bit_depth": mi.get("bit_depth"),
                        "bitrate_kbps": (mi.get("video_bitrate") or 0) / 1000,
                        "hdr": mi.get("hdr"), "container": mi.get("container"),
                        "size_bytes": mi.get("size"), "chinese_subs": None})
    log(f"emby: {len(out)} candidates")
    return out


# -- nyaa -------------------------------------------------------------------
def gather_nyaa(cfg, term, log, category="anime"):
    ny = (cfg.get("sources") or {}).get("nyaa") or {}
    if not ny.get("enabled", True):
        return []
    base = ny.get("base", "https://nyaa.si")
    cat = (ny.get("categories") or {}).get(category, "1_0")
    q = urllib.parse.quote(term)
    html = _curl(f"{base}/?f=0&c={cat}&q={q}")
    if not html:
        log("nyaa: empty/unreachable"); return []
    out = []
    # list page rows: title (/view/<id>), size, seeders
    for m in re.finditer(r'href="/view/(\d+)[^"]*"[^>]*>([^<]+)</a>.*?'
                         r'(\d+(?:\.\d+)?\s*(?:GiB|MiB|TiB)).*?'
                         r'<td[^>]*>(\d+)</td>\s*<td[^>]*>(\d+)</td>', html, re.S):
        vid, title, size, seed, leech = m.groups()
        out.append({"source": "nyaa", "title": title.strip(), "url": f"{base}/view/{vid}",
                    "size": size.strip(), "seeders": int(seed),
                    "resolution": _guess_res(title), "bit_depth": 10 if "10bit" in title.lower() or "ma10p" in title.lower() else 8,
                    "group": _guess_group(title)})
    log(f"nyaa: {len(out)} candidates")
    return out


def _guess_res(title):
    m = re.search(r"(2160|1080|720|480)[pP]", title)
    return {"2160": "3840x2160", "1080": "1920x1080", "720": "1280x720", "480": "854x480"}.get(m.group(1), "") if m else ""


def _guess_group(title):
    m = re.match(r"\[([^\]]+)\]", title)
    return m.group(1) if m else ""


# -- bilibili ---------------------------------------------------------------
def gather_bilibili(cfg, term, log):
    bi = (cfg.get("sources") or {}).get("bilibili") or {}
    if not bi.get("enabled", True):
        return []
    kw = urllib.parse.quote(term)
    url = ("https://api.bilibili.com/x/web-interface/wbi/search/type"
           f"?search_type=video&keyword={kw}&page=1")
    txt = _curl(url, headers={"Referer": f"https://search.bilibili.com/all?keyword={kw}",
                              "Accept": "application/json, text/plain, */*",
                              "Cookie": "buvid3=aaaa1111-bbbb-2222-cccc-3333dddd4444"})
    try:
        d = json.loads(txt)
    except Exception:
        log("bilibili: anti-crawl/empty"); return []
    out = []
    for r in (d.get("data") or {}).get("result", []) or []:
        title = re.sub(r"<[^>]+>", "", r.get("title", ""))
        out.append({"source": "bilibili", "title": title, "bvid": r.get("bvid"),
                    "url": f"https://www.bilibili.com/video/{r.get('bvid')}",
                    "author": r.get("author"), "duration": r.get("duration"),
                    "resolution": "", "chinese_subs": None})
    log(f"bilibili: {len(out)} candidates (run yt-dlp -F on chosen BV for real formats)")
    return out


# -- orchestrator -----------------------------------------------------------
def gather_all(cfg, term, is_anime=False, verbose=True):
    logs = []
    log = lambda m: (logs.append(m), print("[sources]", m) if verbose else None)
    cands = []
    for fn in (gather_emby, gather_nyaa, gather_bilibili):
        try:
            cands += fn(cfg, term, log)
        except Exception as e:
            log(f"{fn.__name__} failed (skipped): {e}")
    prefs = cfg.get("quality") or {}
    ranked = quality.pick_best(cands, prefs, is_anime)
    return ranked, logs


if __name__ == "__main__":
    import sys
    cfg_path = sys.argv[1] if len(sys.argv) > 1 else "config.yaml"
    term = sys.argv[2] if len(sys.argv) > 2 else "山田"
    try:
        import yaml
        cfg = yaml.safe_load(open(cfg_path))
    except Exception:
        cfg = json.load(open(cfg_path))
    ranked, logs = gather_all(cfg, term, is_anime=True)
    print("\n=== ranked ===")
    for sc, c, why in ranked[:10]:
        print(round(sc, 1), c.get("source"), c.get("title"), c.get("resolution"),
              c.get("bit_depth"), ",".join(why))