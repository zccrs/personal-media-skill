#!/usr/bin/env python3
"""新番点播触发器：检测 Jellyfin 里播放占位条目 → 自动搜索下载 → 替换为真实文件。

无需任何插件：轮询 /Sessions 的 NowPlayingItem 即可拿到"谁在播哪一集"。

用法:
  python vod_watcher.py watch      # 单次轮询（给 cron 每分钟跑）
  python vod_watcher.py fulfill    # 把已下完的集整理进动漫库并撤掉占位
  python vod_watcher.py status     # 看点播请求与进度
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jellyfin_client import Jellyfin  # noqa: E402

STATE = os.path.expanduser("~/.hermes/state/vod_requests.json")
QUEUE = os.path.expanduser("~/.hermes/state/vod_downloads.json")
STAGE = os.path.expanduser("~/.hermes/workspace/video_library_reorg/staging/vod")
VOD_MARK = "新番点播"
PROXY = os.environ.get("LZC_PROXY", "http://169.254.107.18:8080/proxy/1")
BEARER = os.environ.get("LZC_PROXY_BEARER", "")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
# 已知干净的发布组（无广告水印）；命中即加分
GOOD_GROUPS = ["Erai-raws", "SubsPlease", "DKB", "Feibanyama", "ToonsHub",
               "ANi", "LoliHouse", "Sakura", "Nekomoe", "DBD-Raws", "U3-Web"]


def load(p, d):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return d


def save(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)


def nyaa(query):
    u = ("https://nyaa.si/?page=rss&c=1_2&f=0&q=" +
         urllib.parse.quote(query))
    cmd = ["curl", "-s", "-m", "50", "-A", UA]
    if BEARER:
        cmd += ["-H", "Proxy-Authorization: Bearer " + BEARER]
    cmd.append(PROXY + "/" + u)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=80)
    out = []
    for it in re.findall(r"<item>(.*?)</item>", r.stdout, re.S):
        def g(tag):
            m = re.search(rf"<{tag}>(.*?)</{tag}>", it, re.S)
            return m.group(1).strip() if m else ""
        title = g("title").replace("&amp;", "&").replace("&#39;", "'")
        link = g("link") or g("guid")
        magnet = re.search(r'href="(magnet:[^"]+)"', it)
        ih = g("nyaa:infoHash")
        mag = (magnet.group(1).replace("&amp;", "&") if magnet else "")
        if not mag and ih:
            mag = ("magnet:?xt=urn:btih:" + ih +
                   "&dn=" + urllib.parse.quote(title) +
                   "&tr=" + urllib.parse.quote("udp://tracker.opentrackr.org:1337/announce") +
                   "&tr=" + urllib.parse.quote("udp://open.demonii.com:1337/announce"))
        out.append({
            "title": title,
            "torrent": link,
            "magnet": mag,
            "size": g("nyaa:size"),
            "seeders": int(g("nyaa:seeders") or 0),
            "hash": ih,
        })
    return out


def score(t, want_ep, season):
    """按用户口径择优：干净4K > 10bit > 中字 > 可信组 > 分辨率 > 做种。"""
    s = 0
    tl = t.lower()
    # 必须是该集（SxxExx 或 " - NN " 形式）
    pats = [rf"s0?{season}e0?{want_ep}\b", rf"season\s*{season}\s*-\s*0?{want_ep}\b",
            rf"-\s*0?{want_ep}\s*[\[\(v]", rf"\b0?{want_ep}\s*\["]
    if not any(re.search(p, tl) for p in pats):
        return -1
    if re.search(r"\b(batch|complete|全集|合集)\b", tl):
        return -1
    if any(g.lower() in tl for g in GOOD_GROUPS):
        s += 40
    if re.search(r"2160p|\b4k\b", tl):
        s += 55
    elif "1080p" in tl:
        s += 30
    elif "720p" in tl:
        s += 8
    if re.search(r"10\s*bit|10bit|hi10|ma10p", tl):
        s += 22
    if re.search(r"hevc|x265|h\.?265", tl):
        s += 8
    if re.search(r"chs|chi\b|简体|简日|中字|multisub|multi-sub", tl):
        s += 18
    if re.search(r"bilibili|b-global|baha", tl):
        s += 10          # B站/巴哈源通常有对应弹幕可配
    if re.search(r"水印|广告|hardsub.*ads|watermark", tl):
        s -= 100
    return s


def pick(cands, ep, season):
    ok = [(score(c["title"], ep, season), c) for c in cands]
    ok = [(s, c) for s, c in ok if s >= 0 and c["seeders"] > 0]
    if not ok:
        return None
    ok.sort(key=lambda x: (-x[0], -x[1]["seeders"]))
    return ok[0][1]


def search_queries(meta, ep):
    """多关键词兜底：日文罗马字 / 英文 / 中文。"""
    r = str(meta.get("title_romaji") or "")
    r = re.sub(r"\s*(Season|第)\s*\d+.*$", "", r, flags=re.I).strip()
    r = re.sub(r"\s*\d+(nd|rd|th|st)\s+Season.*$", "", r, flags=re.I).strip()
    en = str(meta.get("title_cn") or "")
    qs = [f"{r} S02E{ep:02d}", f"{r} {ep:02d}", f"{r} - {ep:02d}", r]
    if en and en != r:
        qs.append(f"{en} {ep:02d}")
    seen, out = set(), []
    for q in qs:
        q = q.strip()
        if q and q.lower() not in seen:
            seen.add(q.lower())
            out.append(q)
    return out


def start_download(meta, ep, cand):
    os.makedirs(STAGE, exist_ok=True)
    key = f"{meta.get('anilist_id')}_{ep}"
    d = os.path.join(STAGE, key)
    os.makedirs(d, exist_ok=True)
    log = os.path.join(d, "aria2.log")
    src = cand["torrent"]
    if src and src.startswith("http"):
        tp = os.path.join(d, "ep.torrent")
        cmd = ["curl", "-sL", "-m", "60", "-A", UA]
        if BEARER:
            cmd += ["-H", "Proxy-Authorization: Bearer " + BEARER]
        cmd += ["-o", tp, PROXY + "/" + src]
        subprocess.run(cmd, capture_output=True, timeout=90)
        if os.path.exists(tp) and os.path.getsize(tp) > 500:
            src = tp
        else:
            src = cand["magnet"]
    else:
        src = cand["magnet"]
    if not src:
        return None
    # 默认走网盘离线（服务端拉取）：冷种本地 aria2 可能只有 20KiB/s、ETA 数百小时，
    # 同一个种子 115 离线实测几分钟 100%。夸克官方 CLI 无离线命令，故离线落 115。
    import offline115
    r = offline115.submit(src)
    if not r.get("ok"):
        print("⚠️ 离线提交失败:", r.get("err") or r.get("resp"))
        return None
    return {"channel": "offline115", "hash": r.get("hash"), "cid": r.get("cid"),
            "dir": d, "log": log, "title": cand["title"],
            "size": cand["size"], "seeders": cand["seeders"], "ep": ep,
            "started": time.strftime("%F %T")}


def watch():
    j = Jellyfin()
    j.login()
    c, sessions = j._req("GET", "/Sessions")
    if c != 200:
        # 触发器不是健康监控：Jellyfin 暂时不可用（升级/重启中）时静默，
        # 否则每分钟一条 503 会把通知刷爆。
        return
    state = load(STATE, {})
    queue = load(QUEUE, {})
    hits = []
    for s in sessions or []:
        np = s.get("NowPlayingItem") or {}
        path = str(np.get("Path") or "")
        if VOD_MARK not in path:
            continue
        m = re.search(r"S(\d\d)E(\d\d)", os.path.basename(path))
        if not m:
            continue
        season, ep = int(m.group(1)), int(m.group(2))
        # 找出是哪部（路径里 新番点播/<剧名 (年)>/Season xx/...）
        parts = path.split("/")
        try:
            show_folder = parts[parts.index(VOD_MARK) + 1]
        except ValueError:
            continue
        meta = state.get(show_folder)
        if not meta:
            for k, v in state.items():
                if k.split(" (")[0] in show_folder:
                    meta = v
                    break
        if not meta:
            continue
        key = f"{meta.get('anilist_id')}_{ep}"
        if key in queue:
            continue
        hits.append((meta, ep, season, key, s.get("UserName")))
    for meta, ep, season, key, user in hits:
        cands = []
        for q in search_queries(meta, ep):
            cands = nyaa(q)
            best = pick(cands, ep, season)
            if best:
                break
        if not best:
            print(f"⚠️ {meta.get('title_cn')} E{ep:02d}：nyaa 无可用源（{user} 点播）")
            queue[key] = {"ep": ep, "meta": meta, "error": "no_source",
                          "at": time.strftime("%F %T")}
            save(QUEUE, queue)
            continue
        info = start_download(meta, ep, best)
        if info:
            info["meta"] = meta
            queue[key] = info
            save(QUEUE, queue)
            print(f"📥 {user} 点播《{meta.get('title_cn')}》E{ep:02d} → 已开始下载\n"
                  f"   {best['title'][:88]}\n"
                  f"   {best['size']} · {best['seeders']}做种")
        else:
            print(f"⚠️ {meta.get('title_cn')} E{ep:02d} 下载启动失败")
    if not hits and not sessions:
        return


def status():
    q = load(QUEUE, {})
    if not q:
        print("暂无人点播")
        return
    for k, v in q.items():
        m = v.get("meta") or {}
        if v.get("error"):
            print(f"  ❌ {m.get('title_cn')} E{v.get('ep')}: {v['error']}")
            continue
        if v.get("channel") == "offline115":
            # 离线：进度只认服务端 percentDone + pick_code，本地没有文件
            import offline115
            h = v.get("hash")
            t = offline115.find(h)
            st = ("服务端查不到任务" if t is None else
                  ("已下完" if offline115.done(h) else f"离线中 {t.get('percentDone')}%"))
            print(f"  {m.get('title_cn')} E{v.get('ep'):02d} [{st}] {v.get('size')} "
                  f"{v.get('seeders')}做种 hash={str(h)[:12]}")
            continue
        alive = False
        try:
            os.kill(int(v.get("pid", 0)), 0)
            alive = True
        except Exception:
            pass
        vids = []
        for root, _, fs in os.walk(v.get("dir", "")):
            vids += [f for f in fs if f.lower().endswith((".mkv", ".mp4"))]
        ctl = any(f.endswith(".aria2") for _, _, fs in os.walk(v.get("dir", ""))
                  for f in fs)
        st = "下载中" if alive and ctl else ("已下完" if vids and not ctl else "未完成")
        print(f"  {m.get('title_cn')} E{v.get('ep'):02d} [{st}] {v.get('size')} "
              f"{v.get('seeders')}做种 pid={v.get('pid')}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "watch"
    {"watch": watch, "status": status}.get(cmd, watch)()