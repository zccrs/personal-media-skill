#!/usr/bin/env python3
"""本机 Emby（懒猫 cloud.lazycat.app.embysingle）**管理**客户端：建库/改路径/扫库。

区别于 emby_client.py —— 那个是**外部片源**适配器（duof.tapcloud.cc，只读搜索/下载）。

⚠️ 地址必须走**内部 service 域名**：
    http://server.cloud.lazycat.app.embysingle.lzcapp:8096
子域名是 embysingle，但 manifest routes 里的 service 名是 `server`；
写成 emby. / embysingle. 开头都连不上（HTTP 000）。
应用是 network_mode: host，所以 http://192.168.3.20:8096 也通。

⚠️ 鉴权头是 `X-Emby-Token`。API key 由用户放在
   /lzcapp/document//emby_key.txt（32位）。本模块只读，绝不打印。

⚠️ 这个 Emby 构建**没有 QuickConnect**（/emby/QuickConnect/* 全 404），
   微信/API 会话里 browser_vault_save_login 也返回 prompt_unavailable
   ⇒ 拿不到 key 时只能请用户自己在 Emby 后台建 API 密钥并写进上面那个文件。

用法：
    from emby_local_client import EmbyLocal
    e = EmbyLocal()
    for x in e.libraries(): print(x["Name"], x["Locations"])
"""
import json
import urllib.error
import urllib.parse
import urllib.request

KEY_FILE = "/lzcapp/document//emby_key.txt"
BASE = "http://server.cloud.lazycat.app.embysingle.lzcapp:8096"


def load_key(path=KEY_FILE):
    raw = open(path, encoding="utf-8").read().strip()
    if raw.startswith("{"):
        d = json.loads(raw)
        raw = d.get("key") or d.get("api_key") or d.get("token") or ""
    elif "=" in raw and "\n" not in raw:
        raw = raw.split("=", 1)[1].strip()
    return raw.strip().strip('"').strip("'")


class EmbyLocal:
    def __init__(self, base=BASE, key=None):
        self.base = base.rstrip("/")
        self.key = key or load_key()

    def _req(self, method, path, body=None, params=None, timeout=90):
        url = self.base + path
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        data = None
        headers = {"X-Emby-Token": self.key, "Accept": "application/json"}
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                try:
                    return r.status, json.loads(raw) if raw else None
                except Exception:
                    return r.status, raw.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")[:300]
        except Exception as e:
            return 0, str(e)[:200]

    def info(self):
        return self._req("GET", "/emby/System/Info")

    def libraries(self):
        c, d = self._req("GET", "/emby/Library/VirtualFolders")
        return d if c == 200 and isinstance(d, list) else []

    def ls(self, path, files=False):
        c, d = self._req("GET", "/emby/Environment/DirectoryContents",
                         params={"path": path, "IncludeFiles": str(files).lower(),
                                 "IncludeDirectories": "true"})
        return [x["Name"] for x in d] if c == 200 and isinstance(d, list) else d

    def add_path(self, name, path, refresh=False, guid=None):
        """⚠️ Emby 的 add/update path 需要库的 **Guid**（VirtualFolders 里的 `Guid`），
        只传 Name 会报 500 `Unrecognized Guid format.`；`Id`/`ItemId` 是数字，不是 Guid。"""
        body = {"Name": name, "PathInfo": {"Path": path}, "RefreshLibrary": refresh}
        if guid:
            body["Id"] = guid
        return self._req("POST", "/emby/Library/VirtualFolders/Paths", body=body)

    def update_path(self, name, old_path, new_path, guid, refresh=False):
        body = {"Id": guid, "Name": name,
                "PathInfo": {"Path": old_path, "NetworkPath": new_path},
                "RefreshLibrary": refresh}
        return self._req("POST", "/emby/Library/VirtualFolders/Paths/Update", body=body)

    def remove_path(self, name, path, refresh=False, guid=None):
        p = {"name": name, "path": path, "refreshLibrary": str(refresh).lower()}
        if guid:
            p["id"] = guid
        return self._req("DELETE", "/emby/Library/VirtualFolders/Paths", params=p)

    def create_library(self, name, ctype, paths, refresh=False):
        qs = urllib.parse.urlencode({"name": name, "collectionType": ctype,
                                     "refreshLibrary": str(refresh).lower()})
        qs += "".join("&paths=" + urllib.parse.quote(p, safe="") for p in paths)
        return self._req("POST", "/emby/Library/VirtualFolders?" + qs, body={})

    def delete_library(self, name, refresh=False, guid=None):
        p = {"name": name, "refreshLibrary": str(refresh).lower()}
        if guid:
            p["id"] = guid
        return self._req("DELETE", "/emby/Library/VirtualFolders", params=p)

    def set_options(self, name, options):
        return self._req("POST", "/emby/Library/VirtualFolders/LibraryOptions",
                         body={"Id": name, "LibraryOptions": options})

    def refresh_all(self):
        return self._req("POST", "/emby/Library/Refresh")

    def users(self):
        c, d = self._req("GET", "/emby/Users")
        return d if c == 200 and isinstance(d, list) else []

    def items(self, parent_id=None, include=None, limit=None, user_id=None,
              fields=None, recursive=True):
        p = {"Recursive": str(recursive).lower()}
        if parent_id:
            p["ParentId"] = parent_id
        if include:
            p["IncludeItemTypes"] = include
        if limit:
            p["Limit"] = limit
        if user_id:
            p["userId"] = user_id
        if fields:
            p["Fields"] = fields
        c, d = self._req("GET", "/emby/Items", params=p)
        return d if c == 200 else {"Items": [], "_err": d}


if __name__ == "__main__":
    e = EmbyLocal()
    c, d = e.info()
    print("Emby", d.get("Version"), "| ServerName:", d.get("ServerName"))
    for x in e.libraries():
        print(f"  {x['Name']} | {x.get('CollectionType')} | {x.get('Locations')}")