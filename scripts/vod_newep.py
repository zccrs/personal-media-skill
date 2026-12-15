#!/usr/bin/env python3
"""追新集（网盘分享 → 点亮点播 strm，零下载）。

补上追番链条缺的一环：遍历【已登记追番】的作品 → 经 OpenList 免密分享列目录
发现网盘上的新集 → 自动把新集的 http strm 建进点播库 → 记账供 vod_notify 通知。

⭐ 只处理追番登记里的作品；绝不批量给占位卡补片源（占位是设计）。
⭐ 真视频判据：strm 内容以 http 开头。已是 http 的集不动（不折腾已点亮条目）。
⭐ 多版本择优取一版（vod_core.rank），与既有口径一致。

网络：容器无 IPv6，<OPENLIST_HOST> 直连必失败。
  - fs/list：path 在 JSON body，路径式代理 /proxy/1/<url> 可用。
  - /sd/ 直链验证：%XX 会被路径式代理改写 ⇒ 必须标准 CONNECT 代理 + Bearer。

用法:
  python vod_newep.py            # dry-run，只报告会发现/点亮什么
  python vod_newep.py --apply    # 真写 strm + 记账
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vod_core  # noqa: E402

APPLY = "--apply" in sys.argv
REG = "~/.hermes/state/vod_follow.json"
DL = "~/.hermes/state/vod_downloads.json"
VOD_ROOT = "<LIBRARY_ROOT>/新番点播"
RECY = "<SHARE_DIR>/回收站"
LOG = "~/.hermes/cache/scratch/vod_newep.log"
BASE = "https://<OPENLIST_HOST>"
PROXY = "http://<PROXY_HOST>:8080/proxy/1"
VIDEO_EXT = (".mkv", ".mp4", ".avi", ".mov", ".m2ts", ".ts")

BEARER = os.environ.get("LZC_PROXY_BEARER", "")
if not BEARER:
    try:
        for line in open("~/.hermes/state/lzc_proxy.env"):
            if line.startswith("LZC_PROXY_BEARER="):
                BEARER = line.strip().split("=", 1)[1]
    except Exception:
        pass

# 分享ID ↔ 挂载根（与 quality_audit.py 的 MOUNTS 同源）
SHARES = {}
try:
    import ast
    _qa = open("~/.hermes/cache/scratch/quality_audit.py",
               encoding="utf-8").read()
    _m = re.search(r"MOUNTS\s*=\s*(\{[^}]+\})", _qa)
    for sid, root in ast.literal_eval(_m.group(1)).items():
        SHARES["quark" if "QuarkUC" in root else "115"] = sid
except Exception as e:
    print("⚠️ 读不到 MOUNTS 映射:", e)


def log(m):
    line = f"{time.strftime('%H:%M:%S')} {m}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def load(p, d):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return d


def save(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def norm(s):
    s = re.sub(r"\s*\(\d{4}\)\s*(\{tmdb-\d+\})?\s*$", "", str(s))
    s = re.sub(r"第\s*[一二三四五六七八九十\d]+\s*[季期].*", "", s)
    s = re.sub(r"Season\s*\d+.*", "", s, flags=re.I)
    s = re.sub(r"\s*(第[一二三四五六七八九十\d]+部分|Part\s*\d+|Cour\s*\d+).*", "",
               s, flags=re.I)
    return re.sub(r"[\s·・:：!！?？\-—_/]+", "", s).lower()


def aliases():
    try:
        import yaml
        c = yaml.safe_load(open(os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "config.yaml"), encoding="utf-8")) or {}
        return (c.get("vod") or {}).get("aliases") or {}
    except Exception:
        return {}


_list_cache = {}


def fs_list(sid, path):
    """OpenList 免密分享列目录（path 在 body，路径式代理可用）。"""
    ck = (sid, path)
    if ck in _list_cache:
        return _list_cache[ck]
    body = json.dumps({"path": f"/@s/{sid}{path}", "page": 1,
                       "per_page": 0, "refresh": True})
    # 🔴 refresh 必须 True：OpenList 分享目录列表有服务端缓存，
    # 刚归位的新剧目录/新集用 refresh:false 看不到（实测踩过）
    out = []
    for attempt in range(3):
        r = subprocess.run(
            ["curl", "-s", "-m", "30", "-X", "POST",
             f"{PROXY}/{BASE}/api/fs/list",
             "-H", f"Proxy-Authorization: Bearer {BEARER}",
             "-H", "Content-Type: application/json", "-d", body],
            capture_output=True, text=True, timeout=40)
        try:
            d = json.loads(r.stdout)
            if d.get("code") == 200:
                out = (d.get("data") or {}).get("content") or []
                break
        except Exception:
            pass
        time.sleep(2 + attempt * 3)
    _list_cache[ck] = out
    return out


def sd_url(sid, rel):
    return f"{BASE}/sd/{sid}/{urllib.parse.quote(rel, safe='/')}"


def verify_url(url):
    """真去拉流：CONNECT 代理 + Range，206 + 视频魔数 + 全长>1MB 才算过。"""
    tmp = "~/.hermes/cache/scratch/newep_probe.bin"
    hdr = "~/.hermes/cache/scratch/newep_probe.hdr"
    r = subprocess.run(
        ["curl", "-s", "-m", "40", "-x", PROXY,
         "--proxy-header", f"Proxy-Authorization: Bearer {BEARER}",
         "-r", "0-32767", "-o", tmp, "-D", hdr,
         "-w", "%{http_code}", url],
        capture_output=True, text=True, timeout=50)
    code = (r.stdout or "").strip()
    if code != "206":
        return False, f"HTTP {code or '?'}"
    try:
        magic = open(tmp, "rb").read(12)
        total = 0
        for line in open(hdr, encoding="utf-8", errors="replace"):
            m = re.search(r"Content-Range:\s*bytes\s+\d+-\d+/(\d+)", line, re.I)
            if m:
                total = int(m.group(1))
        is_vid = magic.startswith(b"\x1a\x45\xdf\xa3") or b"ftyp" in magic
        if not is_vid:
            return False, "非视频魔数"
        if total <= 1024 * 1024:
            return False, f"全长仅{total}B"
        return True, f"206 全长{total // 1024 // 1024}MB"
    except Exception as e:
        return False, str(e)[:60]


def vod_dirs():
    """点播库全部作品目录：{norm名: [(季度, 作品目录, {季号: Season目录})]}"""
    out = {}
    for q in sorted(os.listdir(VOD_ROOT)):
        qd = os.path.join(VOD_ROOT, q)
        if not os.path.isdir(qd):
            continue
        for show in sorted(os.listdir(qd)):
            sd = os.path.join(qd, show)
            if not os.path.isdir(sd):
                continue
            seasons = {}
            for sub in os.listdir(sd):
                m = re.fullmatch(r"Season\s*(\d+)", sub)
                if m and os.path.isdir(os.path.join(sd, sub)):
                    seasons[int(m.group(1))] = os.path.join(sd, sub)
            base = re.sub(r"\s*\(\d{4}\)$", "", show)
            out.setdefault(norm(base), []).append((q, sd, seasons, base))
    return out


def match_vod(rec, dirs, alias):
    names = {norm(rec.get("name") or "")}
    for k, v in alias.items():
        if norm(k) in names:
            names.add(norm(v))
    sn = int(rec.get("season") or 1)
    cands = []
    for n in names:
        for q, sd, seasons, base in dirs.get(n, []):
            if sn in seasons:
                cands.append((q, sd, seasons, base))
    if not cands:
        return None
    # 多候选时用已有 http strm 里的 tmdb 核对
    tm = str(rec.get("tmdb_id") or "")
    if tm and len(cands) > 1:
        for c in cands:
            sea = c[2][sn]
            for f in os.listdir(sea):
                if f.endswith(".strm"):
                    t = open(os.path.join(sea, f), encoding="utf-8",
                             errors="replace").read(500)
                    if t.startswith("http") and f"tmdb-{tm}" in urllib.parse.unquote(t):
                        return c
    return sorted(cands, key=lambda c: c[0])[-1]


def share_show_dirs(rec, alias):
    """在两个分享的 /视频/动漫 下找该作品的目录（tmdb 标签或名字匹配）。"""
    names = {norm(rec.get("name") or "")}
    for k, v in alias.items():
        if norm(k) in names:
            names.add(norm(v))
    tm = str(rec.get("tmdb_id") or "")
    hits = []
    for which, sid in SHARES.items():
        for it in fs_list(sid, "/视频/动漫"):
            if not it["is_dir"]:
                continue
            n = it["name"]
            if (tm and f"{{tmdb-{tm}}}" in n) or norm(n) in names:
                hits.append((which, sid, n))
    return hits


def main():
    reg = load(REG, {})
    dl = load(DL, {})
    alias = aliases()
    dirs = vod_dirs()
    batch = time.strftime("%Y%m%d_%H%M%S")
    total_new = 0
    changed_quarters = set()
    for key, rec in reg.items():
        sn = int(rec.get("season") or 1)
        hit = match_vod(rec, dirs, alias)
        if not hit:
            log(f"⚠️ 《{rec.get('name')}》S{sn:02d} 在点播库找不到对应目录，跳过")
            continue
        q, show_dir, seasons, base = hit
        sea_dir = seasons[sn]
        shows = share_show_dirs(rec, alias)
        if not shows:
            log(f"ℹ️ 《{rec.get('name')}》S{sn:02d} 网盘分享里暂无目录（等离线归位后再点亮）")
            continue
        # 收集分享侧该季全部真视频，按集归组
        by_ep = {}
        for which, sid, folder in shows:
            entries = fs_list(sid, f"/视频/动漫/{folder}")
            sea_name = next((e["name"] for e in entries
                             if e["is_dir"] and
                             re.fullmatch(rf"Season\s*0?{sn}", e["name"])), None)
            files = (fs_list(sid, f"/视频/动漫/{folder}/{sea_name}")
                     if sea_name else entries)
            rel_base = f"视频/动漫/{folder}" + (f"/{sea_name}" if sea_name else "")
            for e in files:
                if e["is_dir"] or not e["name"].lower().endswith(VIDEO_EXT):
                    continue
                if int(e.get("size") or 0) < 1024 * 1024:
                    continue  # 小于1MB不是正片
                m = re.search(r"S(\d+)E(\d+)", e["name"])
                if not m or int(m.group(1)) != sn:
                    continue
                ep = int(m.group(2))
                c = vod_core.parse(e["name"], size=str(e["size"]),
                                   source=f"share_{which}")
                c["rel"] = f"{rel_base}/{e['name']}"
                c["sid"] = sid
                c["which"] = which
                by_ep.setdefault(ep, []).append(c)
        if not by_ep:
            log(f"ℹ️ 《{rec.get('name')}》S{sn:02d} 分享目录里没有真视频")
            continue
        new_eps = []
        try:
            local_files = os.listdir(sea_dir)
        except Exception:
            local_files = []
        for ep in sorted(by_ep):
            # 🔴 按 SxxExx 模式匹配本地文件，不能按「文件夹名 - SxxExx」拼：
            # 各目录命名风格不一（青之箱2024 本地叫 Ao no Hako - S01E01.strm）
            ep_pat = re.compile(rf"S{sn:02d}E{ep:02d}\.", re.I)
            existing = [f for f in local_files if ep_pat.search(f)]
            strms = [f for f in existing if f.endswith(".strm")]
            lit = any(
                open(os.path.join(sea_dir, f), encoding="utf-8",
                     errors="replace").read(500).strip().startswith("http")
                for f in strms)
            if lit:
                continue  # 已点亮，不动
            ranked = vod_core.rank(by_ep[ep], is_anime=True)
            if not ranked:
                continue
            best = ranked[0][1]
            url = sd_url(best["sid"], best["rel"])
            # 沿用已有 strm 文件名，避免同一集出现两个条目
            target = (os.path.join(sea_dir, strms[0]) if strms else
                      os.path.join(sea_dir, f"{base} - S{sn:02d}E{ep:02d}.strm"))
            new_eps.append((ep, best, url, target, existing))
        if not new_eps:
            log(f"✓ 《{rec.get('name')}》S{sn:02d} 分享{len(by_ep)}集均已点亮，无新集")
            continue
        log(f"🆕 《{rec.get('name')}》S{sn:02d} 发现新集 {len(new_eps)}: "
            f"{[e[0] for e in new_eps]}")
        for ep, best, url, strm, existing in new_eps:
            if not APPLY:
                log(f"   [dry] E{ep:02d} ← {best['rel'].split('/')[-1]}")
                continue
            # 占位 mp4 卡移回收站（不删除），保留相对路径
            for f in existing:
                ph = os.path.join(sea_dir, f)
                if (f.lower().endswith((".mp4", ".mkv"))
                        and os.path.getsize(ph) < 100 * 1024):
                    dest = os.path.join(RECY, f"vod_newep_{batch}",
                                        q, os.path.basename(show_dir),
                                        f"Season {sn:02d}", f)
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    shutil.move(ph, dest)
            with open(strm, "w", encoding="utf-8") as f:
                f.write(url + "\n")
            stem = os.path.splitext(os.path.basename(strm))[0]
            nfo = os.path.join(sea_dir, stem + ".nfo")
            if not os.path.exists(nfo):
                with open(nfo, "w", encoding="utf-8") as f:
                    f.write('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                            "<episodedetails>\n"
                            f"  <title>第{ep}集</title>\n"
                            f"  <season>{sn}</season>\n  <episode>{ep}</episode>\n"
                            "</episodedetails>\n")
            ok, why = verify_url(url)
            lk = f"share_{rec.get('tmdb_id') or norm(rec.get('name'))}_{sn}_{ep}"
            dl[lk] = {"channel": "share_strm", "show": rec.get("name"),
                      "reg_key": key, "season": sn, "ep": ep,
                      "size": best.get("size"), "size_gb":
                      round(vod_core.size_bytes(best.get("size")) / 1024**3, 2),
                      "netdisk": best["rel"], "strm": strm,
                      "archived": time.strftime("%F %T"),
                      "verify": "206" if ok else why}
            d = set(rec.get("downloaded") or [])
            d.add(ep)
            rec["downloaded"] = sorted(d)
            total_new += 1
            changed_quarters.add(q)
            log(f"   ✅ E{ep:02d} strm 已建 [{why}] {best['rel'].split('/')[-1]}")
    if APPLY:
        save(DL, dl)
        save(REG, reg)
        if changed_quarters:
            # 点播库按季度分库（库名=季度名），告诉 tick 该定向刷哪些库
            cp = "~/.hermes/state/vod_newep_changed.json"
            old = set(load(cp, {}).get("quarters", []))
            save(cp, {"quarters": sorted(old | changed_quarters),
                      "ts": time.strftime("%F %T")})
    log(f"{'点亮' if APPLY else '将点亮'}新集 {total_new} 条"
        + ("" if APPLY else "（dry-run，加 --apply 落地）"))


if __name__ == "__main__":
    main()