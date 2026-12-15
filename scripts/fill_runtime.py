"""把真实时长与视频流信息写进本地单集 nfo。
根因：strm 条目 JF 从不探测远程视频 => RunTimeTicks=0 / Container=strm / Size=285，
导致时长不显示、Intro Skipper 无法分析片头片尾。
办法：ffprobe 直接读网盘 FUSE 挂载（实测 2.9s/集），把 <runtime> 与 <video> 写进 nfo。
"""
import os, re, sys, glob, json, subprocess, urllib.parse, time
sys.path.insert(0, "~/.hermes/cache/scratch")
from quality_audit import MOUNTS, MOUNT, SHARE_PREFIX

ROOT = "<LIBRARY_ROOT>"
APPLY = os.environ.get("APPLY") == "1"
CACHE = "~/.hermes/cache/scratch/probe_cache.json"
cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}


def target(strm):
    h = open(strm, encoding="utf-8", errors="ignore").read().strip()
    if not h.startswith(SHARE_PREFIX):
        return None
    sid, rel = h[len(SHARE_PREFIX):].split("/", 1)
    return os.path.join(MOUNTS.get(sid, MOUNT), urllib.parse.unquote(rel))


def probe(p):
    if p in cache:
        return cache[p]
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "format=duration:stream=codec_name,width,height,pix_fmt,bit_rate",
                            "-of", "json", p], capture_output=True, timeout=90)
        d = json.loads(r.stdout or b"{}")
        s = (d.get("streams") or [{}])[0]
        dur = float((d.get("format") or {}).get("duration") or 0)
        if not dur or not s.get("width"):
            return None
        pix = s.get("pix_fmt") or ""
        bits = 10 if ("10le" in pix or "10be" in pix or "p10" in pix) else 8
        info = {"dur": dur, "codec": s.get("codec_name"), "w": s["width"], "h": s["height"],
                "bits": bits, "br": int(s.get("bit_rate") or 0) // 1000}
        cache[p] = info
        return info
    except Exception:
        return None


def patch_nfo(nfo, info):
    t = open(nfo, encoding="utf-8-sig").read()
    orig = t
    mins = str(int(round(info["dur"] / 60)))
    if "<runtime>" in t:
        t = re.sub(r"<runtime>[^<]*</runtime>", f"<runtime>{mins}</runtime>", t)
    else:
        t = t.replace("</episodedetails>", f"  <runtime>{mins}</runtime>\n</episodedetails>")
    if "<durationseconds>" not in t:
        t = t.replace("</episodedetails>",
                      f"  <durationseconds>{int(info['dur'])}</durationseconds>\n</episodedetails>")
    vid = ""
    if info.get("w"):
        vid = (f"      <video>\n        <codec>{info.get('codec','')}</codec>\n"
               f"        <width>{info['w']}</width>\n        <height>{info['h']}</height>\n"
               f"        <bitdepth>{info.get('bits',8)}</bitdepth>\n"
               f"        <bitrate>{info.get('br',0)}</bitrate>\n"
               f"        <durationinseconds>{int(info['dur'])}</durationinseconds>\n"
               f"      </video>\n")
    if "<streamdetails>" in t:
        if "<video>" not in t:
            t = t.replace("<streamdetails>", "<streamdetails>\n" + vid, 1)
    else:
        t = t.replace("</episodedetails>",
                      "  <fileinfo>\n    <streamdetails>\n" + vid +
                      "    </streamdetails>\n  </fileinfo>\n</episodedetails>")
    if t != orig:
        if APPLY:
            open(nfo, "w", encoding="utf-8").write(t)
        return True
    return False


strms = sorted(glob.glob(f"{ROOT}/动漫/**/*.strm", recursive=True))
print(f"动漫库 strm: {len(strms)} | 模式 {'APPLY' if APPLY else 'DRY'}", flush=True)
ok = miss = skip = done = 0
t0 = time.time()
for i, s in enumerate(strms, 1):
    p = target(s)
    if not p:
        skip += 1
        continue
    if not os.path.isfile(p):
        miss += 1
        continue
    nfo = s[:-5] + ".nfo"
    if not os.path.isfile(nfo):
        skip += 1
        continue
    info = probe(p)
    if not info:
        miss += 1
        continue
    if patch_nfo(nfo, info):
        done += 1
    ok += 1
    if i % 50 == 0:
        json.dump(cache, open(CACHE, "w"))
        print(f"  {i}/{len(strms)} 已写{done} 用时{int(time.time()-t0)}s", flush=True)
json.dump(cache, open(CACHE, "w"))
print(f"\n✅ 探测成功 {ok} | 写入 nfo {done} | 挂载缺失 {miss} | 跳过 {skip}", flush=True)