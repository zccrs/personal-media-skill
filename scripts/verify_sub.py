#!/usr/bin/env python3
"""校验外挂字幕：条数 / 时间轴范围 / 首尾对白采样。

用法:
    python3 verify_sub.py <字幕文件> [<字幕文件> ...]

判据:
  1. 时间轴跨度是否匹配片源时长（就打印分钟数，自己跟片长对）
  2. 首尾对白采样用于确认片子版本（真人版 vs 动画版台词不同）
  3. 条数异常少（<50）多半是只有片头/彩蛋的错文件
"""
import os
import re
import sys

TS = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[.,](\d{1,3})")


def sec(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def hhmmss(v):
    v = int(v)
    return "%d:%02d:%02d" % (v // 3600, (v % 3600) // 60, v % 60)


def scan(path):
    raw = open(path, encoding="utf-8-sig", errors="ignore").read()
    is_ass = "Dialogue:" in raw
    times = []
    lines = []

    for ln in raw.splitlines():
        s = ln.strip()
        if is_ass:
            if not s.startswith("Dialogue:"):
                continue
            f = s.split(",", 9)
            if len(f) < 10:
                continue
            t, t2 = TS.search(f[1]), TS.search(f[2])
            if t and t2:
                times.append((sec(*t.groups()), sec(*t2.groups())))
            txt = re.sub(r"\{[^}]*\}", "", f[9]).replace("\\N", " ").strip()
            if txt:
                lines.append(txt)
        else:
            if "-->" in s:
                a, b = s.split("-->", 1)
                t, t2 = TS.search(a), TS.search(b)
                if t and t2:
                    times.append((sec(*t.groups()), sec(*t2.groups())))
            elif s and not s.isdigit() and not s.startswith(("[", "{")):
                txt = re.sub(r"<[^>]*>", "", s).strip()
                if txt:
                    lines.append(txt)

    return is_ass, times, lines


def main(paths):
    for p in paths:
        if not os.path.exists(p):
            print("!! 不存在: %s" % p)
            continue
        is_ass, times, lines = scan(p)
        print("=" * 60)
        print("文件     : %s" % p)
        print("格式     : %s" % ("ASS/SSA" if is_ass else "SRT/其他"))
        print("大小     : %.1f KiB" % (os.path.getsize(p) / 1024))
        print("字幕条数 : %d" % len(lines))
        if times:
            s0 = min(t[0] for t in times)
            s1 = max(t[1] for t in times)
            print("时间轴   : %s -> %s  (跨度 %.1f 分钟)"
                  % (hhmmss(s0), hhmmss(s1), (s1 - s0) / 60.0))
        else:
            print("时间轴   : 未解析到（检查是否为纯文本/其他格式）")
        if lines:
            print("首 3 条  : " + " | ".join(lines[:3])[:300])
            print("末 3 条  : " + " | ".join(lines[-3:])[:300])


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    main(sys.argv[1:])
