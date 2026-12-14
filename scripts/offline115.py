#!/usr/bin/env python3
"""网盘离线下载（服务端拉取），默认下载通道。

为什么默认离线：本地 BT 对冷种可能只有 20~30 KiB/s（ETA 数百小时），
而网盘离线是服务端拉取，同样的冷种实测几分钟就 100%。

通道能力（实测）：
  - 115：支持磁力/种子离线（clouddownload_task_add_url）
  - 夸克官方 CLI：**没有离线命令**，只有转存/上传/下载/整理
  ⇒ 所以「离线」这条路目前只能落 115；夸克仍是**转存分享链接**时的首选。

配置（config.yaml，个人信息不写进代码）：
  storage:
    "115":
      skill_dir: "~/.hermes/skills/115-netdisk"
      offline_cid: "<离线落点目录 id>"     # 必填，否则拒绝提交
    offline:
      trackers: [...]                      # 可选，补公共 tracker
"""
import hashlib
import os
import re

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULT_TRACKERS = [
    "http://tracker.opentrackr.org:1337/announce",
    "udp://open.demonii.com:1337/announce",
    "udp://exodus.desync.com:6969/announce",
    "http://nyaa.tracker.wf:7777/announce",
    "udp://tracker.torrent.eu.org:451/announce",
]


def _cfg():
    """读 config.yaml。⚠️ 本模块必须能在 **115 技能的 venv** 里跑（那里有
    p115client 但没有 PyYAML），所以 yaml 是可选依赖，缺失时用标准库兜底。
    """
    p = os.path.join(SKILL_DIR, "config.yaml")
    try:
        import yaml  # noqa: PLC0415
        return yaml.safe_load(open(p, encoding="utf-8")) or {}
    except ImportError:
        pass
    except Exception:
        return {}
    # 兜底：只取本模块需要的 storage 段几个标量键
    try:
        txt = open(p, encoding="utf-8").read()
    except Exception:
        return {}
    out = {"storage": {"115": {}, "offline": {}}}
    seg = txt.split("\nstorage:", 1)[-1].split("\nlibrary:", 1)[0]
    for key in ("skill_dir", "offline_cid", "base_dir"):
        m = re.search(r"^\s+%s:\s*['\"]?([^'\"#\n]+)" % key, seg, re.M)
        if m:
            out["storage"]["115"][key] = m.group(1).strip()
    return out


def settings():
    st = _cfg().get("storage") or {}
    c = st.get("115") or {}
    return {
        "skill_dir": os.path.expanduser(
            c.get("skill_dir") or "~/.hermes/skills/115-netdisk"),
        "cid": str(c.get("offline_cid") or "").strip(),
        "trackers": (st.get("offline") or {}).get("trackers") or DEFAULT_TRACKERS,
    }


def client():
    """必须走 115 技能自带的 venv 与 lib.get_client()。

    ⚠️ P115Client 直接传 cookie 文件路径会被当成 cookie 内容解析而报错，
    所以统一用 lib.get_client()。
    """
    import sys
    sd = settings()["skill_dir"]
    sp = os.path.join(sd, "scripts")
    if sp not in sys.path:
        sys.path.insert(0, sp)
    from lib import get_client  # noqa: E402
    return get_client()


def _venv_py():
    return os.path.join(settings()["skill_dir"], ".venv", "bin", "python")


def _call(method, payload):
    """调 115 API。⚠️ 依赖分布是分裂的：hermes venv 有 PyYAML 无 p115client，
    115 技能 venv 有 p115client 无 PyYAML。所以本进程能导入就直调，
    否则 subprocess 切到 115 venv 执行（任意解释器下都能用）。
    """
    import importlib.util
    if importlib.util.find_spec("p115client") is not None:
        try:
            return getattr(client(), method)(payload)
        except ImportError:
            pass
    # ⚠️ 不要在缺依赖时 import lib：它会 print 后**硬退出**（SystemExit），
    # except ImportError 接不住，会把调用方一起带走。
    import json
    import subprocess
    code = (
        "import sys,json;"
        f"sys.path.insert(0,{os.path.join(settings()['skill_dir'], 'scripts')!r});"
        "from lib import get_client;"
        f"print(json.dumps(get_client().{method}(json.loads(sys.argv[1])),ensure_ascii=False))"
    )
    r = subprocess.run([_venv_py(), "-c", code,
                        json.dumps(payload, ensure_ascii=False)],
                       capture_output=True, text=True, timeout=180)
    line = [l for l in (r.stdout or "").splitlines() if l.strip().startswith("{")]
    if not line:
        raise RuntimeError((r.stderr or r.stdout or "no output")[-300:])
    return json.loads(line[-1])


# ---------------------------------------------------------------- bencode
def _bdecode(data, i=0):
    c = data[i:i + 1]
    if c == b"d":
        i += 1
        out = {}
        while data[i:i + 1] != b"e":
            k, i = _bdecode(data, i)
            v, i = _bdecode(data, i)
            out[k] = v
        return out, i + 1
    if c == b"l":
        i += 1
        out = []
        while data[i:i + 1] != b"e":
            v, i = _bdecode(data, i)
            out.append(v)
        return out, i + 1
    if c == b"i":
        j = data.index(b"e", i)
        return int(data[i + 1:j]), j + 1
    j = data.index(b":", i)
    n = int(data[i:j])
    return data[j + 1:j + 1 + n], j + 1 + n


def _benc(v):
    if isinstance(v, int):
        return b"i" + str(v).encode() + b"e"
    if isinstance(v, bytes):
        return str(len(v)).encode() + b":" + v
    if isinstance(v, list):
        return b"l" + b"".join(_benc(x) for x in v) + b"e"
    if isinstance(v, dict):
        return b"d" + b"".join(_benc(k) + _benc(v[k]) for k in sorted(v)) + b"e"
    raise TypeError(type(v))


def torrent_info(path):
    """→ (info_hash, name)。info 字典必须按键排序重新 bencode。"""
    top, _ = _bdecode(open(path, "rb").read())
    info = top[b"info"]
    return (hashlib.sha1(_benc(info)).hexdigest(),
            info.get(b"name", b"?").decode("utf-8", "replace"))


def magnet_from_torrent(path, trackers=None):
    h, name = torrent_info(path)
    m = f"magnet:?xt=urn:btih:{h}&dn={name}"
    for t in (trackers if trackers is not None else settings()["trackers"]):
        m += "&tr=" + t.replace(":", "%3A").replace("/", "%2F")
    return m, h


# ---------------------------------------------------------------- 提交/查询
def submit(src, cid=None, trackers=None):
    """提交离线任务。src = 磁力链接 或 .torrent 路径。

    → {"ok":bool, "hash":str, "resp":dict}
    """
    s = settings()
    cid = str(cid or s["cid"]).strip()
    if not cid:
        return {"ok": False, "err": "config.yaml 未配置 storage.115.offline_cid"}
    if src.startswith("magnet:"):
        url, h = src, ""
        if "btih:" in src:
            h = src.split("btih:")[1].split("&")[0].lower()
    elif os.path.exists(src):
        url, h = magnet_from_torrent(src, trackers)
    else:
        return {"ok": False, "err": f"源不存在: {src}"}
    try:
        r = _call("clouddownload_task_add_url", {"url": url, "savepath": cid})
        ok = bool(r.get("state")) or r.get("errno") == 0
        return {"ok": ok, "hash": h, "resp": r, "cid": cid}
    except Exception as e:
        return {"ok": False, "hash": h, "err": str(e)[:200]}


def tasks(page=1, page_size=50):
    """⚠️ 返回是**顶层键**（page/count/quota/total/tasks），没有 data 包装层。

    quota 是**剩余**配额、total 是总量（别读反）。
    status: 1=等待 2=下载中 -1=失败；percentDone 是百分比。
    pick_code 为空 = 还没下完。
    """
    r = _call("clouddownload_task_list", {"page": page, "page_size": page_size})
    return r.get("tasks") or []


def find(info_hash):
    h = (info_hash or "").lower()
    for t in tasks():
        if str(t.get("info_hash", "")).lower() == h:
            return t
    return None


def done(info_hash):
    t = find(info_hash)
    if not t:
        return False
    try:
        return float(t.get("percentDone") or 0) >= 100 and bool(t.get("pick_code"))
    except Exception:
        return False


if __name__ == "__main__":
    import json
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "status":
        for t in tasks():
            print(f"{t.get('percentDone')}%\t{t.get('status_text')}\t{t.get('name')}")
    elif len(sys.argv) > 1:
        print(json.dumps(submit(sys.argv[1]), ensure_ascii=False, indent=1))
    else:
        print("用法: offline115.py <magnet|torrent路径> | offline115.py status")
        print("当前配置:", json.dumps(settings(), ensure_ascii=False))