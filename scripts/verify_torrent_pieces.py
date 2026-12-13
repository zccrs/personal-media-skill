#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_torrent_pieces.py — 逐片 SHA1 校验本地数据是否真的下完（防 aria2 预分配空壳）

用法:
    python3 verify_torrent_pieces.py <x.torrent> [--dir DIR] [--quick] [--json]

参数:
    <x.torrent>   单文件 / 多文件种子都可以
    --dir DIR     数据所在目录（默认 = 种子文件所在目录）
    --quick       只验首片 / 末片 / 随机 8 片（秒级），用来快判"像不像下完了"
    --json        机器可读输出

退出码: 0 = 全部通过；2 = 有缺失/损坏；1 = 参数或 IO 错误

为什么要做这件事（2026-10-18 实测，险些交付废片）:
    aria2c 默认 falloc **预分配整份文件** ⇒ `ls -l` 和 `du` 都会显示满额大小，
    「尺寸正好等于种子标称长度」完全不能证明下完了。实测一个"看起来 10.45 GiB
    已下好"的 mkv，逐片校验只有 729/5352 片真实数据（13.6%，真实 1.42 GiB）。
    唯一硬判据是拿 `info['pieces']` 里的 SHA1 逐片比对。

便宜判据（比全量哈希快，先用它）:
    `--seed-time=0` 的 aria2 在真正下完后会删除 `.aria2` 控制文件。
    控制文件还在 ⇒ 一定没完成，连哈希都不必跑。
"""
import argparse
import hashlib
import json
import os
import random
import sys

# 当前种子的根目录名（多文件种子的数据都在 <base>/<name>/ 下）。
# read_range() 在模块级读它，避免给每个调用点都加参数。
_ROOT_NAME = [""]


# ---------------- bencode ----------------
def bdecode(data, i=0):
    c = data[i:i + 1]
    if c == b"i":
        j = data.index(b"e", i)
        return int(data[i + 1:j]), j + 1
    if c == b"l":
        i += 1
        out = []
        while data[i:i + 1] != b"e":
            v, i = bdecode(data, i)
            out.append(v)
        return out, i + 1
    if c == b"d":
        i += 1
        out = {}
        while data[i:i + 1] != b"e":
            k, i = bdecode(data, i)
            v, i = bdecode(data, i)
            out[k] = v
        return out, i + 1
    j = data.index(b":", i)
    n = int(data[i:j])
    return data[j + 1:j + 1 + n], j + 1 + n


def load_torrent(path):
    with open(path, "rb") as f:
        meta, _ = bdecode(f.read())
    info = meta[b"info"]
    name = info[b"name"].decode("utf-8", "replace")
    plen = int(info[b"piece length"])
    pieces = info[b"pieces"]
    if b"files" in info:                      # 多文件种子
        files = [("/".join(p.decode("utf-8", "replace") for p in x[b"path"]),
                  int(x[b"length"])) for x in info[b"files"]]
        total = sum(l for _, l in files)
    else:                                     # 单文件种子：只有 info['length']，没有 info['files']
        files = [(name, int(info[b"length"]))]
        total = int(info[b"length"])
    return {"name": name, "piece_length": plen, "pieces": pieces,
            "files": files, "total": total}


def build_index(files):
    idx = []
    off = 0
    for rel, size in files:
        idx.append((rel, off, size))
        off += size
    return idx


def read_range(idx, base_dir, start, end):
    """按字节区间跨文件读取；文件缺失/截断按 0 占位，保证片号不错位。"""
    out = bytearray()
    for rel, foff, size in idx:
        fend = foff + size
        if fend <= start:
            continue
        if foff >= end:
            break
        s, e = max(start, foff), min(end, fend)
        want = e - s
        got = b""
        # 多文件种子的 rel 是「相对种子根目录」的路径，真实位置是 <base>/<name>/<rel>
        # 单文件种子的 rel 就是 name 本身，只有 <base>/<rel> 这一层
        for cand in (os.path.join(base_dir, rel),
                     os.path.join(base_dir, _ROOT_NAME[0], rel)):
            try:
                with open(cand, "rb") as f:
                    f.seek(s - foff)
                    got = f.read(want)
                break
            except (FileNotFoundError, IsADirectoryError, PermissionError):
                got = b""
        if len(got) < want:
            got = got + b"\x00" * (want - len(got))
        out += got
    if len(out) < end - start:
        out += b"\x00" * (end - start - len(out))
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("torrent")
    ap.add_argument("--dir", dest="data_dir")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--json", dest="as_json", action="store_true")
    a = ap.parse_args()

    tor = os.path.abspath(a.torrent)
    if not os.path.exists(tor):
        print("找不到种子文件: %s" % tor, file=sys.stderr)
        return 1

    t = load_torrent(tor)
    base = os.path.abspath(a.data_dir) if a.data_dir else os.path.dirname(tor)
    _ROOT_NAME[0] = t["name"]
    plen = t["piece_length"]
    n_pieces = len(t["pieces"]) // 20
    if n_pieces == 0:
        print("种子 pieces 为空，无法校验", file=sys.stderr)
        return 1

    idx = build_index(t["files"])
    # .aria2 控制文件可能落在 base 下，也可能落在 <base>/<name>.aria2（aria2 的命名习惯）
    ctrl_single = os.path.join(base, t["name"] + ".aria2")
    ctrl_alt = os.path.join(os.path.dirname(base), t["name"] + ".aria2")
    ctrl_any = [f for f in (os.listdir(base) if os.path.isdir(base) else [])
                if f.endswith(".aria2")]
    has_ctrl = (os.path.exists(ctrl_single) or os.path.exists(ctrl_alt)
                or bool(ctrl_any))

    targets = range(n_pieces)
    if a.quick:
        picks = {0, n_pieces - 1}
        picks |= set(random.sample(range(n_pieces), min(8, n_pieces)))
        targets = sorted(picks)

    good, bad, bad_samples = 0, 0, []
    for k in targets:
        start = k * plen
        end = min(start + plen, t["total"])
        buf = read_range(idx, base, start, end)
        if hashlib.sha1(buf).digest() == t["pieces"][k * 20:k * 20 + 20]:
            good += 1
        else:
            bad += 1
            if len(bad_samples) < 10:
                bad_samples.append(k)
        if not a.quick and (k + 1) % max(1, n_pieces // 10) == 0:
            sys.stderr.write("  校验中… %d/%d\r" % (k + 1, n_pieces))
    if not a.quick:
        sys.stderr.write(" " * 40 + "\r")

    tested = good + bad
    if a.quick:
        # 抽样模式：按抽样比例推断，仅供"要不要跑全量"判断
        ok = (bad == 0)
        eff_gib = None
    else:
        ok = (good == n_pieces)
        eff_gib = good * plen / 1024 ** 3

    if a.as_json:
        print(json.dumps({"file": t["name"], "total_bytes": t["total"],
                          "pieces": n_pieces, "piece_length": plen,
                          "tested": tested, "passed": good, "failed": bad,
                          "control_file_present": has_ctrl,
                          "complete": ok,
                          "effective_gib": eff_gib, "bad_samples": bad_samples},
                         ensure_ascii=False, indent=2))
    else:
        print("📦 %s" % t["name"])
        print("   标称 %.2f GiB / %d 片 × %d B" % (t["total"] / 1024 ** 3, n_pieces, plen))
        print("   .aria2 控制文件: %s" % ("存在 ⇒ 未完成" if has_ctrl else "已消失（可能已下完，仍需哈希确认）"))
        if a.quick:
            print("🔍 抽样校验（首/末/随机）: %d/%d 通过%s" %
                  (good, tested, "" if ok else " ❌ 有坏片"))
            print("   抽样通过 ⇒ 可以跑全量确认；抽样失败 ⇒ 一定没下完，直接续传")
        elif ok:
            print("✅ 校验通过 : %d/%d 片 (100%%)" % (good, n_pieces))
            print("   实际有效数据 ≈ %.2f GiB / %.2f GiB (100%%)" %
                  (eff_gib, t["total"] / 1024 ** 3))
        else:
            miss = n_pieces - good
            print("✅ 校验通过 : %d/%d 片 (%.2f%%)" % (good, n_pieces, 100.0 * good / n_pieces))
            print("❌ 缺失/损坏 : %d 片 (~%.2f GiB)" % (miss, miss * plen / 1024 ** 3))
            print("   实际有效数据 ≈ %.2f GiB / %.2f GiB (%.1f%%)" %
                  (eff_gib, t["total"] / 1024 ** 3, 100.0 * good / n_pieces))
            if bad_samples:
                print("   坏片样本(前 10): %s" % bad_samples)
            print("   ⚠️ 未通过逐片校验 ⇒ 不要归档/上传/交付，继续 aria2 续传")

    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
