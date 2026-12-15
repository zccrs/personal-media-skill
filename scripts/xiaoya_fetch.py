#!/usr/bin/env python3
"""小雅/AList 片源工具：按 tmdb ID 或中文名找片 → 取 /d/ 直链 → 下载到本地暂存。

用户口径：小雅只当片源与 tmdb 参考，成品必须落自己的网盘（夸克优先/115 fallback），
因为别人库里的资源随时会失效。本脚本只负责「找 + 取直链 + 下载」，
上传归位交给夸克 CLI / 115 离线。

用法:
  python xiaoya_fetch.py find  --tmdb 46298            # 按 tmdb 找目录
  python xiaoya_fetch.py find  --name 全职猎人          # 按中文名找
  python xiaoya_fetch.py list  --path "/动漫/合集（115）/Q/全职猎人 (2011) {tmdb-46298}/Season 1"
  python xiaoya_fetch.py url   --path "<文件路径>"       # 只打印直链
  python xiaoya_fetch.py get   --path "<文件路径>" --out /tmp/x.mkv [--limit-mb 20]
只读小雅，不改它任何东西。
"""
import argparse, json, os, re, sys, time, urllib.parse, urllib.request

BASE = os.environ.get("XIAOYA_BASE", "http://192.168.3.2:5678")
ANIME = "/动漫/合集（115）"
CACHE = os.path.expanduser("~/.hermes/cache/scratch/xiaoya_index.json")


def _post(path, payload, tries=4):
    body = json.dumps(payload).encode()
    rq = urllib.request.Request(BASE + path, data=body,
                                headers={"Content-Type": "application/json"})
    for a in range(tries):
        try:
            with urllib.request.urlopen(rq, timeout=45) as r:
                return json.loads(r.read().decode())
        except Exception:
            if a == tries - 1:
                raise
            time.sleep(1.5 * (a + 1))


def ls(path, page=1, per=100):
    d = _post("/api/fs/list", {"path": path, "password": "", "page": page,
                               "per_page": per, "refresh": False})
    return (d.get("data") or {}) if d.get("code") == 200 else {}


def ls_all(path):
    out, page = [], 1
    while True:
        d = ls(path, page=page)
        c = d.get("content") or []
        out += c
        if not c or len(out) >= (d.get("total") or 0):
            return out
        page += 1


def direct_url(path):
    """路径必须按段编码：含中文/空格/{}，直接拼会被拒 Malformed input。"""
    return BASE + "/d/" + urllib.parse.quote(path.lstrip("/"), safe="/")


def build_index(refresh=False):
    if os.path.exists(CACHE) and not refresh:
        return json.load(open(CACHE, encoding="utf-8"))
    letters = [x["name"] for x in ls_all(ANIME) if x.get("is_dir")]
    idx = []
    for L in letters:
        for x in ls_all(f"{ANIME}/{L}"):
            if x.get("is_dir"):
                m = re.search(r"\{tmdb-(\d+)\}", x["name"])
                idx.append({"letter": L, "name": x["name"],
                            "path": f"{ANIME}/{L}/{x['name']}",
                            "tmdb": m.group(1) if m else None})
        print(f"  {L} 累计 {len(idx)}", file=sys.stderr, flush=True)
    json.dump(idx, open(CACHE, "w"), ensure_ascii=False)
    return idx


def cmd_find(a):
    idx = build_index(a.refresh)
    hit = []
    for it in idx:
        if a.tmdb and it["tmdb"] == str(a.tmdb):
            hit.append(it)
        elif a.name and a.name in it["name"]:
            hit.append(it)
    print(f"索引 {len(idx)} 部 | 命中 {len(hit)}")
    for h in hit:
        print(f"  {h['name']}  tmdb={h['tmdb']}\n    {h['path']}")
    if not hit:
        print("（小雅没有这部；换别的片源）")


def cmd_list(a):
    for x in ls_all(a.path):
        kind = "DIR " if x.get("is_dir") else "FILE"
        print(f"{kind} {x.get('size',0):>13} {x['name']}")


def cmd_url(a):
    print(direct_url(a.path))


def cmd_get(a):
    url = direct_url(a.path)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    hdr = {}
    total = None
    if a.limit_mb:
        n = int(a.limit_mb * 1024 * 1024)
        hdr["Range"] = f"bytes=0-{n-1}"
    rq = urllib.request.Request(url, headers=hdr)
    t = time.time()
    got = 0
    with urllib.request.urlopen(rq, timeout=180) as r, open(a.out, "wb") as f:
        cr = r.headers.get("Content-Range")
        if cr:
            total = int(cr.split("/")[-1])
        print(f"HTTP {r.status} | Content-Range {cr}")
        while True:
            b = r.read(1024 * 512)
            if not b:
                break
            f.write(b)
            got += len(b)
            if a.limit_mb and got >= n:
                break
    dt = time.time() - t
    disk = os.path.getsize(a.out)
    print(f"写入 {a.out} | {disk} B | {dt:.1f}s | {disk/1048576/max(dt,.01):.2f} MiB/s")
    if total and not a.limit_mb:
        print("字节核对:", "✓ 一致" if disk == total else f"✗ 缺 {total-disk} B")
    with open(a.out, "rb") as f:
        print("魔数", f.read(4).hex())


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find"); f.add_argument("--tmdb"); f.add_argument("--name")
    f.add_argument("--refresh", action="store_true"); f.set_defaults(fn=cmd_find)
    l = sub.add_parser("list"); l.add_argument("--path", required=True); l.set_defaults(fn=cmd_list)
    u = sub.add_parser("url"); u.add_argument("--path", required=True); u.set_defaults(fn=cmd_url)
    g = sub.add_parser("get"); g.add_argument("--path", required=True)
    g.add_argument("--out", required=True); g.add_argument("--limit-mb", type=float)
    g.set_defaults(fn=cmd_get)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()