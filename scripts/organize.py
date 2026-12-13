#!/usr/bin/env python3
"""Scraper-friendly library layout: naming, Season structure, Extras + .ignore.

Builds paths from config.library patterns. Bonus content (CDs / SPs / Scans /
Menus / ISO / NCOP / NCED) goes under Extras/ with a .ignore file so Emby /
Jellyfin / Kodi skip it entirely (the "double insurance" the user asked for).
Main episodes keep SxxEyy; bonus content is NOT given episode numbers.
"""
import os, re


def _fmt(pattern, **kw):
    return pattern.format(**kw)


def movie_relpath(title, year, tmdb_id, ext, lib):
    return _fmt(lib["movie_pattern"], title=title, year=year, tmdb_id=tmdb_id, ext=ext)


def episode_relpath(title, year, tmdb_id, season, episode, ext, lib):
    return _fmt(lib["series_pattern"], title=title, year=year, tmdb_id=tmdb_id,
                season=int(season), episode=int(episode), ext=ext)


def multi_episode_name(title, season, ep_start, ep_end, ext, lib):
    return _fmt(lib["multi_episode"], title=title, season=int(season),
                ep_start=int(ep_start), ep_end=int(ep_end), ext=ext)


def subtitle_name(video_basename, lang="zh", ext=".ass"):
    """Same base name as the video, language suffix kept (auto-loaded by players)."""
    return f"{video_basename}.{lang}{ext}"


def danmaku_name(video_basename):
    """dandanplay protocol: <video basename>.xml next to the video."""
    return f"{video_basename}.xml"


def extras_plan(work_dir, bonus_items, lib):
    """Return (extras_dir, ignore_file_path, moves[]) for bonus content.

    bonus_items: list of existing file/folder names (relative to work_dir) that
    are NOT main episodes. They are moved under Extras/ and a .ignore is added.
    """
    extras = lib.get("extras_dir", "Extras")
    ignore = lib.get("ignore_file", ".ignore")
    extras_dir = os.path.join(work_dir, extras)
    moves = [(os.path.join(work_dir, b), os.path.join(extras_dir, b)) for b in bonus_items]
    return extras_dir, os.path.join(extras_dir, ignore), moves


def classify_attachment(name):
    """video / subtitle / metadata / bonus / other — for library audits."""
    low = name.lower()
    if low.endswith((".mkv", ".mp4", ".avi", ".ts", ".m2ts", ".wmv", ".flv", ".mov")):
        return "video"
    if low.endswith((".ass", ".ssa", ".srt", ".sub", ".idx", ".sup", ".vtt")):
        return "subtitle"
    if low.endswith((".nfo", ".jpg", ".jpeg", ".png")):
        return "metadata"
    if low.endswith((".flac", ".wav", ".cue", ".log", ".iso", ".rar", ".zip", ".exe")):
        return "bonus"
    return "other"


def parse_episode(name):
    """Best-effort SxxEyy / [NN] / E## extraction. Returns (season, episode) or None.

    Strict: episode must be a positive integer; never emits negative numbers.
    Caller MUST validate 1 <= episode <= season_episode_count before renaming.
    """
    m = re.search(r"S(\d{1,2})E(\d{1,3})", name, re.I)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"\[(\d{1,3})(?:v\d)?\]", name)
    if m:
        return None, int(m.group(1))
    m = re.search(r"(?:E|EP|第)\s*(\d{1,3})", name, re.I)
    if m:
        return None, int(m.group(1))
    return None


if __name__ == "__main__":
    lib = {
        "movie_pattern": "{title} ({year}) {{tmdb-{tmdb_id}}}/{title} ({year}) {{tmdb-{tmdb_id}}}{ext}",
        "series_pattern": "{title} ({year}) {{tmdb-{tmdb_id}}}/Season {season:02d}/{title} S{season:02d}E{episode:02d}{ext}",
        "multi_episode": "{title} S{season:02d}E{ep_start:02d}-E{ep_end:02d}{ext}",
        "extras_dir": "Extras", "ignore_file": ".ignore",
    }
    print("movie:", movie_relpath("罗小黑战记2", 2025, 1144107, ".mkv", lib))
    print("episode:", episode_relpath("恋如雨止", 2018, 75777, 1, 3, ".mkv", lib))
    print("subtitle:", subtitle_name("恋如雨止 S01E03"))
    print("danmaku:", danmaku_name("恋如雨止 S01E03"))
    ed, ig, mv = extras_plan("/动漫/恋如雨止 (2018) {tmdb-75777}", ["CDs", "SPs", "Scans", "Menus"], lib)
    print("extras:", ed, "| ignore:", ig)
    for a, b in mv:
        print("  move", a, "->", b)
    print("parse [03]:", parse_episode("[Group] Title [03][1080p].mkv"))
    print("parse S02E16:", parse_episode("Title S02E16.mkv"))