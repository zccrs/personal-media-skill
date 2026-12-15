#!/usr/bin/env python3
"""收藏即追番：Jellyfin 里标记「喜爱」的番 → 自动下载全部已播集 + 后续新集 → 落网盘带元数据。

判定追番的唯一信号：Jellyfin UserData.IsFavorite（视频端点❤即写入）。
下载源：蜜柑计划分集 RSS（多字幕组，按 quality.pick_best 择优）；nyaa 兜底。
交付：夸克网盘 /<USER_DIR>/视频/动漫/<剧名 (年) {tmdb-ID}>/Season NN/，带 NFO/海报。

用法:
  python vod_follow.py favorites          # 看当前收藏
  python vod_follow.py register           # 把收藏的点播条目登记为追番
  python vod_follow.py plan [--show KEY]  # 列出待下载集
  python vod_follow.py run [--limit N]    # 下载并落网盘（默认每次1集，稳）
  python vod_follow.py status
"""
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mikan  # noqa: E402
import netdisk  # noqa: E402
import vod_core  # noqa: E402
from jellyfin_client import Jellyfin  # noqa: E402

REG = "~/.hermes/state/vod_follow.json"
DL = "~/.hermes/state/vod_downloads.json"
STAGE = "~/.hermes/workspace/video_library_reorg/staging/vod"
VOD_MARK = "新番点播"
QUARK_ANIME = "/<USER_DIR>/视频/动漫"


def load(p, d):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return d


def save(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)


def favorites():
    j = Jellyfin()
    j.login()
    uid = j.user_id()
    c, d = j._req("GET", f"/Users/{uid}/Items?Filters=IsFavorite&Recursive=true"
                         "&Fields=Path,UserData,ProviderIds")
    if c != 200:
        print("读收藏 HTTP", c)
        return []
    return (d or {}).get("Items", [])


def register():
    """收藏的点播条目 → 追番登记。已在真实动漫库里的收藏也登记（补后续新集）。"""
    reg = load(REG, {})
    ph = load("~/.hermes/state/vod_requests.json", {})
    favs = favorites()
    added = []
    for it in favs:
        if it.get("Type") not in ("Series", "Movie"):
            continue
        name = it.get("Name") or ""
        path = str(it.get("Path") or "")
        key = re.sub(r"\s*\(\d{4}\).*", "", name).strip() or name
        if key in reg:
            continue
        # 找占位映射（拿 mikan_id / anilist_id / 季号）
        meta = {}
        for folder, m in ph.items():
            if folder.split(" (")[0] in name or name in folder:
                meta = m
                break
        season = 1
        ms = re.search(r"Season\s*(\d+)", path)
        if ms:
            season = int(ms.group(1))
        season = meta.get("season") or detect_season_name(name) or season
        reg[key] = {
            "name": name, "jellyfin_id": it.get("Id"),
            "mikan_id": meta.get("mikan_id"),
            "anilist_id": meta.get("anilist_id"),
            "tmdb_id": (it.get("ProviderIds") or {}).get("Tmdb") or meta.get("tmdb_id"),
            "season": season, "ep_offset": meta.get("ep_offset", 0),
            "in_vod": VOD_MARK in path,
            "registered": time.strftime("%F %T"),
            "downloaded": [], "cover": meta.get("cover", ""),
            "overview": meta.get("overview", ""),
        }
        added.append(key)
    save(REG, reg)
    if added:
        print("新登记追番：" + "、".join(added))
    else:
        print(f"无新增（已登记 {len(reg)} 部）")
    return reg


def detect_season_name(name):
    m = re.search(r"第\s*([一二三四五六七八九十\d]+)\s*[季期]", name)
    if m:
        z = m.group(1)
        zh = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5}
        return zh.get(z) or (int(z) if z.isdigit() else None)
    m = re.search(r"Season\s*(\d+)", name, re.I)
    return int(m.group(1)) if m else None


def mikan_episodes(rec):
    """取该番全部种子，按季内集号归组。

    ⚠️ 蜜柑同一番组里两种编号并存（实测青之箱S2）：
        沸班亚马/今晚月色真美 → 季内号 1..12
        LoliHouse/黒ネズミたち → 跨季绝对号 26..37（S1有25集）
    所以不能统一减偏移：超过本季总集数的才当绝对号减 offset。
    """
    mid = rec.get("mikan_id")
    if not mid:
        return {}
    rows = mikan.rss(mid)
    off = int(rec.get("ep_offset") or 0)
    sn = int(rec.get("season") or 1)
    total = int(rec.get("total_eps") or 0) or 26
    by_ep = {}
    for r in rows:
        t = r["title"]
        m = re.search(r"S(\d\d)E(\d{1,3})", t, re.I)
        if m:
            if int(m.group(1)) != sn:
                continue
            ep = int(m.group(2))
        else:
            absn = mikan.parse_episode(t)
            if absn is None:
                continue
            ep = absn - off if (off and absn > total) else absn
        if ep < 1 or ep > 200:
            continue
        c = vod_core.parse(t, seeders=r.get("seeders") or 1,
                           size=r.get("size"), url=r.get("torrent"),
                           source="mikan")
        # RSS 只给体积不给码率：按单集 24min 估算，供「同分辨率码率翻盘/ tiebreak」
        # 规则与通知对比明细使用（标 bitrate_est，展示时加 ~）。
        if c.get("size_bytes") and not c.get("bitrate_kbps"):
            c["duration_s"] = 1440
            c["bitrate_kbps"] = round(c["size_bytes"] * 8 / 1440 / 1000)
            c["bitrate_est"] = True
        c["magnet"] = r.get("magnet", "")
        c["pub"] = r.get("pub", "")
        by_ep.setdefault(ep, []).append(c)
    return by_ep


def plan(show=None, verbose=True):
    reg = load(REG, {})
    out = {}
    for key, rec in reg.items():
        if show and show not in key:
            continue
        if not rec.get("mikan_id"):
            if verbose:
                print(f"⚠️ {key}：未绑定蜜柑番组ID，需先绑定")
            continue
        by_ep = mikan_episodes(rec)
        have = set(rec.get("downloaded") or [])
        # 🔴 下载台账里已归位的集也算 have：否则 downloaded 永远为空，
        # 每轮 tick 会把全部集重新提交离线（实测发生过，整天反复重下）。
        mid = rec.get("mikan_id") or rec.get("anilist_id")
        pref = f"{mid}_{rec.get('season')}_"
        now = time.time()
        for k, v in load(DL, {}).items():
            if not k.startswith(pref):
                continue
            try:
                epn = int(k[len(pref):])
            except ValueError:
                continue
            if v.get("archived") or v.get("fulfilled"):
                have.add(epn)
            else:
                try:
                    started = time.mktime(time.strptime(
                        v.get("started", ""), "%Y-%m-%d %H:%M:%S"))
                    if now - started < 12 * 3600:
                        have.add(epn)  # 12h 内的在途任务不重复提交
                except Exception:
                    pass
        missing = sorted(e for e in by_ep if e not in have)
        out[key] = {"rec": rec, "by_ep": by_ep, "missing": missing}
        if verbose:
            print(f"《{rec['name']}》S{rec['season']:02d} 蜜柑{len(by_ep)}集 "
                  f"已下{len(have)} 待下{len(missing)}: {missing[:14]}")
    return out


def best_for(cands):
    """择优并保留完整对比明细。

    返回 (best, ranked)：
      best   = ranked[0][1]（最优候选 dict），无合格源时为 None
      ranked = vod_core.rank 的完整列表 [(score, cand, reasons), ...]，
               供通知/日志列出「对比了什么、因为什么选了哪个」。
    打分走 quality.score(cand, vod_core.prefs(), is_anime=True)：
    分辨率主导 → 同分辨率 10bit 优先 → 8bit 需高出 10000 kbps 才翻盘；中字 +400000。
    """
    ranked = vod_core.rank(cands, is_anime=True)
    return (ranked[0][1] if ranked else None), ranked


def fmt_rank_line(sc, c, why):
    """候选对比行：字幕组·分辨率·位深·码率·有无中字 + 得分理由。"""
    br = c.get("bitrate_kbps")
    brs = (f"~{br}kbps" if c.get("bitrate_est") else f"{br}kbps") if br else "?kbps"
    return (f"{c.get('group') or '?'} | {c.get('resolution') or '?'} "
            f"{c.get('bit_depth') or 8}bit | {brs} | "
            f"中字{'✓' if c.get('chinese_subs') else '✗'} | "
            f"{vod_core.human_size(c.get('size_bytes') or c.get('size'))} | "
            f"分{sc:.0f}({'/'.join(why) or '基础分'})")


def start_dl(rec, ep, cand, ranked=None):
    key = f"{rec.get('mikan_id') or rec.get('anilist_id')}_{rec['season']}_{ep}"
    d = os.path.join(STAGE, key)
    os.makedirs(d, exist_ok=True)
    src = cand.get("url") or cand.get("magnet")
    if src and src.startswith("http"):
        tp = os.path.join(d, "ep.torrent")
        cmd = ["curl", "-sL", "-m", "90", "-A", mikan.UA]
        if mikan.BEARER:
            cmd += ["-H", "Proxy-Authorization: Bearer " + mikan.BEARER]
        cmd += ["-o", tp, mikan.PROXY + "/" + src]
        subprocess.run(cmd, capture_output=True, timeout=120)
        if os.path.exists(tp) and os.path.getsize(tp) > 500:
            src = tp
        else:
            src = cand.get("magnet")
    if not src:
        return None
    # 默认走网盘离线（服务端拉取）。本地 aria2 对冷种可能只有 20KiB/s、ETA 数百小时，
    # 同样的种子 115 离线实测几分钟 100%。夸克官方 CLI 无离线命令，故离线落 115。
    import offline115
    r = offline115.submit(src)
    if not r.get("ok"):
        print(f"⚠️ 离线提交失败: {r.get('err') or r.get('resp')}")
        return None
    q = load(DL, {})
    q[key] = {"channel": "offline115", "hash": r.get("hash"), "cid": r.get("cid"),
              "dir": d, "ep": ep,
              "season": rec["season"], "show": rec["name"],
              "reg_key": next((k for k, v in load(REG, {}).items()
                               if v.get("jellyfin_id") == rec.get("jellyfin_id")), ""),
              "title": cand["title"], "size": cand.get("size"),
              "top3": [{"score": round(sc), "why": w,
                        "title": c.get("title"), "group": c.get("group"),
                        "resolution": c.get("resolution"),
                        "bit_depth": c.get("bit_depth"),
                        "bitrate_kbps": c.get("bitrate_kbps"),
                        "chinese_subs": c.get("chinese_subs"),
                        "size": c.get("size")}
                       for sc, c, w in (ranked or [])[:3]],
              "started": time.strftime("%F %T")}
    save(DL, q)
    return q[key]


def run(limit=0):
    """limit<=0 表示不限每轮集数（用户明确要求：离线下载不限量）。"""
    pl = plan(verbose=False)
    started = 0
    unlimited = limit <= 0
    for key, info in pl.items():
        for ep in info["missing"]:
            if not unlimited and started >= limit:
                break
            cand, ranked = best_for(info["by_ep"][ep])
            if not cand:
                print(f"⚠️ {key} E{ep:02d} 无合格源")
                continue
            d = start_dl(info["rec"], ep, cand, ranked=ranked)
            if d:
                started += 1
                print(f"📥 追番《{info['rec']['name']}》S{info['rec']['season']:02d}"
                      f"E{ep:02d} 开始下载\n   {cand['title'][:86]}\n"
                      f"   {cand.get('size')} | {cand['resolution']} "
                      f"{cand['bit_depth']}bit 中字={cand['chinese_subs']}")
                print(f"   对比 {len(ranked)} 个候选，前3：")
                for sc, c, w in ranked[:3]:
                    print("   · " + fmt_rank_line(sc, c, w))
        if not unlimited and started >= limit:
            break
    if not started:
        print("无待下载集")


def verify_complete(d):
    """下载完整性：无 .aria2 控制文件 + 有视频文件（尺寸不可信，falloc 会预分配）。"""
    vids, ctl = [], False
    for root, _, fs in os.walk(d):
        for f in fs:
            if f.endswith(".aria2"):
                ctl = True
            elif f.lower().endswith((".mkv", ".mp4")):
                vids.append(os.path.join(root, f))
    if ctl or not vids:
        return None
    return max(vids, key=os.path.getsize)


def episode_nfo(rec, ep, path):
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            "<episodedetails>\n"
            f"  <title>第{ep}集</title>\n"
            f"  <season>{rec['season']}</season>\n  <episode>{ep}</episode>\n"
            "</episodedetails>\n")


def show_nfo(rec):
    t = rec.get("name") or ""
    plot = (rec.get("overview") or "").strip()
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            "<tvshow>\n"
            f"  <title>{t}</title>\n"
            f"  <plot>{plot}</plot>\n"
            f"  <tmdbid>{rec.get('tmdb_id') or ''}</tmdbid>\n"
            "  <status>Continuing</status>\n"
            "</tvshow>\n")


def fulfill(limit=3):
    """把已下完的集整理进网盘动漫库（带 NFO/海报），撤掉占位，刷新 Jellyfin。"""
    reg = load(REG, {})
    q = load(DL, {})
    done = 0
    for key, v in list(q.items()):
        if done >= limit:
            break
        if v.get("fulfilled"):
            continue
        if v.get("channel") == "offline115":
            # 离线产物直接在网盘里，本地无文件 ⇒ 不能走「本地→上传」这条路。
            # 应在网盘内就地改名/归档（115 fs_rename/fs_move + 上传 NFO/海报）。
            import offline115
            if offline115.done(v.get("hash")):
                print(f"ℹ️ {v.get('show')} S{v.get('season'):02d}E{v.get('ep'):02d} "
                      f"离线已完成，产物在网盘 cid={v.get('cid')}，"
                      f"需走网盘内归档（不是本地上传）")
            continue
        vid = verify_complete(v.get("dir", ""))
        if not vid:
            continue
        rk = v.get("reg_key") or ""
        rec = reg.get(rk)
        if not rec:
            print(f"⚠️ {key} 找不到追番登记（reg_key={rk}），跳过")
            continue
        ep, sn = int(v["ep"]), int(v["season"])
        title = re.sub(r"\s*第[一二三四五六七八九十\d]+[季期].*", "", rec["name"]).strip()
        title = re.sub(r"\s*Season\s*\d+.*", "", title, flags=re.I).strip() or title
        year = rec.get("year") or ""
        tm = rec.get("tmdb_id") or ""
        folder = f"{title} ({year})" if year else title
        if tm:
            folder += " {tmdb-%s}" % tm
        base = f"{title} - S{sn:02d}E{ep:02d}"
        ext = os.path.splitext(vid)[1]
        # 1) 目标目录
        try:
            show_fid = netdisk.mkdir_path(f"{QUARK_ANIME}/{folder}")
            sea_fid = netdisk.mkdir_path(f"{QUARK_ANIME}/{folder}/Season {sn:02d}")
        except Exception as e:
            print(f"⚠️ 建目录失败 {folder}: {e}")
            continue
        # 2) 上传视频
        local = os.path.join(v["dir"], base + ext)
        if os.path.abspath(local) != os.path.abspath(vid):
            with open(vid, "rb") as fi, open(local, "wb") as fo:
                fo.write(fi.read())
        ok, txt, _ = netdisk.upload(local, sea_fid, desc="追番上传正片")
        if not ok:
            print(f"⚠️ 上传失败 {base}: {txt[-260:]}")
            continue
        # 3) 单集 NFO
        nfo = os.path.join(v["dir"], base + ".nfo")
        with open(nfo, "w", encoding="utf-8") as fh:
            fh.write(episode_nfo(rec, ep, local))
        netdisk.upload(nfo, sea_fid, desc="追番上传单集NFO")
        # 4) 剧集 NFO + 海报（仅首次）
        if not netdisk.find_child("tvshow.nfo", show_fid):
            snfo = os.path.join(v["dir"], "tvshow.nfo")
            with open(snfo, "w", encoding="utf-8") as fh:
                fh.write(show_nfo(rec))
            netdisk.upload(snfo, show_fid, desc="追番上传剧集NFO")
        if rec.get("cover") and not netdisk.find_child("poster.jpg", show_fid):
            cov = os.path.join(v["dir"], "poster.jpg")
            cmd = ["curl", "-sL", "-m", "90", "-A", mikan.UA, "-o", cov]
            if mikan.BEARER:
                cmd += ["-H", "Proxy-Authorization: Bearer " + mikan.BEARER]
            cmd.append(mikan.PROXY + "/" + rec["cover"])
            subprocess.run(cmd, capture_output=True, timeout=120)
            if os.path.exists(cov) and os.path.getsize(cov) > 5000:
                netdisk.upload(cov, show_fid, desc="追番上传海报")
        # 5) 记账
        dl = set(rec.get("downloaded") or [])
        dl.add(ep)
        rec["downloaded"] = sorted(dl)
        rec["year"] = year
        reg[rk] = rec
        save(REG, reg)
        v["fulfilled"] = time.strftime("%F %T")
        v["netdisk"] = f"{QUARK_ANIME}/{folder}/Season {sn:02d}/{base}{ext}"
        q[key] = v
        save(DL, q)
        done += 1
        print(f"✅ 《{rec['name']}》S{sn:02d}E{ep:02d} 已落网盘\n   {v['netdisk']}")
    if done:
        j = Jellyfin()
        j.login()
        print("刷新媒体库 HTTP", j._req("POST", "/Library/Refresh")[0])
    else:
        print("没有已完成待整理的下载")


def _norm(s):
    s = re.sub(r"第\s*[一二三四五六七八九十\d]+\s*[季期].*", "", str(s))
    s = re.sub(r"Season\s*\d+.*", "", s, flags=re.I)
    s = re.sub(r"\s*(第[一二三四五六七八九十\d]+部分|Part\s*\d+|Cour\s*\d+).*", "", s,
               flags=re.I)
    return re.sub(r"[\s·・:：!！?？\-—_/]+", "", s).lower()


def bind(show=None, mikan_id=None, offset=None, aliases=None):
    """把追番登记绑定到蜜柑番组ID。
    匹配链：Jellyfin ProviderIds.anilist → AniList 季度行 title_cn → 蜜柑中文名。
    跨语言（Blue Box ↔ 青之箱）靠别名表 aliases（config.vod.aliases）。
    """
    reg = load(REG, {})
    season_rows = []
    for p in ("~/.hermes/workspace/video_library_reorg/mikan_2026fall.json",):
        season_rows += load(p, [])
    al = load("~/.hermes/workspace/video_library_reorg/season_2026fall.json", [])
    al_by_id = {str(r.get("anilist_id")): r for r in al}
    alias = aliases or {}
    try:
        import yaml
        c = yaml.safe_load(open(os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "config.yaml"), encoding="utf-8")) or {}
        alias.update((c.get("vod") or {}).get("aliases") or {})
    except Exception:
        pass
    changed = []
    for key, rec in reg.items():
        if show and show not in key:
            continue
        if mikan_id:
            rec["mikan_id"] = str(mikan_id)
            if offset is not None:
                rec["ep_offset"] = int(offset)
            changed.append(f"{key}→{mikan_id}")
            reg[key] = rec
            continue
        if rec.get("mikan_id"):
            continue
        cands = []
        aid = str(rec.get("anilist_id") or "")
        row = al_by_id.get(aid)
        names = [rec.get("name", "")]
        if row:
            names += [row.get("title_cn"), row.get("title_jp"), row.get("title_romaji")]
            rec["year"] = (row.get("start") or {}).get("year") or rec.get("year")
            rec["total_eps"] = row.get("episodes")
            rec["cover"] = rec.get("cover") or row.get("cover")
            rec["overview"] = rec.get("overview") or row.get("overview") or ""
        for n in list(names):
            if n and n in alias:
                names.append(alias[n])
        norms = {_norm(n) for n in names if n}
        for mr in season_rows:
            mn = _norm(mr["name_cn"])
            if not mn:
                continue
            if any(mn == x or (len(x) > 2 and (mn in x or x in mn)) for x in norms):
                cands.append(mr)
        if len(cands) == 1:
            rec["mikan_id"] = cands[0]["mikan_id"]
            rec["cover"] = rec.get("cover") or cands[0].get("cover")
            changed.append(f"{key}→{cands[0]['mikan_id']}({cands[0]['name_cn']})")
        elif cands:
            print(f"⚠️ {key} 多个候选：{[(c['mikan_id'], c['name_cn']) for c in cands[:4]]}")
        else:
            print(f"⚠️ {key} 蜜柑未匹配（可 --mikan <id> 手动绑，或加别名）")
        reg[key] = rec
    save(REG, reg)
    for c in changed:
        print("绑定", c)
    return reg


def status():
    reg = load(REG, {})
    q = load(DL, {})
    print(f"追番 {len(reg)} 部｜下载任务 {len(q)}")
    for k, v in reg.items():
        print(f"  《{v['name']}》S{v['season']:02d} mikan={v.get('mikan_id')} "
              f"已下{len(v.get('downloaded') or [])}集")
    for k, v in q.items():
        if v.get("channel") == "offline115":
            # 离线任务：进度只认服务端 percentDone + pick_code，本地没有文件
            import offline115
            t = offline115.find(v.get("hash"))
            if t is None:
                st = "服务端查不到任务"
            else:
                pct = t.get("percentDone")
                st = ("已下完" if offline115.done(v.get("hash"))
                      else f"离线中 {pct}%")
            print(f"  [{st}] {v.get('show')} S{v.get('season'):02d}E{v.get('ep'):02d} "
                  f"{v.get('size')} hash={str(v.get('hash'))[:12]}")
            continue
        # 旧本地任务（历史遗留，不再新建）
        alive = False
        try:
            os.kill(int(v.get("pid", 0)), 0)
            alive = True
        except Exception:
            pass
        ctl = any(f.endswith(".aria2") for _, _, fs in os.walk(v.get("dir", ""))
                  for f in fs)
        vids = [f for _, _, fs in os.walk(v.get("dir", "")) for f in fs
                if f.lower().endswith((".mkv", ".mp4"))]
        st = "下载中" if alive and ctl else ("已下完" if vids and not ctl else "未完成")
        print(f"  [{st}] {v.get('show')} S{v.get('season'):02d}E{v.get('ep'):02d} "
              f"{v.get('size')} pid={v.get('pid')}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "favorites":
        fs = favorites()
        print(f"当前收藏 {len(fs)} 项")
        for it in fs:
            print(f"  {it.get('Type')} {it.get('Name')} | {str(it.get('Path'))[-60:]}")
    elif cmd == "register":
        register()
    elif cmd == "plan":
        show = None
        if "--show" in sys.argv:
            show = sys.argv[sys.argv.index("--show") + 1]
        plan(show)
    elif cmd == "run":
        n = 1
        if "--limit" in sys.argv:
            n = int(sys.argv[sys.argv.index("--limit") + 1])
        run(n)
    elif cmd == "bind":
        kw = {}
        if "--show" in sys.argv:
            kw["show"] = sys.argv[sys.argv.index("--show") + 1]
        if "--mikan" in sys.argv:
            kw["mikan_id"] = sys.argv[sys.argv.index("--mikan") + 1]
        if "--offset" in sys.argv:
            kw["offset"] = int(sys.argv[sys.argv.index("--offset") + 1])
        bind(**kw)
    elif cmd == "fulfill":
        n = 3
        if "--limit" in sys.argv:
            n = int(sys.argv[sys.argv.index("--limit") + 1])
        fulfill(n)
    else:
        status()