#!/usr/bin/env python3
"""Jellyfin 一站式同步钩子 —— 新视频上传网盘后调用。

为什么需要它：网盘是 FUSE 挂载，**没有可靠 inotify**，Jellyfin 的"实时监控"
不会发现新文件。必须用 API 主动触发刷新。

做四件事：
  1) 刷新（--name 单部优先，找不到则全库兜底）
  2) 等扫描结束
  3) 触发弹幕插件的「扫描媒体库匹配弹幕」任务
  4) 按首播季度重建「YYYY年M月新番」合集（新番自动归组）

用法：
  python jellyfin_sync.py --name "鬼灭之刃"     # 单部（追番下载完调这个）
  python jellyfin_sync.py --all                # 全库
  python jellyfin_sync.py --all --quiet        # cron 用：无变化不输出
  python jellyfin_sync.py --collections-only   # 只重建季度合集

退出码：0 正常 / 2 鉴权失败 / 3 服务不可达
"""
import argparse
import json
import re
import sys
import time
import urllib.parse
from collections import defaultdict

from jellyfin_client import Jellyfin

QUARTER = lambda m: 1 if m <= 3 else 4 if m <= 6 else 7 if m <= 9 else 10


def wait_scan(j, key="RefreshMediaLibrary", max_wait=900, log=print):
    t0 = time.time()
    while time.time() - t0 < max_wait:
        code, tasks = j._req("GET", "/ScheduledTasks")
        if code != 200 or not isinstance(tasks, list):
            return False
        st = next((x for x in tasks if x.get("Key") in (key, "RefreshLibrary", "RefreshMediaLibrary")), None)
        if st is None or st.get("State") != "Running":
            return True
        time.sleep(15)
    return False


def rebuild_collections(j, log=print):
    """按 PremiereDate 把剧集归入季度合集。已存在的合集只做增量追加。"""
    series = j.user_items(includeItemTypes="Series",
                          fields="PremiereDate,ProductionYear,Path")
    groups = defaultdict(list)
    skipped = []
    for s in series:
        pd = s.get("PremiereDate")
        if pd:
            y, m = int(pd[:4]), int(pd[5:7])
        else:
            # 兜底：路径里的「YYYY年-<季>季番」目录名（未开播新番 nfo 无 premiered）
            mt = re.search(r"(\d{4})年-(春|夏|秋|冬)季番", s.get("Path") or "")
            if mt:
                y = int(mt.group(1))
                m = {"春": 4, "夏": 7, "秋": 10, "冬": 1}[mt.group(2)]
            elif s.get("ProductionYear"):
                y, m = int(s["ProductionYear"]), 1
            else:
                skipped.append(s.get("Name"))
                continue
        groups[f"{y}年{QUARTER(m)}月新番"].append(s["Id"])

    code, vfs = j.libraries()
    lib = next((v.get("ItemId") for v in vfs if v.get("CollectionType") == "tvshows"), None)
    existing = {x.get("Name"): x["Id"] for x in j.user_items(includeItemTypes="BoxSet")}

    created, updated = [], []
    for name, ids in sorted(groups.items()):
        if name in existing:
            # 只加没进去的
            have = {x["Id"] for x in j.user_items(parentId=existing[name], recursive="false")}
            add = [i for i in ids if i not in have]
            if add:
                q = urllib.parse.urlencode({"ids": ",".join(add)})
                c, _ = j._req("POST", f"/Collections/{existing[name]}/Items?{q}")
                if c in (200, 204):
                    updated.append(f"{name}+{len(add)}")
        else:
            q = urllib.parse.urlencode({"name": name, "ids": ",".join(ids),
                                        "parentId": lib or "", "isLocked": "false"})
            c, _ = j._req("POST", f"/Collections?{q}")
            if c in (200, 204):
                created.append(name)
    if skipped:
        log(f"  无首播日期跳过: {skipped}")
    return created, updated


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", help="作品名（单部刷新，优先）")
    ap.add_argument("--all", action="store_true", help="全库刷新")
    ap.add_argument("--collections-only", action="store_true")
    ap.add_argument("--no-danmu", action="store_true")
    ap.add_argument("--quiet", action="store_true", help="无变化时不输出（cron 用）")
    a = ap.parse_args()

    lines = []
    log = lines.append if a.quiet else print

    j = Jellyfin()
    code, info = j.public_info()
    if code != 200:
        print(f"服务不可达 HTTP {code}: {str(info)[:120]}")
        return 3
    ok, msg = j.login()
    if not ok:
        print(f"鉴权失败: {msg}")
        return 2
    log(f"Jellyfin {info.get('Version')} 就绪")

    changed = False
    if not a.collections_only:
        if a.name:
            r = j.refresh_by_name(a.name)
            log(f"刷新 {a.name}: {r['action']} matched={r['matched']}")
        else:
            c, _ = j.refresh_all()
            log(f"全库刷新 HTTP {c}")
        wait_scan(j, log=log)
        log("扫描结束")
        changed = True

        if not a.no_danmu:
            c, tasks = j._req("GET", "/ScheduledTasks")
            task = next((x for x in tasks if x.get("Key") == "DanmuScanLibrary"), None)
            if task:
                c, _ = j._req("POST", f"/ScheduledTasks/Running/{task['Id']}")
                log(f"弹幕扫描触发 HTTP {c}")
                wait_scan(j, key="DanmuScanLibrary", max_wait=1200, log=log)
            else:
                log("未装弹幕插件（跳过）")

    created, updated = rebuild_collections(j, log=log)
    if created:
        log(f"新建季度合集: {created}")
    if updated:
        log(f"合集追加: {updated}")
    if created or updated:
        changed = True

    if a.quiet:
        if changed and (created or updated):
            print("\n".join(lines))
        # 纯刷新无合集变化 → 静默
    return 0


if __name__ == "__main__":
    sys.exit(main())