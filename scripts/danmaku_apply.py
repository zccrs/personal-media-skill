#!/usr/bin/env python3
"""通用弹幕落盘器：读 plan.json → 抓B站XML → 多段按偏移合并 → 写视频同名XML → 回读校验。

plan.json 格式（每项一个视频）：
[
  {"video": "/绝对路径/xxx.mkv",
   "parts": [{"cid": 39364463676, "offset": 0.0, "label": "001"}, ...]},
  ...
]
多段时 offset 为前面各段时长之和（秒），用于把"下"的弹幕接到"上"之后。

用法：python danmaku_apply.py plan.json [--dry-run]
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import zlib


def fetch_xml(cid):
    url = f"https://comment.bilibili.com/{cid}.xml"
    raw = urllib.request.urlopen(urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com"}), timeout=45).read()
    try:
        raw = zlib.decompress(raw, -zlib.MAX_WBITS)
    except zlib.error:
        pass
    return raw.decode("utf-8", "replace")


def shift(xml, offset):
    def rep(m):
        p = m.group(1).split(",")
        try:
            p[0] = f"{float(p[0]) + offset:.5f}"
        except ValueError:
            return m.group(0)
        return '<d p="' + ",".join(p) + '">'
    return re.sub(r'<d p="([^"]+)">', rep, xml)


def body(xml):
    return re.findall(r"<d p=\"[^\"]+\">.*?</d>", xml, re.S)


def video_duration(path):
    """本地视频真实时长（秒）；取不到返回 0 表示不裁剪。

    .strm 文件 ffprobe 读不了（内容是 URL，且网盘直链在 agent 侧不可达）。
    此时若旁边已有旧 XML，用旧 XML 的最大弹幕时间戳当裁剪上限——
    那是上一次已验证过的正片时间轴，避免 UP 主合集分P（片长含预告/填充）
    的尾部弹幕在刷新时倒灌进来。
    """
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", path],
            capture_output=True, text=True, timeout=120)
        d = float(r.stdout.strip())
        if d > 0:
            return d
    except Exception:
        pass
    if path.lower().endswith(".strm"):
        xml = os.path.splitext(path)[0] + ".xml"
        try:
            ts = [float(m) for m in re.findall(
                r'<d p="([0-9.]+),',
                open(xml, encoding="utf-8", errors="ignore").read())]
            if ts:
                return max(ts)
        except Exception:
            pass
    return 0.0


def trim(ds, limit):
    """裁掉超出片长的尾部弹幕。

    B站UP主投稿常在正片后接片尾填充/预告，分P声明时长远大于正片；
    直接落盘会让播放器时间轴出现"正片结束后还在飘弹幕"的噪声。
    注意：这不代表弹幕整体偏移——判偏移要看弹幕密集区是否覆盖 0~片长。
    """
    if limit <= 0:
        return ds, 0
    keep = []
    for d in ds:
        m = re.match(r'<d p="([0-9.]+),', d)
        if m and float(m.group(1)) > limit:
            continue
        keep.append(d)
    return keep, len(ds) - len(keep)


def main():
    plan_file = sys.argv[1]
    dry = "--dry-run" in sys.argv
    plan = json.load(open(plan_file, encoding="utf-8"))
    ok = fail = 0
    for item in plan:
        video = item["video"]
        if not os.path.isfile(video):
            print(f"  ❌ 视频不存在: {video}")
            fail += 1
            continue
        base = os.path.splitext(video)[0]
        merged = []
        for p in item["parts"]:
            try:
                xml = fetch_xml(p["cid"])
            except Exception as ex:
                print(f"  ❌ cid={p['cid']} 抓取失败 {ex}")
                continue
            ds = body(shift(xml, p["offset"])) if p.get("offset") else body(xml)
            merged += ds
            time.sleep(0.3)
        if not merged:
            print(f"  ⚠️ 无弹幕: {os.path.basename(video)[:50]}")
            fail += 1
            continue
        cut = 0
        if "--no-trim" not in sys.argv:
            merged, cut = trim(merged, video_duration(video))
            if not merged:
                print(f"  ⚠️ 裁剪后为空（时间轴不匹配？）: {os.path.basename(video)[:44]}")
                fail += 1
                continue
        out = '<?xml version="1.0" encoding="UTF-8"?>\n<i>\n' + "\n".join(merged) + "\n</i>\n"
        dst = base + ".xml"
        ctag = f"(裁尾{cut})" if cut else ""
        # 🔴 只有条数变多才覆盖：B站偶尔返回截断结果，盲目覆盖会丢弹幕。
        #    条数持平/变少一律保留本地旧 XML（--force 可显式绕过）。
        old = 0
        if os.path.isfile(dst):
            try:
                old = open(dst, encoding="utf-8", errors="ignore").read().count("<d p=")
            except Exception:
                old = 0
        if old >= len(merged) and "--force" not in sys.argv:
            print(f"  ⏭️ 保留本地 {old}条 ≥ 新抓{len(merged)}条{ctag} "
                  f"{os.path.basename(dst)[:52]}")
            ok += 1
            continue
        if dry:
            print(f"  [dry] {len(merged)}条{ctag} → {os.path.basename(dst)[:56]}")
            ok += 1
            continue
        try:
            with open(dst, "w", encoding="utf-8") as fh:
                fh.write(out)
            back = open(dst, encoding="utf-8").read()
            good = back.count("<d p=") == len(merged) and len(back) == len(out)
            tag = "(合并%d段)" % len(item["parts"]) if len(item["parts"]) > 1 else ""
            print(f"  {'✅' if good else '⚠️'} {len(merged):5d}条{tag}{ctag} {os.path.basename(dst)[:52]}")
            ok += good
            fail += (not good)
        except Exception as ex:
            print(f"  ❌ 写入失败 {ex}")
            fail += 1
    print(f"\n汇总: 成功 {ok} / 失败 {fail} / 共 {len(plan)}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())