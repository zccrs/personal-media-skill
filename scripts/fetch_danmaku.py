#!/usr/bin/env python3
# Danmaku download (dandanplay protocol): Bilibili bangumi/video -> Bilibili XML
# -> <video basename>.xml next to the video. dandanplay recognizes Bilibili danmaku XML:
#   <i><d p="time,mode,size,color,timestamp,pool,uid,rowid">text</d></i>
# Cookie path: env BILI_COOKIES, or --cookies, else ~/.bili-cookies.txt (Netscape format).
# Usage:
#   fetch_danmaku.py bangumi --ep-id 733316 --dest DIR
#   fetch_danmaku.py bangumi --season-id 1234 --dest DIR
#   fetch_danmaku.py cid --cid 1022370693 --out FILE.xml
#   fetch_danmaku.py bv  --bv BV1xx --out FILE.xml [--page 1]
import sys, os, json, re, zlib, subprocess, argparse, pathlib, time

COOKIE = os.environ.get("BILI_COOKIES") or os.path.expanduser("~/.bili-cookies.txt")
UA = 'Mozilla/5.0 Chrome/120'


def curl(url, ref='https://www.bilibili.com'):
    cmd = ['curl', '-sL', '-m', '40', '-A', UA, '-H', 'Referer: ' + ref]
    if os.path.exists(COOKIE):
        cmd += ['-b', COOKIE]
    cmd.append(url)
    p = subprocess.run(cmd, capture_output=True, timeout=70)
    return p.stdout


def danmaku_xml(cid):
    raw = curl(f'https://comment.bilibili.com/{cid}.xml')
    try:
        xml = zlib.decompress(raw, -15).decode('utf-8', 'ignore')
    except Exception:
        xml = raw.decode('utf-8', 'ignore')
    if '<i>' not in xml:
        return None
    return xml


def save(xml, out):
    n = len(re.findall(r'<d p=', xml))
    pathlib.Path(out).write_text(xml, encoding='utf-8')
    return n


def bangumi(args):
    key = 'ep_id' if args.ep_id else 'season_id'
    val = args.ep_id or args.season_id
    d = json.loads(curl(f'https://api.bilibili.com/pgc/view/web/season?{key}={val}'))
    if d.get('code') != 0:
        print('season fail', d.get('code')); return
    r = d['result']; eps = r.get('episodes') or []
    dest = pathlib.Path(args.dest); dest.mkdir(parents=True, exist_ok=True)
    print('title', r.get('title'), 'episodes', len(eps))
    ok = 0
    for ep in eps:
        cid = ep.get('cid'); num = ep.get('title') or ''
        m = re.search(r'\d+', str(num)); en = int(m.group()) if m else None
        if not cid or en is None:
            continue
        xml = danmaku_xml(cid)
        if not xml:
            continue
        n = save(xml, dest / f'E{en:03d}.xml')
        ok += 1; print(f'E{en:03d} cid={cid} danmaku={n}')
        time.sleep(0.4)
    print('saved', ok, 'to', dest)


def single_cid(args):
    xml = danmaku_xml(args.cid)
    if not xml:
        print('no danmaku'); return
    print('danmaku', save(xml, args.out), '->', args.out)


def single_bv(args):
    d = json.loads(curl(f'https://api.bilibili.com/x/web-interface/view?bvid={args.bv}'))
    if d.get('code') != 0:
        print('view fail', d.get('code')); return
    pages = d['data'].get('pages') or []
    pg = pages[args.page - 1] if args.page <= len(pages) else None
    cid = (pg or {}).get('cid') or d['data'].get('cid')
    xml = danmaku_xml(cid)
    if not xml:
        print('no danmaku'); return
    print('danmaku', save(xml, args.out), '->', args.out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cookies', help='Bilibili cookies file (Netscape format)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('bangumi'); b.add_argument('--ep-id'); b.add_argument('--season-id'); b.add_argument('--dest', required=True)
    c = sub.add_parser('cid'); c.add_argument('--cid', required=True); c.add_argument('--out', required=True)
    v = sub.add_parser('bv'); v.add_argument('--bv', required=True); v.add_argument('--out', required=True); v.add_argument('--page', type=int, default=1)
    a = ap.parse_args()
    global COOKIE
    if a.cookies:
        COOKIE = os.path.expanduser(a.cookies)
    {'bangumi': bangumi, 'cid': single_cid, 'bv': single_bv}[a.cmd](a)


if __name__ == '__main__':
    main()