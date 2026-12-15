#!/usr/bin/env python3
"""追番通知（4 段式，避免刷屏）。

用户口径：
  1) 收到追番 → 通知一次
  2) 选好片源 → 通知一次，**说明对比了什么、为什么选它**
  3) 批量下载完成 → 通知一次
  4) 后续新集 → 通知一次，多集**合并**成一条
  5) 遇到解决不了的错误 → 明确请用户决策

状态：~/.hermes/state/vod_notify.json（记录每部剧已发过哪些阶段）
用法：
  vod_notify.py            # 产出本轮该发的消息（无内容则不输出，cron 静默）
  vod_notify.py --dry-run
"""
import os, sys, json, time, datetime

SK = "~/.hermes/skills/personal-media/scripts"
sys.path.insert(0, SK)
import vod_core  # noqa
import vod_follow as VF  # noqa

ST = "~/.hermes/state/vod_notify.json"
DRY = "--dry-run" in sys.argv


def load(p, d):
    try: return json.load(open(p, encoding="utf-8"))
    except Exception: return d


def save(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def fmt_cand(c):
    sz = vod_core.human_size(c.get("size_bytes") or c.get("size"))
    br = c.get("bitrate_kbps")
    brs = (f"~{br}k" if c.get("bitrate_est") else f"{br}k") if br else "?k"
    return (f"{c.get('group') or '?'} | {c.get('resolution')} "
            f"{c.get('bit_depth')}bit | {brs} | "
            f"中字{'✓' if c.get('chinese_subs') else '✗'} | {sz}")


def main():
    st = load(ST, {})
    reg = load(VF.REG, {})
    dl = load(VF.DL, {})
    msgs = []

    # ── 阶段1：收到追番 ─────────────────────────────
    for k, v in reg.items():
        s = st.setdefault(k, {"name": v.get("name"), "stages": {}})
        if not s["stages"].get("registered"):
            msgs.append(f"🆕 已收到追番《{v.get('name')}》"
                        f"S{v.get('season', 1):02d}，开始找片源。")
            s["stages"]["registered"] = time.strftime("%F %T")

    # ── 阶段2：选定片源（含对比明细）─────────────────
    try:
        pl = VF.plan(verbose=False)
    except Exception as ex:
        pl = {}
        msgs.append(f"⚠️ 追番取片源失败，需要你决定怎么处理：{str(ex)[:120]}")
    for k, info in pl.items():
        s = st.setdefault(k, {"name": info["rec"].get("name"), "stages": {}})
        miss = info.get("missing") or []
        if not miss or s["stages"].get("selected"):
            continue
        ep = miss[0]
        cands = info["by_ep"].get(ep) or []
        # 与下载走同一条择优链路：best_for 返回 (best, 完整ranked)
        best, ranked = VF.best_for(cands)
        if not ranked:
            msgs.append(f"⚠️《{info['rec'].get('name')}》E{ep:02d} 没有合格片源，"
                        f"要不要换来源/降低要求？请你定。")
            continue
        sc, best, why = ranked[0]
        lines = [f"🎯《{info['rec'].get('name')}》已选定片源"
                 f"（待下 {len(miss)} 集，以 E{ep:02d} 为例）",
                 f"   对比 {len(cands)} 个候选，前 3："]
        for _, c, w in ranked[:3]:
            lines.append(f"   · {fmt_cand(c)}  ← {'/'.join(w) or '基础分'}")
        lines.append(f"   ✅ 选：{best.get('title', '')[:70]}")
        why_txt = "、".join(why) or "综合最优"
        if len(ranked) > 1:
            def _h(c):
                try: return int((c.get("resolution") or "0x0").split("x")[-1])
                except Exception: return 0
            if _h(best) > _h(ranked[1][1]):
                why_txt = f"分辨率主导({_h(best)}p＞{_h(ranked[1][1])}p)、" + why_txt
        lines.append(f"   理由：{why_txt}"
                     f"（同分辨率下 10bit 优先；8bit 需码率大幅领先才翻盘；~为按24min估算码率）")
        msgs.append("\n".join(lines))
        s["stages"]["selected"] = time.strftime("%F %T")
        s["batch_eps"] = sorted(miss)

    # ── 阶段3/4：下载完成 ───────────────────────────
    done_by_show = {}
    for key, v in dl.items():
        if v.get("archived") or v.get("netdisk"):
            done_by_show.setdefault(v.get("reg_key") or v.get("show"), []).append(v)
    for k, items in done_by_show.items():
        s = st.setdefault(k, {"name": items[0].get("show"), "stages": {}})
        eps = sorted({int(v.get("ep", 0)) for v in items})
        if not s["stages"].get("batch_done"):
            base = set(s.get("batch_eps") or [])
            if base and base.issubset(set(eps)):
                gb = sum(float(v.get("size_gb") or 0) for v in items)
                msgs.append(f"✅《{s.get('name')}》批量下载完成："
                            f"{len(base)} 集已入库"
                            + (f"，约 {gb:.1f} GB" if gb else "") + "。")
                s["stages"]["batch_done"] = time.strftime("%F %T")
                s["notified_eps"] = eps
            elif not base and eps:
                # 无蜜柑选定记录（如网盘分享直接点亮的新集）：按新集通知
                rng = (f"E{min(eps):02d}" if len(eps) == 1
                       else f"E{min(eps):02d}–E{max(eps):02d}")
                msgs.append(f"🆕《{s.get('name')}》新集入库：{rng}"
                            f"（{len(eps)} 集）。")
                s["stages"]["batch_done"] = time.strftime("%F %T")
                s["notified_eps"] = eps
        else:
            known = set(s.get("notified_eps") or [])
            new = [e for e in eps if e not in known]
            if new:
                # 合并成一条，避免每集刷屏
                rng = f"E{min(new):02d}" if len(new) == 1 else f"E{min(new):02d}–E{max(new):02d}"
                msgs.append(f"🆕《{s.get('name')}》新集入库：{rng}（{len(new)} 集）。")
                s["notified_eps"] = eps

    if not DRY:
        save(ST, st)
    out = "\n\n".join(msgs).strip()
    if out:
        print(out)


if __name__ == "__main__":
    main()