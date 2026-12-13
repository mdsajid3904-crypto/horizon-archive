"""
Horizon Archive - Live Status Checker & Telegram Bot
Fetches real-time metrics across all 14 channels (7 YouTube, 7 Facebook)
Strictly matching the visual format of Horizon Archive Live Status report.
"""

import os
import re
import json
import requests
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Tuple
from dotenv import load_dotenv

load_dotenv()

LOCAL_DB_FILE = Path(__file__).resolve().parent.parent / "data" / "local_db.json"

# Flag & Name mappings
LANG_ORDER = ["en", "es", "de", "fr", "pt", "ja", "ko"]

FLAGS = {
    "en": "🇺🇸",
    "es": "🇪🇸",
    "de": "🇩🇪",
    "fr": "🇫🇷",
    "pt": "🇵🇹",
    "ja": "🇯🇵",
    "ko": "🇰🇷",
}

YT_NAMES = {
    "en": "Horizon Archive",
    "es": "Español",
    "de": "Deutsch",
    "fr": "Français",
    "pt": "Português",
    "ja": "日本語",
    "ko": "한국어",
}

FB_NAMES = {
    "en": "Horizon Archive",
    "es": "Español",
    "de": "Deutsch",
    "fr": "Français",
    "pt": "Português",
    "ja": "日本語",
    "ko": "한국어",
}


def get_youtube_access_token(lang: str) -> str:
    """Refreshes and returns access token for YouTube channel."""
    client_id = os.getenv("YOUTUBE_CLIENT_ID")
    client_secret = os.getenv("YOUTUBE_CLIENT_SECRET")
    env_key = "YOUTUBE_REFRESH_TOKEN" if lang == "en" else f"YOUTUBE_REFRESH_TOKEN_{lang.upper()}"
    refresh_token = os.getenv(env_key)

    if not (client_id and client_secret and refresh_token):
        return ""

    try:
        res = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
            timeout=15,
        ).json()
        return res.get("access_token", "")
    except Exception as e:
        print(f"[WARN] Failed refreshing YT token for {lang}: {e}")
        return ""


def parse_iso8601_duration(dur_str: str) -> int:
    """Parses ISO 8601 duration (e.g. PT9M41S) into total seconds."""
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", dur_str or "")
    if not m:
        return 0
    h = int(m.group(1) or 0)
    mins = int(m.group(2) or 0)
    s = int(m.group(3) or 0)
    return h * 3600 + mins * 60 + s


def _today_long_type_label() -> str:
    day = (datetime.now(timezone.utc) + timedelta(hours=6)).strftime("%a")
    return "8-12m" if day in ("Sat", "Mon", "Wed", "Fri") else "30-40m"


def _load_slot_registry_today() -> Dict[str, Any]:
    today_bdt = (datetime.now(timezone.utc) + timedelta(hours=6)).strftime("%Y-%m-%d")
    try:
        if LOCAL_DB_FILE.exists():
            data = json.loads(LOCAL_DB_FILE.read_text(encoding="utf-8"))
            return data.get("slot_registry", {}).get(today_bdt, {})
    except Exception:
        pass
    return {}


def get_youtube_stats(lang: str, token: str) -> Tuple[int, int, str, str]:
    """
    Returns (subscribers, long_video_watch_hours, copyright_status, today_slots_summary) for a YouTube channel.
    Only counts watch time from Long Videos (duration > 60s, VIDEO_ON_DEMAND), excluding Shorts.
    """
    if not token:
        return 0, 0, "⚠️ Token Error", "S:0/3 | L:Pending"

    headers = {"Authorization": f"Bearer {token}"}
    subs = 0
    watch_hrs = 0
    cp_status = "✅ OK"
    slot_summary = "S:0L/0S | L:Wait"

    try:
        ch_res = requests.get(
            "https://www.googleapis.com/youtube/v3/channels?part=statistics,contentDetails&mine=true",
            headers=headers,
            timeout=15,
        ).json()

        items = ch_res.get("items", [])
        if items:
            subs = int(items[0]["statistics"].get("subscriberCount", 0))
            uploads_id = items[0]["contentDetails"]["relatedPlaylists"].get("uploads")

            if uploads_id:
                pl_res = requests.get(
                    f"https://www.googleapis.com/youtube/v3/playlistItems?part=contentDetails&playlistId={uploads_id}&maxResults=12",
                    headers=headers,
                    timeout=15,
                ).json()
                vids = [it["contentDetails"]["videoId"] for it in pl_res.get("items", [])]
                if vids:
                    vid_str = ",".join(vids)
                    v_res = requests.get(
                        f"https://www.googleapis.com/youtube/v3/videos?part=snippet,status,contentDetails&id={vid_str}",
                        headers=headers,
                        timeout=15,
                    ).json()
                    has_issue = False
                    today_bdt = (datetime.now(timezone.utc) + timedelta(hours=6)).strftime("%Y-%m-%d")
                    s_live, s_sched, l_live, l_sched = 0, 0, 0, 0

                    for v in v_res.get("items", []):
                        st = v.get("status", {})
                        cd = v.get("contentDetails", {})
                        sn = v.get("snippet", {})
                        if st.get("uploadStatus") == "rejected" or st.get("rejectionReason"):
                            has_issue = True
                        if cd.get("regionRestriction", {}).get("blocked"):
                            has_issue = True

                        dur_sec = parse_iso8601_duration(cd.get("duration", ""))
                        priv = st.get("privacyStatus")
                        pub_at = st.get("publishAt") or sn.get("publishedAt", "")
                        bdt_date = ""
                        if pub_at:
                            try:
                                dt = datetime.fromisoformat(pub_at.replace("Z", "+00:00")) + timedelta(hours=6)
                                bdt_date = dt.strftime("%Y-%m-%d")
                            except Exception:
                                pass
                        if bdt_date == today_bdt:
                            is_long = dur_sec > 90
                            is_sched = (priv == "private" and bool(st.get("publishAt")))
                            if is_long:
                                l_sched += 1 if is_sched else 0
                                l_live += 0 if is_sched else (1 if priv == "public" else 0)
                            else:
                                s_sched += 1 if is_sched else 0
                                s_live += 0 if is_sched else (1 if priv == "public" else 0)

                    if has_issue:
                        cp_status = "⚠️ Restricted"
                    long_lbl = _today_long_type_label()
                    long_st = "Live" if l_live else ("Sched" if l_sched else "Wait")
                    slot_summary = f"S:{s_live}L/{s_sched}S | {long_lbl}:{long_st}"

        # YouTube Analytics Watch Time (Long Videos)
        now_str = datetime.utcnow().strftime("%Y-%m-%d")
        analytics_url = (
            f"https://youtubeanalytics.googleapis.com/v2/reports"
            f"?ids=channel==MINE&startDate=2026-01-01&endDate={now_str}"
            f"&metrics=estimatedMinutesWatched&dimensions=video&sort=-estimatedMinutesWatched&maxResults=200"
        )
        an_res = requests.get(analytics_url, headers=headers, timeout=15).json()
        rows = an_res.get("rows", [])
        if rows:
            vid_ids = [r[0] for r in rows if r[1] and r[1] > 0]
            if vid_ids:
                v_res = requests.get(
                    f"https://www.googleapis.com/youtube/v3/videos?part=contentDetails&id={','.join(vid_ids[:50])}",
                    headers=headers, timeout=15,
                ).json()
                long_mins = 0
                for item in v_res.get("items", []):
                    vid = item["id"]
                    dur_sec = parse_iso8601_duration(item.get("contentDetails", {}).get("duration"))
                    if dur_sec > 60:
                        mins = next((r[1] for r in rows if r[0] == vid), 0)
                        long_mins += mins
                watch_hrs = int(long_mins // 60)
    except Exception as e:
        print(f"[WARN] Error fetching YouTube metrics for {lang}: {e}")

    return subs, watch_hrs, cp_status, slot_summary


def get_facebook_stats(lang: str, reg_today: Dict[str, Any]) -> Tuple[int, str, str]:
    """Returns (followers, copyright_status, today_slots_summary) for a Facebook Page."""
    pid_key = "FB_PAGE_ID" if lang == "en" else f"FB_PAGE_ID_{lang.upper()}"
    ptok_key = "FB_PAGE_ACCESS_TOKEN" if lang == "en" else f"FB_PAGE_ACCESS_TOKEN_{lang.upper()}"
    page_id = os.getenv(pid_key)
    page_token = os.getenv(ptok_key)

    if not (page_id and page_token):
        return 0, "⚠️ Creds Missing", "S:0 | L:Wait"

    followers = 0
    cp_status = "✅ OK"
    today_bdt = (datetime.now(timezone.utc) + timedelta(hours=6)).strftime("%Y-%m-%d")
    s_live, l_live = 0, 0

    try:
        pageRes = requests.get(f"https://graph.facebook.com/v21.0/{page_id}?fields=id,name,followers_count&access_token={page_token}", timeout=15).json()
        followers = int(pageRes.get("followers_count", 0) or 0)

        v_res = requests.get(
            f"https://graph.facebook.com/v21.0/{page_id}/videos?fields=id,length,created_time,status&access_token={page_token}&limit=10",
            timeout=15,
        ).json()
        for v in v_res.get("data", []):
            st = v.get("status", {})
            if st.get("copyright_check_status", {}).get("matches_found") is True:
                cp_status = "⚠️ Claim"
            ct = v.get("created_time", "")
            if ct:
                try:
                    dt = datetime.fromisoformat(ct.replace("Z", "+00:00")) + timedelta(hours=6)
                    if dt.strftime("%Y-%m-%d") == today_bdt:
                        if float(v.get("length", 0) or 0) > 90:
                            l_live += 1
                        else:
                            s_live += 1
                except Exception:
                    pass
    except Exception as e:
        print(f"[WARN] Error fetching Facebook metrics for {lang}: {e}")

    lang_reg = reg_today.get(lang, {})
    s_sched = sum(1 for k in ("short1", "short2", "short3") if lang_reg.get(k, {}).get("fb_video_id") and lang_reg[k].get("scheduled"))
    long_sched = bool(lang_reg.get("long", {}).get("fb_video_id") and lang_reg["long"].get("scheduled"))
    long_lbl = _today_long_type_label()
    long_st = "Live" if l_live else ("Sched" if long_sched else "Wait")
    slot_summary = f"S:{s_live}L/{s_sched}S | {long_lbl}:{long_st}"
    return followers, cp_status, slot_summary


from concurrent.futures import ThreadPoolExecutor

def generate_live_status_report() -> str:
    """Generates formatted live + scheduled status across all 14 channels & daily slots."""
    print("[*] Fetching live status across all 14 channels...")
    reg_today = _load_slot_registry_today()

    yt_results = {}
    fb_results = {}

    def _fetch_yt(idx_lang):
        idx, lang = idx_lang
        token = get_youtube_access_token(lang)
        subs, hrs, cp_status, slots = get_youtube_stats(lang, token)
        flag = FLAGS[lang]
        name = YT_NAMES[lang]
        return idx, f"{idx}. {flag} {name}: {subs} Subs | {hrs}h | {cp_status} | {slots}"

    def _fetch_fb(idx_lang):
        idx, lang = idx_lang
        followers, cp_status, slots = get_facebook_stats(lang, reg_today)
        flag = FLAGS[lang]
        name = FB_NAMES[lang]
        return idx, f"{idx}. {flag} {name}: {followers} Flw | {cp_status} | {slots}"

    with ThreadPoolExecutor(max_workers=7) as pool:
        for idx, line in pool.map(_fetch_yt, enumerate(LANG_ORDER, 1)):
            yt_results[idx] = line

    with ThreadPoolExecutor(max_workers=7) as pool:
        for idx, line in pool.map(_fetch_fb, enumerate(LANG_ORDER, 1)):
            fb_results[idx] = line

    yt_lines = [yt_results[i] for i in range(1, 8)]
    fb_lines = [fb_results[i] for i in range(1, 8)]
    long_lbl = _today_long_type_label()

    report = (
        f"📊 HORIZON ARCHIVE — LIVE STATUS (Today Long: {long_lbl})\n"
        f"Legend: S=Shorts (Live/Sched) | Long={long_lbl} (Live/Sched/Wait)\n\n"
        "🎬 YOUTUBE (7 CHANNELS)\n"
        + "\n".join(yt_lines)
        + "\n\n"
        "📘 FACEBOOK (7 PAGES)\n"
        + "\n".join(fb_lines)
    )
    return report


if __name__ == "__main__":
    report_text = generate_live_status_report()
    print("\n" + "=" * 50)
    print(report_text)
    print("=" * 50)
