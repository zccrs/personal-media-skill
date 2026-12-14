#!/usr/bin/env python3
"""Bangumi 中文元数据匹配 v2 —— 严格校验，宁缺勿错。

三个已知坑的修法：
 1) 季/クール 剥离要连量词一起吃掉（"第2クール" 不能残留 "第"）
 2) 副标题（·/・/- 之后的部分）必须吻合，否则 "百妖谱·京师篇" 会错配到 S1
 3)  distinctive token 必须有交集，否则 "Ave Mujica" 会错配到 "PICO"
输出三桶：confident / review / nomatch（nomatch 交给 AI 翻译）
"""
import json
import os
import re
import subprocess
import sys
import time
import unicodedata

PROXY = os.environ.get("LZC_PROXY", "http://169.254.107.18:8080/proxy/1")
BEARER = os.environ.get("LZC_PROXY_BEARER", "")
UA = "personal-media/1.0 (hermes)"
S = os.path.expanduser("~/.hermes/cache/scratch")


def bgm_search(keyword, limit=8):
    """⚠️ Bangumi 会瞬时限流返回空 data（实测批量前几条全 0 候选，
    单独重试同一关键词立刻正常）。空结果必须重试，否则会把好匹配误判为无匹配。"""
    body = json.dumps({"keyword": keyword, "filter": {"type": [2]}, "limit": limit})
    for attempt in range(4):
        p = subprocess.run(
            ["curl", "-s", "-m", "60", "-H", f"Proxy-Authorization: Bearer {BEARER}",
             "-H", "Content-Type: application/json", "-A", UA, "-X", "POST", "-d", body,
             f"{PROXY}/https://api.bgm.tv/v0/search/subjects"],
            capture_output=True, text=True)
        try:
            data = json.loads(p.stdout).get("data")
        except Exception:
            data = None
        if data:
            return data
        time.sleep(4 * (attempt + 1))
    return []


def norm(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    return re.sub(r"[\s\-–—_!！?？'\".,、。:：/\\()（）\[\]【】]+", "", s)


SEASON_PATTERNS = [
    r"第\s*[0-9一二三四五六七八九十]+\s*(?:期|季|部|クール|章)",
    r"第\s*[0-9一二三四五六七八九十]+\s*部分",
    r"[0-9]+\s*クール",
    r"(?:season|s)\s*[0-9]+",
    r"[0-9]+(?:nd|rd|th|st)\s+season",
    # 词序反过来的 "Second Season"（不带破折号也要能剥）
    r"(?:first|second|third|fourth|fifth|final)\s+season",
]
SEASON_RE = re.compile("(" + "|".join(SEASON_PATTERNS) + r")\s*$", re.I)


def strip_season(s):
    s = (s or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = SEASON_RE.sub("", s).strip()
        s = re.sub(r"[·・\-–—:：]\s*$", "", s).strip()   # 剥完留下的悬空分隔符
        s = re.sub(r"\s*第\s*$", "", s).strip()          # 悬空的 "第"
    return s


CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
          "八": 8, "九": 9, "十": 10}


def season_of(text):
    t = text or ""
    m = re.search(r"第\s*([0-9一二三四五六七八九十]+)\s*(?:期|季|部)", t)
    if m:
        v = m.group(1)
        return CN_NUM.get(v) or (int(v) if v.isdigit() else 1)
    m = re.search(r"(?:season|s)\s*([0-9]+)", t, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"([0-9]+)(?:nd|rd|th|st)\s+season", t, re.I)
    if m:
        return int(m.group(1))
    if re.search(r"second season", t, re.I):
        return 2
    if re.search(r"third season", t, re.I):
        return 3
    return 1


def subtitle(s):
    """取副标题（·・: 之后），用于区分同一系列的不同篇/章。"""
    m = re.search(r"[·・:：]\s*(.+)$", s or "")
    return m.group(1).strip() if m else ""


def toks(s):
    """distinctive 拉丁词（长度>=3），用于防止跨作品错配。"""
    return {w for w in re.findall(r"[a-z]{3,}", (s or "").lower())
            if w not in {"the", "and", "season", "part", "second", "third",
                         "first", "final", "movie", "tv", "ova", "ona"}}


def evaluate(base, sub, season, want_toks, c):
    nm, ncn = c.get("name") or "", c.get("name_cn") or ""
    if not ncn:
        return None
    nb, nn, nc = norm(base), norm(nm), norm(ncn)
    sc, why = 0, []
    if nb and (nb == nn or nb == nc):
        sc += 70; why.append("名称精确")
    elif nb and (nb in nn or nb in nc or nn in nb):
        sc += 40; why.append("名称包含")
    else:
        # 没有任何名称重叠 → distinctive token 必须覆盖过半，否则拒
        # （修坑3：Ave Mujica 只靠 bang/dream 两个系列词就能蒙到 PICO）
        ct = toks(nm) | toks(ncn)
        if want_toks and len(want_toks & ct) / len(want_toks) >= 0.5:
            sc += 15; why.append("token过半")
        else:
            return None
    cs = season_of(nm + " " + ncn)
    if cs == season:
        sc += 30; why.append(f"季吻合S{cs}")
    else:
        sc -= 45; why.append(f"季不符(候选S{cs}≠S{season})")
    if sub:                                   # ← 修坑2：京师篇
        if norm(sub) in norm(ncn) or norm(sub) in norm(nm):
            sc += 25; why.append("副标题吻合")
        else:
            sc -= 40; why.append("副标题缺失")
    if c.get("summary"):
        sc += 8
    return sc, why


def main():
    need = json.load(open(f"{S}/meta_need.json", encoding="utf-8"))
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else len(need)
    out = []
    for i, x in enumerate(need[:limit], 1):
        orig = x["orig"] or ""
        raw = orig or x["name"]
        base = strip_season(raw)
        sub = subtitle(raw)
        season = season_of(orig + " " + x["name"])
        wt = toks(raw)
        key = base or x["name"]
        cands = bgm_search(key)
        time.sleep(1.1)
        scored = []
        for c in cands:
            ev = evaluate(base, sub, season, wt, c)
            if ev:
                scored.append((ev[0], ev[1], c))
        scored.sort(key=lambda t: -t[0])
        rec = {"id": x["id"], "old_name": x["name"], "orig": orig,
               "key": key, "season": season, "subtitle": sub,
               "path": x.get("path"), "cands": len(cands)}
        if scored:
            sc, why, best = scored[0]
            rec.update(score=sc, why=why, bgm_id=best["id"],
                       new_name=best["name_cn"],
                       plot=(best.get("summary") or "").replace("\r", "").strip(),
                       bgm_name=best.get("name"))
            rec["bucket"] = "confident" if sc >= 80 else "review"
        else:
            rec["bucket"] = "nomatch"
        out.append(rec)
        if i % 20 == 0 or i == limit:
            print(f"  进度 {i}/{limit}", flush=True)
            json.dump(out, open(f"{S}/meta_match_all.json", "w"),
                      ensure_ascii=False, indent=1)
    json.dump(out, open(f"{S}/meta_match_all.json", "w"), ensure_ascii=False, indent=1)
    from collections import Counter
    print("分桶:", Counter(r["bucket"] for r in out))


if __name__ == "__main__":
    main()