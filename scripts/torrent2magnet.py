#!/usr/bin/env python3
"""从 .torrent 提取 infohash / 磁力链 / 文件清单。纯标准库，无第三方依赖。

用法:
    python3 torrent2magnet.py <file.torrent>            # 人类可读
    python3 torrent2magnet.py <file.torrent> --json     # 机读

为什么需要这个脚本（2026-10-18 实测）:
  * **infohash 必须对 torrent 里 `info` 段的「原始字节」算 sha1** —— 不能重新
    序列化解析出来的 dict 再哈希（ben 编码的 key 顺序/整数写法会变，哈希就对不上）。
    所以下面的解析器每个节点都回传 (value, next_i, start_i, end_i) 字节偏移。
  * **单文件种子的 bencode 里是 `info['length']`，没有 `info['files']`**；
    只按 `files` 解析会静默得到「文件总数 0」/ 大小 0 的假结果。本脚本两条都处理。
  * 用脚本文件跑比内联 heredoc 干净：heredoc 在本环境可能把 sitecustomize /
    httpx 之类的噪声告警混进 stdout。
  * 交付场景：本机 BT 下太慢时，把 infohash + 磁力链交给用户自己的
    115/夸克会员做离线下载（见 SKILL.md「网盘能力边界」一节）。

输出顺带给出「文件清单 + 单文件大小 + 分片大小」，用来识别发布组与内容版本
（例：文件名里写 `Live Action` 才能坐实是真人版；光看标题会被动画译名带偏）。
"""
import hashlib
import json
import os
import sys


def bdecode(b, i=0):
    """bencode 解码。返回 (value, next_index, start_index, end_index)。

    dict 的 value 存成 (v, start, end) 三元组，其余类型给裸值。
    start/end 用来切出 info 段的原始字节。
    """
    c = b[i:i + 1]
    if c == b'd':
        i += 1
        d = {}
        while b[i:i + 1] != b'e':
            k, i, ks, ke = bdecode(b, i)
            v, i, vs, ve = bdecode(b, i)
            d[k] = (v, vs, ve)
        return d, i + 1, i - 1, i + 1
    if c == b'l':
        i += 1
        lst = []
        while b[i:i + 1] != b'e':
            v, i, vs, ve = bdecode(b, i)
            lst.append(v)
        return lst, i + 1, i - 1, i + 1
    if c == b'i':
        j = b.index(b'e', i)
        return int(b[i + 1:j]), j + 1, i, j + 1
    j = b.index(b':', i)
    n = int(b[i:j])
    s = b[j + 1:j + 1 + n]
    return s, j + 1 + n, i, j + 1 + n


def _s(x):
    return x.decode('utf-8', 'replace') if isinstance(x, bytes) else x


def trackers(top):
    """收集 announce-list（list of tiers）里的所有 tracker，去重保序。"""
    if b'announce-list' in top:
        raw = top[b'announce-list'][0]          # [[b'udp://..', ...], [...]]
    elif b'announce' in top:
        raw = [[top[b'announce'][0]]]
    else:
        return []
    out, seen = [], set()
    for tier in raw:
        items = tier if isinstance(tier, list) else [tier]
        for t in items:
            t = _s(t)
            if t and t not in seen:
                seen.add(t)
                out.append(t)
    return out


def magnets(top, infohash, name):
    plain = 'magnet:?xt=urn:btih:{}&dn={}'.format(infohash, name)
    trs = trackers(top)
    return {
        'plain': plain,
        # 部分网盘离线只认带 tr 参数的磁力链
        'with_trackers': plain + ''.join('&tr=' + t for t in trs),
        'trackers': trs,
    }


def parse(path):
    raw = open(path, 'rb').read()
    top, _, _, _ = bdecode(raw)
    if b'info' not in top:
        raise SystemExit('[错误] {} 里没有 info 段，不是合法的 .torrent'.format(path))
    info_v, info_s, info_e = top[b'info']

    infohash = hashlib.sha1(raw[info_s:info_e]).hexdigest()
    name = _s(info_v.get(b'name', (b'?', 0, 0))[0])
    piece_len = info_v.get(b'piece length', (0, 0, 0))[0]

    if b'files' in info_v:
        # 多文件种子
        files = []
        for f in info_v[b'files'][0]:
            parts = [_s(p) for p in f[b'path'][0]]
            files.append((os.path.join(*parts), f[b'length'][0]))
        total = sum(n for _, n in files)
    else:
        # ⚠️ 单文件种子：没有 info['files']，大小在 info['length']
        total = info_v.get(b'length', (0, 0, 0))[0]
        files = [(name, total)]

    return {
        'path': path,
        'name': name,
        'infohash': infohash,
        'size_bytes': total,
        'size_gib': round(total / 1073741824, 2),
        'piece_size_kib': piece_len // 1024,
        'file_count': len(files),
        'files': [{'path': p, 'size': n} for p, n in files],
        'magnets': magnets(top, infohash, name),
    }


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if not args:
        raise SystemExit(__doc__)
    info = parse(args[0])

    if '--json' in sys.argv:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return

    print('名称     : {}'.format(info['name']))
    print('infohash : {}'.format(info['infohash']))
    print('大小     : {} GiB ({} 字节)'.format(info['size_gib'], info['size_bytes']))
    print('分片     : {} KiB   文件数: {}'.format(info['piece_size_kib'], info['file_count']))
    print()
    print('=== 文件清单（判版本：认发布组 + 文件名里的 Live Action 等标识）===')
    for f in info['files'][:50]:
        print('  {:10.1f} MiB  {}'.format(f['size'] / 1048576, f['path']))
    if info['file_count'] > 50:
        print('  ... 其余 {} 个略'.format(info['file_count'] - 50))
    print()
    print('=== 磁力链 ===')
    print(info['magnets']['plain'])
    if info['magnets']['trackers']:
        print()
        print('=== 带 tracker 的磁力链（部分网盘离线只认这种）===')
        print(info['magnets']['with_trackers'])


if __name__ == '__main__':
    main()
