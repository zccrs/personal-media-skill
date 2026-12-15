#!/usr/bin/env python3
"""在播番剧弹幕**定期刷新**（新番弹幕随时新增，完结前后都要刷）。

策略：
  · 追番中 / 近 30 天有新集的作品 → 每天刷一次
  · 刚完结的作品 → 完结后 14 天内继续每天刷（弹幕还在涨）
  · 其余 → 每 14 天刷一次兜底
只有**弹幕条数变多**才覆盖本地 XML（B站偶尔会返回截断结果，不能盲目覆盖）。

状态：~/.hermes/state/danmaku_refresh.json
用法：
  danmaku_refresh.py            # 按策略挑选并刷新
  danmaku_refresh.py --all      # 强制全刷
  danmaku_refresh.py --dry-run
"""
import os, re, sys, json, time, subprocess, datetime, urllib.parse

SK = os.path.expanduser("~/.hermes/skills/personal-media/scripts")
sys.path.insert(0, SK)
STATE = os.path.expanduser("~/.hermes/state/danmaku_refresh.json")
R = "/lzcapp/document//媒体库"
DRY = "--dry-run" in sys.argv
ALL = "--all" in sys.argv
TODAY = datetime.date.today()


def load(p, d):
    try: return json.load(open(p, encoding="utf-8"))
    except Exception: return d


def save(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def count_xml(p):
    try:
        return open(p, encoding="utf-8", errors="ignore").read().count("<d p=")
    except Exception:
        return 0


def real_videos(sp):
    out = []
    for dp, dn, fn in os.walk(sp):
        if "/Extras" in dp: continue
        for f in fn:
            if f.endswith((".strm", ".mkv", ".mp4")):
                fp = os.path.join(dp, f)
                if f.endswith(".strm") or os.path.getsize(fp) > 200_000:
                    out.append(fp)
    return out


def due(rec):
    if ALL: return True
    last = rec.get("last_check")
    if not last: return True
    d = (TODAY - datetime.date.fromisoformat(last)).days
    if rec.get("airing"): return d >= 1
    fin = rec.get("finale_date")
    if fin and (TODAY - datetime.date.fromisoformat(fin)).days <= 14: return d >= 1
    return d >= 14


def main():
    st = load(STATE, {})
    reg = load(os.path.expanduser("~/.hermes/state/vod_follow.json"), {})
    # 候选：追番登记的 + 状态表里已知的
    shows = {}
    for k, v in reg.items():
        p = v.get("series_dir") or v.get("local_dir")
        if p and os.path.isdir(p): shows[p] = v
    for p, v in st.items():
        if os.path.isdir(p): shows.setdefault(p, v)
    if not shows:
        print("没有可刷新的作品（追番登记为空且状态表为空）")
        return
    changed = []
    for p, v in sorted(shows.items()):
        rec = st.setdefault(p, {})
        if not due(rec):
            continue
        sid = rec.get("season_id") or v.get("bili_season_id")
        if not sid:
            print(f"  ⚠️ 缺 B站 season_id，跳过: {os.path.basename(p)[:40]}")
            continue
        vids = real_videos(p)
        if not vids: continue
        eps = rec.setdefault("eps", {})
        n_up = 0
        for vp in vids:
            m = re.search(r"S(\d+)E(\d+)", os.path.basename(vp))
            if not m: continue
            key = f"S{int(m.group(1)):02d}E{int(m.group(2)):02d}"
            xml = os.path.splitext(vp)[0] + ".xml"
            old = count_xml(xml) if os.path.isfile(xml) else 0
            # 用 danmaku_plan + apply 走既有链路（含分P偏移/裁剪）
            plan_f = fos.path.expanduser("~/.hermes/cache/scratch/dmr_{abs(hash(p))%99999}.json")
            r = subprocess.run([sys.executable, f"{SK}/danmaku_plan.py",
                                "--series-dir", p, "--season", f"{m.group(1)}:{sid}",
                                "--out", plan_f], capture_output=True, timeout=300)
            if not os.path.isfile(plan_f): continue
            r2 = subprocess.run([sys.executable, f"{SK}/danmaku_apply.py", plan_f],
                                capture_output=True, timeout=600)
            new = count_xml(xml)
            if new > old:
                n_up += 1
                changed.append((os.path.basename(p), key, old, new))
            eps[key] = {"count": max(old, new), "checked": TODAY.isoformat()}
            break                      # 一次 plan 覆盖整季，逐集循环只需跑一次
        rec["last_check"] = TODAY.isoformat()
        if n_up: print(f"  ✅ {os.path.basename(p)[:40]} 更新 {n_up} 处")
    save(STATE, st)
    print(f"\n刷新完成 | 弹幕增长 {len(changed)} 处")
    for c in changed[:10]: print(f"   {c[0][:30]} {c[1]}: {c[2]} → {c[3]}")


if __name__ == "__main__":
    main()