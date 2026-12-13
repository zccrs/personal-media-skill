#!/usr/bin/env python3
"""Emby / Jellyfin source adapter with graceful degradation.

Design rules:
- OPTIONAL source: every public method returns None/[] on any failure and never
  raises, so an expired or unreachable server can never block a download.
- Honors `expires` (YYYY-MM-DD): after that date the source auto-disables.
- Auth: prefer api_key; else username/password via AuthenticateByName.
- Download: /Videos/{id}/stream?static=true returns the ORIGINAL file (no
  transcoding) even when the account's content-download permission is off.
- .strm items are cloud pointers: read the pointer URL instead of bytes.

Config: see config.example.yaml -> sources.emby
"""
import json, os, ssl, datetime, urllib.request, urllib.parse

_UA_DEFAULT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "Chrome/120.0 Safari/537.36")


class EmbyClient:
    def __init__(self, cfg: dict):
        self.cfg = cfg or {}
        self.url = (self.cfg.get("url") or "").rstrip("/")
        self.client = self.cfg.get("client", "Emby Web")
        self.ua = self.cfg.get("user_agent", _UA_DEFAULT)
        self.token = self.cfg.get("api_key") or ""
        self.uid = self.cfg.get("user_id") or ""
        self.proxy = self.cfg.get("proxy") or ""
        self._ctx = ssl.create_default_context()
        self._disabled_reason = None

    # -- availability -------------------------------------------------------
    def available(self) -> bool:
        if not self.cfg.get("enabled", True):
            self._disabled_reason = "disabled in config"; return False
        exp = self.cfg.get("expires")
        if exp:
            try:
                if datetime.date.today() > datetime.date.fromisoformat(exp):
                    self._disabled_reason = f"expired {exp}"; return False
            except ValueError:
                pass
        if not self.url:
            self._disabled_reason = "no url"; return False
        return True

    @property
    def disabled_reason(self):
        return self._disabled_reason

    # -- low-level ----------------------------------------------------------
    def _headers(self, auth=False):
        h = {"User-Agent": self.ua}
        if self.token:
            h["X-Emby-Token"] = self.token
        if auth:
            h["X-Emby-Authorization"] = (
                f'MediaBrowser Client="{self.client}", Device="personal-media", '
                f'DeviceId="personal-media-01", Version="1.0.0"')
            h["Content-Type"] = "application/json"
        return h

    def _open(self, req, timeout=30):
        if self.proxy:
            handler = urllib.request.ProxyHandler({"http": self.proxy, "https": self.proxy})
            opener = urllib.request.build_opener(handler, urllib.request.HTTPSHandler(context=self._ctx))
            return opener.open(req, timeout=timeout)
        return urllib.request.urlopen(req, timeout=timeout, context=self._ctx)

    def _get(self, path, timeout=30):
        req = urllib.request.Request(self.url + path, headers=self._headers())
        return json.load(self._open(req, timeout))

    # -- auth ---------------------------------------------------------------
    def authenticate(self) -> bool:
        if not self.available():
            return False
        if self.token and self.uid:
            return True
        if self.token:
            try:
                u = self._get("/emby/Auth/Keys")  # may fail; fall through
            except Exception:
                pass
        user, pw = self.cfg.get("username"), self.cfg.get("password")
        if not (user and pw):
            self._disabled_reason = "no api_key and no username/password"; return False
        try:
            body = json.dumps({"Username": user, "Pw": pw}).encode()
            req = urllib.request.Request(self.url + "/emby/Users/AuthenticateByName",
                                         data=body, headers=self._headers(auth=True))
            d = json.load(self._open(req))
            self.token = d.get("AccessToken", "")
            self.uid = (d.get("User") or {}).get("Id", "")
            return bool(self.token)
        except Exception as e:
            self._disabled_reason = f"auth failed: {e}"; return False

    # -- browse -------------------------------------------------------------
    def search(self, term, types="Series,Movie", limit=20):
        if not (self.available() and self.authenticate()):
            return []
        try:
            q = urllib.parse.quote(term)
            d = self._get(f"/emby/Items?Recursive=true&SearchTerm={q}"
                          f"&IncludeItemTypes={types}&Limit={limit}&Fields=MediaSources,ProductionYear")
            return d.get("Items", [])
        except Exception as e:
            self._disabled_reason = f"search failed: {e}"; return []

    def episodes(self, series_id):
        if not (self.available() and self.authenticate()):
            return []
        try:
            d = self._get(f"/emby/Shows/{series_id}/Episodes?userId={self.uid}"
                          f"&Fields=MediaSources,Path")
            return d.get("Items", [])
        except Exception:
            return []

    def media_info(self, item):
        """Extract video stream facts from an item dict (needs MediaSources)."""
        out = []
        for ms in item.get("MediaSources", []) or []:
            info = {"path": ms.get("Path"), "container": ms.get("Container"),
                    "size": ms.get("Size"), "bitrate": ms.get("Bitrate")}
            for st in ms.get("MediaStreams", []) or []:
                if st.get("Type") == "Video":
                    info.update(width=st.get("Width"), height=st.get("Height"),
                                codec=st.get("Codec"), bit_depth=st.get("BitDepth"),
                                video_bitrate=st.get("BitRate"),
                                hdr=(st.get("VideoRange") == "HDR"))
            out.append(info)
        return out

    # -- download -----------------------------------------------------------
    def download(self, item_id, dest, chunk=1 << 20):
        """Stream the ORIGINAL file to dest. Returns bytes written, or None.

        Uses static=true (no transcode). For .strm items returns the pointer URL
        string instead (caller decides how to fetch the underlying cloud file).
        """
        if not (self.available() and self.authenticate()):
            return None
        try:
            # detect strm via item info
            it = self._get(f"/emby/Users/{self.uid}/Items/{item_id}")
            srcs = it.get("MediaSources", []) or []
            if srcs and (srcs[0].get("Container") == "strm"):
                # read pointer content
                req = urllib.request.Request(
                    self.url + f"/emby/Items/{item_id}/Download?api_key={self.token}",
                    headers=self._headers())
                try:
                    return self._open(req).read().decode("utf-8", "ignore").strip()
                except Exception:
                    return None
            req = urllib.request.Request(
                self.url + f"/emby/Videos/{item_id}/stream?static=true&api_key={self.token}",
                headers=self._headers())
            resp = self._open(req, timeout=120)
            os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
            n = 0
            with open(dest, "wb") as f:
                while True:
                    b = resp.read(chunk)
                    if not b:
                        break
                    f.write(b); n += len(b)
            return n
        except Exception as e:
            self._disabled_reason = f"download failed: {e}"; return None


def from_config(config: dict) -> EmbyClient:
    return EmbyClient((config.get("sources") or {}).get("emby") or {})


if __name__ == "__main__":
    import sys
    cfg_path = sys.argv[1] if len(sys.argv) > 1 else "config.yaml"
    try:
        import yaml
        cfg = yaml.safe_load(open(cfg_path))
    except Exception:
        cfg = json.load(open(cfg_path))
    c = from_config(cfg)
    print("available:", c.available(), "| reason:", c.disabled_reason)
    if c.authenticate():
        print("auth ok, uid:", c.uid)
        for it in c.search(sys.argv[2] if len(sys.argv) > 2 else "山田"):
            print(it.get("Type"), it.get("Name"), it.get("ProductionYear"), it.get("Id"))
    else:
        print("auth unavailable:", c.disabled_reason)