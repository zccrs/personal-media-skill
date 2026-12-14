#!/usr/bin/env python3
"""用 Bangumi 给番剧补中文标题+中文简介。
匹配键优先用日文/中文原名（AniList 的英文译名在 Bangumi 命中率低）。
⚠️ 默认 dry-run，只打印建议，不写任何东西。
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse

PROXY = os.environ.get("LZC_PROXY", "http://169.254.107.18:8080/proxy/1")
BEARER = os.environ.get("LZC_PROXY_BEARER", "")
UA = "personal-media/1.0 (hermes)"
S = os.path.expanduser("~/.hermes/cache/scratch")


def bgm_search(keyword, limit=5):
    body = json.dumps({"keyword": keyword, "filter": {"type": [2]}, "limit": limit})
    cmd = ["curl", "-s", "-m", "60", "-H", f"Proxy-Authorization: Bearer {BEARER}",
           "-H", "Content-Type: application/json", "-A", UA, "-X", "POST",
           "-d", body, f"{PROXY}/https://api.bgm.tv/v0/search/subjects"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    try:
        return json.loads(p.stdout).get("data") or []
    except Exception:
        return []


SEASON_RE = re.compile(r"\s*(第\s*[0-9一二三四五六七八九十]+\s*[期季部]|"
                       r"[0-9]+(nd|rd|th|st)?\s*Season|Season\s*[0-9]+|"
                       r"S[0-9]+|第[0-9]+部分|[0-9]+クール)\s*$", re.I)


def strip_season(s):
    prev = None
    while prev != s:
        prev = s
        s = SEASON_RE.sub("", s).strip()
    return s


def want_season(text):
    """从原名/英文名里抽出季号，用于在候选里挑对季。"""
    t = text or ""
    m = re.search(r"第\s*([0-9一二三四五六七八九十]+)\s*[期季]", t)
    if m:
        cn = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5}
        v = m.group(1)
        return cn.get(v, int(v) if v.isdigit() else None)
    m = re.search(r"(?:Season\s*|S)([0-9]+)", t, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"([0-9]+)(?:nd|rd|th|st)\s+Season", t, re.I)
    if m:
        return int(m.group(1))
    return 1


def cjk(s):
    return bool(re.search(r"[\u4e00-\u9fff]", s or ""))


def pick(cands, base, season):
    """优先：中文名非空 + 季号吻合 + 名称与 base 最接近。"""
    best, bestscore = None, -1
    for c in cands:
        if not c.get("name_cn"):
            continue
        nm = c.get("name") or ""
        ncn = c.get("name_cn") or ""
        sc = 0
        if nm == base or ncn == base:
            sc += 60
        elif base and (base in nm or base in ncn):
            sc += 35
        cs = want_season(nm + " " + ncn)
        if cs == season:
            sc += 30
        elif season == 1 and cs == 1:
            sc += 10
        else:
            sc -= 25          # 季号不符重罚
        if c.get("summary"):
            sc += 8
        if sc > bestscore:
            best, bestscore = c, sc
    return best, bestscore


def main():
    need = json.load(open(f"{S}/meta_need.json", encoding="utf-8"))
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    out = []
    for x in need[:n]:
        orig = x["orig"] or ""
        base = strip_season(orig) or strip_season(x["name"])
        season = want_season(orig + " " + x["name"])
        key = base if (cjk(base) or re.search(r"[\u3040-\u30ff]", base)) else x["name"]
        cands = bgm_search(key)
        time.sleep(1.2)          # Bangumi 限速
        best, sc = pick(cands, base, season)
        rec = {"id": x["id"], "old_name": x["name"], "key": key, "season": season,
               "score": sc, "cands": len(cands)}
        if best:
            rec.update(bgm_id=best["id"], new_name=best["name_cn"],
                       orig_keep=orig or best.get("name"),
                       plot=(best.get("summary") or "").replace("\r", "").strip())
        out.append(rec)
        flag = "✅" if best and sc >= 50 else ("⚠️" if best else "❌")
        print(f"{flag} [{sc}] {x['name'][:42]}")
        print(f"    key={key[:38]} S{season} 候选{len(cands)}")
        if best:
            print(f"    → {best['name_cn']}  (bgm {best['id']})")
            print(f"      简介: {rec['plot'][:70]}")
        print()
    json.dump(out, open(f"{S}/meta_match_sample.json", "w"),
              ensure_ascii=False, indent=1)
    good = sum(1 for r in out if r.get("new_name") and r["score"] >= 50)
    print(f"样本 {len(out)}：高置信 {good}，低置信 "
          f"{sum(1 for r in out if r.get('new_name') and r['score'] < 50)}，"
          f"无匹配 {sum(1 for r in out if not r.get('new_name'))}")


if __name__ == "__main__":
    main()