#!/usr/bin/env python3
"""Jellyfin 媒体服务器客户端 —— 供 personal-media 技能调用。

用途：
  1) 新视频上传网盘后，主动触发 Jellyfin 刷新（FUSE 挂载没有 inotify，
     实时监控不可靠，必须 API 主动触发）
  2) 建媒体库 / 应用关键设置（关实时监控、关元数据写盘、优先本地 NFO）
  3) 装 danmu 弹幕插件

连接信息从 config.yaml 的 jellyfin 段读取，不硬编码、不入 GitHub。

⚠️ 走内部域名（http://<service>.<package>.lzcapp:8096），外网域名会被
   懒猫 SSO 拦成 307。内部域名已实测可达（对照组 anirss 返回 200）。

用法：
  python jellyfin_client.py probe                 # 探测服务是否就绪
  python jellyfin_client.py refresh --name "山田"  # 刷新单部（优选）
  python jellyfin_client.py refresh --all         # 全库刷新（兜底）
  python jellyfin_client.py libraries             # 列媒体库
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE = os.environ.get("JELLYFIN_URL", "")  # 个人地址写 config.yaml 的 jellyfin.base_url
CLIENT_HDR = (
    'MediaBrowser Client="personal-media", Device="hermes", '
    'DeviceId="personal-media-hermes", Version="1.0.0"'
)


def load_cfg():
    """从技能 config.yaml 读 jellyfin 段（无 yaml 库时退化为环境变量）。"""
    cfg = {}
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config.yaml")
    try:
        import yaml  # hermes-agent venv 有 yaml

        with open(os.path.normpath(path), encoding="utf-8") as f:
            cfg = (yaml.safe_load(f) or {}).get("jellyfin") or {}
    except Exception:
        cfg = {}
    return {
        "base_url": os.environ.get("JELLYFIN_URL") or cfg.get("base_url") or DEFAULT_BASE,
        "api_key": os.environ.get("JELLYFIN_API_KEY") or cfg.get("api_key") or "",
        "username": os.environ.get("JELLYFIN_USER") or cfg.get("username") or "",
        "password": os.environ.get("JELLYFIN_PASS") or cfg.get("password") or "",
    }


class Jellyfin:
    def __init__(self, base_url=None, api_key=None, username=None, password=None):
        c = load_cfg()
        self.base = (base_url or c["base_url"]).rstrip("/")
        self.token = api_key or c["api_key"]
        self.username = username or c["username"]
        self.password = password or c["password"]

    def _req(self, method, path, body=None, auth=True, timeout=40):
        url = self.base + path
        data = json.dumps(body).encode() if body is not None else None
        hdr = {
            "User-Agent": "personal-media/1.0",
            "Accept": "application/json",
            "Authorization": CLIENT_HDR + (f', Token="{self.token}"' if auth and self.token else ""),
        }
        if data:
            hdr["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=hdr, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw[:1] in (b"{", b"[") else raw.decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")[:300]
        except Exception as e:
            return 0, str(e)

    # --- 基础 ---
    def public_info(self):
        """免鉴权探测：服务活着就返回版本信息。"""
        return self._req("GET", "/System/Info/Public", auth=False)

    def login(self):
        if self.token:
            return True, "已有 api_key"
        if not self.username:
            return False, "未配置 api_key 或 username"
        code, r = self._req(
            "POST", "/Users/AuthenticateByName",
            {"Username": self.username, "Pw": self.password}, auth=False,
        )
        if code == 200 and isinstance(r, dict) and r.get("AccessToken"):
            self.token = r["AccessToken"]
            return True, "登录成功"
        return False, f"登录失败 HTTP {code}: {str(r)[:160]}"

    # --- 用户上下文 ---
    def user_id(self, name=None):
        """⚠️ API key 没有用户上下文，/Items 必须显式带 userId，否则只返回 Playlists。"""
        if getattr(self, "_uid", None):
            return self._uid
        code, r = self._req("GET", "/Users")
        if code == 200 and isinstance(r, list) and r:
            pick = next((x for x in r if name and x.get("Name") == name), r[0])
            self._uid = pick["Id"]
            return self._uid
        return None

    def user_items(self, **params):
        uid = self.user_id()
        params.setdefault("recursive", "true")
        params["userId"] = uid
        code, r = self._req("GET", f"/Users/{uid}/Items?{urllib.parse.urlencode(params)}")
        return r.get("Items", []) if isinstance(r, dict) else []

    # --- 媒体库 ---
    def libraries(self):
        return self._req("GET", "/Library/VirtualFolders")

    def add_library(self, name, path, collection_type="tvshows"):
        q = urllib.parse.urlencode(
            {"name": name, "collectionType": collection_type, "refreshLibrary": "false"}
        )
        return self._req("POST", f"/Library/VirtualFolders?{q}", {"LibraryOptions": {"PathInfos": [{"Path": path}]}})

    def harden_library(self, folder_id):
        """关键设置：FUSE 挂载必须关实时监控 + 禁止往网盘写元数据。"""
        opts = {
            "EnableRealtimeMonitor": False,      # FUSE 无可靠 inotify
            "SaveLocalMetadata": False,          # 我们已有 NFO，且 FUSE 写会 Errno 22
            "MetadataSavers": [],                # 不写 NFO 到媒体目录
            "EnablePhotos": False,
            "PreferredMetadataLanguage": "zh-CN",
            "MetadataCountryCode": "CN",
        }
        return self._req("POST", "/Library/VirtualFolders/LibraryOptions",
                         {"Id": folder_id, "LibraryOptions": opts})

    # --- 刷新（核心：新视频入库触发）---
    def find_item(self, name, item_type="Series"):
        """按名字找条目。必须走 user_items（带 userId），否则 API key 查不到内容。"""
        return self.user_items(searchTerm=name, includeItemTypes=item_type,
                               fields="Path", limit="10")

    def refresh_item(self, item_id):
        """只刷这一部 —— 库大时远比全库扫描快。"""
        q = urllib.parse.urlencode(
            {"recursive": "true", "metadataRefreshMode": "Default",
             "imageRefreshMode": "Default", "replaceAllMetadata": "false",
             "replaceAllImages": "false"}
        )
        return self._req("POST", f"/Items/{item_id}/Refresh?{q}")

    def refresh_all(self):
        return self._req("POST", "/Library/Refresh")

    def refresh_by_name(self, name):
        """给看门狗用：上传完新集后按作品名刷新。"""
        items = self.find_item(name)
        if not items:
            # 新作品还没入库 → 只能全库扫描让它被发现
            code, r = self.refresh_all()
            return {"matched": 0, "action": "full_scan", "code": code}
        results = []
        for it in items:
            code, _ = self.refresh_item(it["Id"])
            results.append({"id": it["Id"], "name": it.get("Name"), "code": code})
        return {"matched": len(items), "action": "item_refresh", "results": results}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["probe", "libraries", "refresh", "login"])
    ap.add_argument("--name")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    j = Jellyfin()

    if a.cmd == "probe":
        code, r = j.public_info()
        print(f"HTTP {code}")
        if isinstance(r, dict):
            print(f"  ServerName: {r.get('ServerName')}  Version: {r.get('Version')}")
        else:
            print(f"  {str(r)[:200]}")
        return 0 if code == 200 else 1

    ok, msg = j.login()
    if not ok:
        print(f"AUTH FAIL: {msg}")
        return 2

    if a.cmd == "login":
        print(msg)
    elif a.cmd == "libraries":
        code, r = j.libraries()
        print(f"HTTP {code}")
        if isinstance(r, list):
            for f in r:
                print(f"  {f.get('Name')}  type={f.get('CollectionType')}  paths={f.get('Locations')}")
        else:
            print(str(r)[:300])
    elif a.cmd == "refresh":
        if a.all:
            code, r = j.refresh_all()
            print(f"full refresh HTTP {code}")
        elif a.name:
            print(json.dumps(j.refresh_by_name(a.name), ensure_ascii=False, indent=1))
        else:
            print("需要 --name 或 --all")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())