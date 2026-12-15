"""入库内容过滤（低分 / 儿童幼儿向 / 成人向）。

为什么需要常驻名单：AniList 的 genres 极不可靠 —— 2319 部里只有 6 部标了儿童向，
靠 genre 会漏掉绝大多数；成人向虽然 Hentai 标签较准，但仍需人工复核过的名单兜底。
名单由人工逐条判定后固化在 references/，按名字匹配，禁止手工数索引。

用法（模块）：
    from content_filter import ContentFilter
    f = ContentFilter()
    ok, reason = f.check(title_cn="xxx", title_original="yyy", rating=6.2, genres=["Comedy"])

用法（CLI 自查）：
    python content_filter.py --self-test
"""
import json
import os
import re

REF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "references")
MIN_RATING = 5.0
# Ecchi 是普通擦边番，不排除；只有 Hentai 才是成人向
ADULT_GENRES = {"Hentai"}
KIDS_GENRES = {"Kids"}


def _norm(s):
    """归一化：去空白、全角转半角标点、去零宽字符，便于跨中英名匹配。"""
    if not s:
        return ""
    s = re.sub(r"[\u200b-\u200f\ufeff]", "", str(s))
    s = s.strip().lower()
    for a, b in (("：", ":"), ("！", "!"), ("？", "?"), ("　", " "), ("～", "~")):
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s)


class ContentFilter:
    def __init__(self, ref_dir=REF):
        self.kids, self.adult = set(), set()
        self._load(ref_dir, "kids-shows-exclude.json", self.kids)
        self._load(ref_dir, "adult-shows-exclude.json", self.adult)

    @staticmethod
    def _load(ref_dir, fname, target):
        p = os.path.join(ref_dir, fname)
        if not os.path.exists(p):
            return
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            return
        # 兼容多种键名，避免名单文件格式变动导致静默失效
        for k in ("kids_names", "names_cn", "names_original", "names", "adult_names"):
            for n in d.get(k) or []:
                if _norm(n):
                    target.add(_norm(n))

    def check(self, title_cn=None, title_original=None, rating=None, genres=None):
        """返回 (是否保留, 原因)。原因为 None 表示保留。"""
        g = set(genres or [])
        if g & ADULT_GENRES:
            return False, "成人向(genres Hentai)"
        if g & KIDS_GENRES:
            return False, "儿童向(genres Kids)"
        for t in (title_cn, title_original):
            n = _norm(t)
            if not n:
                continue
            if n in self.adult:
                return False, "成人向(常驻名单)"
            if n in self.kids:
                return False, "儿童向(常驻名单)"
        if rating is not None:
            try:
                if float(rating) < MIN_RATING:
                    return False, f"低分({rating} < {MIN_RATING})"
            except (TypeError, ValueError):
                pass
        return True, None


def _self_test():
    f = ContentFilter()
    print(f"名单加载：儿童向 {len(f.kids)} 条 | 成人向 {len(f.adult)} 条")
    cases = [
        (dict(title_cn="测试低分番", rating=4.8), False),
        (dict(title_cn="测试正常番", rating=7.1), True),
        (dict(title_cn="测试擦边番", rating=6.5, genres=["Ecchi"]), True),
        (dict(title_cn="测试成人番", rating=8.0, genres=["Hentai"]), False),
        (dict(title_cn="测试儿童番", rating=8.0, genres=["Kids"]), False),
        (dict(title_cn="无评分番"), True),
    ]
    bad = 0
    for kw, want in cases:
        got, why = f.check(**kw)
        flag = "✓" if got == want else "✗"
        if got != want:
            bad += 1
        print(f"  {flag} {kw.get('title_cn')} → 保留={got} 原因={why}")
    # 名单命中实测
    if f.adult:
        n = sorted(f.adult)[0]
        got, why = f.check(title_cn=n)
        print(f"  名单命中实测: {n[:24]} → 保留={got} ({why})")
        if got:
            bad += 1
    print("自测", "通过" if bad == 0 else f"失败 {bad} 项")
    return bad


if __name__ == "__main__":
    import sys
    sys.exit(1 if _self_test() else 0)