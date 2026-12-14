#!/usr/bin/env python3
"""给已铺的新番补海报（断点续传：已有 poster.jpg 就跳过）。
代理会瞬时限流，必须退避重试；失败的记下来下轮再补。
"""
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.expanduser("~/.hermes/skills/personal-media/scripts"))
import mikan  # noqa: E402

DEST = ("/lzcapp/document/.remotefs/QuarkUC-quark-uc-cloud-drive"
        "/<媒体根>/视频/新番点播")
WORK = os.path.expanduser("~/.hermes/workspace/video_library_reorg")
LOG = os.path.expanduser("~/.hermes/state/vod_poster_progress.json")


def fetch(url, out):
    cmd = ["curl", "-sL", "-m", "60", "-A", mikan.UA, "-o", out]
    if mikan.BEARER:
        cmd += ["-H", "Proxy-Authorization: Bearer " + mikan.BEARER]
    cmd.append(mikan.PROXY + "/" + url)
    for k in range(4):
        try:
            subprocess.run(cmd, capture_output=True, timeout=95)
        except Exception:
            pass
        if os.path.exists(out) and os.path.getsize(out) > 4000:
            return True
        if os.path.exists(out):
            try:
                os.remove(out)
            except Exception:
                pass
        time.sleep(8 + k * 12)
    return False


def main():
    st = json.load(open(os.path.expanduser("~/.hermes/state/vod_strm.json"), encoding="utf-8"))
    al = json.load(open(f"{WORK}/season_2026fall.json", encoding="utf-8"))
    mk = json.load(open(f"{WORK}/mikan_2026fall.json", encoding="utf-8"))
    cov = {}

    def put(k, url):
        if not k or not url:
            return
        cov.setdefault(k, url)
        # state 里的 display 去掉了「第二季 / Season 2」后缀，
        # 封面表必须同时按去后缀的名字索引，否则整批查不到（实测 26 部失败）
        s = re.sub(r"\s*第\s*[一二三四五六七八九十\d]+\s*[季期]\s*$", "", k)
        s = re.sub(r"\s*Season\s*\d+\s*$", "", s, flags=re.I).strip()
        s = re.sub(r"\s*第\s*[一二三四五六七八九十\d]+\s*部分\s*$", "", s).strip()
        cov.setdefault(s, url)

    for r in al:
        for k in (r.get("title_cn"), r.get("title_romaji")):
            put(k, r.get("cover"))
    for r in mk:
        put(r["name_cn"], r.get("cover"))
    ok = skip = fail = 0
    failed = []
    for i, (folder, v) in enumerate(st.items(), 1):
        pp = os.path.join(DEST, folder, "poster.jpg")
        if os.path.exists(pp) and os.path.getsize(pp) > 4000:
            skip += 1
            continue
        url = cov.get(v.get("display")) or cov.get(v.get("mikan_name") or "")
        if not url:
            fail += 1
            failed.append(folder)
            continue
        if fetch(url, pp):
            ok += 1
        else:
            fail += 1
            failed.append(folder)
        if i % 10 == 0:
            print(f"[{i}/{len(st)}] 新增{ok} 已有{skip} 失败{fail}", flush=True)
            json.dump({"ok": ok, "skip": skip, "fail": fail, "failed": failed},
                      open(LOG, "w", encoding="utf-8"), ensure_ascii=False)
        time.sleep(2)
    json.dump({"ok": ok, "skip": skip, "fail": fail, "failed": failed},
              open(LOG, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"完成：新增 {ok}，已有 {skip}，失败 {fail}")
    if failed:
        print("失败清单(前12):", failed[:12])


if __name__ == "__main__":
    main()