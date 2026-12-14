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
        out = '<?xml version="1.0" encoding="UTF-8"?>\n<i>\n' + "\n".join(merged) + "\n</i>\n"
        dst = base + ".xml"
        if dry:
            print(f"  [dry] {len(merged)}条 → {os.path.basename(dst)[:56]}")
            ok += 1
            continue
        try:
            with open(dst, "w", encoding="utf-8") as fh:
                fh.write(out)
            back = open(dst, encoding="utf-8").read()
            good = back.count("<d p=") == len(merged) and len(back) == len(out)
            tag = "(合并%d段)" % len(item["parts"]) if len(item["parts"]) > 1 else ""
            print(f"  {'✅' if good else '⚠️'} {len(merged):5d}条{tag} {os.path.basename(dst)[:52]}")
            ok += good
            fail += (not good)
        except Exception as ex:
            print(f"  ❌ 写入失败 {ex}")
            fail += 1
    print(f"\n汇总: 成功 {ok} / 失败 {fail} / 共 {len(plan)}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())