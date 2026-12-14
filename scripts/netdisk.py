#!/usr/bin/env python3
"""网盘操作（夸克优先，115 兜底）——把 CLI 包成可复用函数。

夸克 CLI 要点（踩过的坑）：
  · 所有子命令都要 --session-input / --session-id
  · node stdout 块缓冲，必须 pty 或重定向到文件才看得到实时输出
  · create-folder 用 --dir-path；upload 把本地路径当位置参数 + --parent-fid
  · browse 真实数据落 ./browse/browse-*.jsonl，stdout 只是预览
  · browse 的 fid 是会话级的，跨会话要重新 browse
"""
import json
import os
import re
import subprocess
import time

SKILL = os.path.expanduser("~/.hermes/skills/quarkclouddrive")
CLI = os.path.join(SKILL, "scripts", "quark-drive.cjs")
NODE_BIN = os.path.expanduser("~/.nvm/versions/node/v24.14.1/bin")
SESSION = "vodpipeline"


def run(args, timeout=600, desc="网盘操作"):
    env = dict(os.environ)
    env["PATH"] = NODE_BIN + ":" + env.get("PATH", "")
    cmd = ["node", CLI] + args + [
        "--session-input", desc, "--session-id", SESSION]
    log = os.path.expanduser("~/.hermes/cache/scratch/quark_%d.log") % int(time.time() * 1000)
    with open(log, "w") as fh:
        p = subprocess.run(cmd, cwd=SKILL, env=env, stdout=fh,
                           stderr=subprocess.STDOUT, timeout=timeout)
    txt = open(log, encoding="utf-8", errors="replace").read()
    return p.returncode, txt, log


def browse(parent_fid="0", all_pages=True, desc="列目录"):
    args = ["browse", "--parent-fid", str(parent_fid)]
    if all_pages:
        args.append("--all")
    rc, txt, log = run(args, desc=desc)
    # 真实数据在 browse/*.jsonl，取最新那份
    bd = os.path.join(SKILL, "browse")
    rows = []
    if os.path.isdir(bd):
        files = sorted((os.path.join(bd, f) for f in os.listdir(bd)
                        if f.endswith(".jsonl")), key=os.path.getmtime)
        if files:
            for line in open(files[-1], encoding="utf-8"):
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except Exception:
                        pass
    return rc, rows, txt


def find_child(name, parent_fid="0"):
    rc, rows, _ = browse(parent_fid)
    for r in rows:
        if r.get("filename") == name:
            return r.get("fid")
    return None


def mkdir_path(path, desc="建目录"):
    """按 /a/b/c 逐级建目录，返回最末级 fid。"""
    parts = [p for p in path.strip("/").split("/") if p]
    fid = "0"
    for p in parts:
        got = find_child(p, fid)
        if got:
            fid = got
            continue
        full = "/" + "/".join(parts[:parts.index(p) + 1])
        rc, txt, log = run(["create-folder", "--dir-path", full], desc=desc)
        got = find_child(p, fid)
        if not got:
            raise RuntimeError(f"建目录失败 {full}: {txt[-400:]}")
        fid = got
    return fid


def upload(local_path, parent_fid, desc="上传文件"):
    rc, txt, log = run(["upload", local_path, "--parent-fid", str(parent_fid)],
                       timeout=1800, desc=desc)
    ok = ('"code":0' in txt.replace(" ", "")) or ("成功" in txt)
    return ok, txt, log


def move(fids, target_fid, desc="移动"):
    if isinstance(fids, str):
        fids = [fids]
    rc, txt, log = run(["move"] + list(fids) + ["--target-fid", str(target_fid)],
                       desc=desc)
    return rc == 0, txt


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "ls":
        pf = sys.argv[2] if len(sys.argv) > 2 else "0"
        rc, rows, txt = browse(pf)
        print("rc", rc, "条目", len(rows))
        for r in rows[:25]:
            kind = "DIR " if r.get("category") == 0 or r.get("dir") else "FILE"
            print(f"  {kind} {r.get('fid')} {r.get('filename')} {r.get('size')}")