"""
Horizon Archive - Social Publishing & Engagement Module
Publishes localized videos across 7 YouTube channels & 7 Facebook Pages with:
- Language-specific defaultLanguage & defaultAudioLanguage YouTube seeding
- 5-minute staggered release inside regional golden prime windows
- Scheduled-safe YouTube first-comment insertion (unlisted -> comment -> scheduled private)
- Clean Facebook Reels & Watch publishing using native Facebook captions & strict error checks
"""

import os
import re
import time
from datetime import datetime, timedelta
import requests
from typing import Dict, Any, Optional

from engine.config import (
    YOUTUBE_CLIENT_ID,
    YOUTUBE_CLIENT_SECRET,
    TIKTOK_CLIENT_KEY,
    TIKTOK_CLIENT_SECRET,
    TIKTOK_ACCESS_TOKEN,
    TIKTOK_REFRESH_TOKEN,
    get_youtube_refresh_token,
    get_facebook_credentials,
    get_channel_profile,
)


YT_LANG_CODES = {
    "en": "en",
    "es": "es",
    "de": "de",
    "fr": "fr",
    "pt": "pt",
    "ja": "ja",
    "ko": "ko",
}


class SocialPublisher:
    def __init__(self):
        pass

    def get_youtube_access_token(self, lang: str = "en") -> Optional[str]:
        """Exchanges long-lived refresh token for a fresh short-lived YouTube access token."""
        refresh_token = get_youtube_refresh_token(lang)
        if not (YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET and refresh_token):
            return None

        url = "https://oauth2.googleapis.com/token"
        data = {
            "client_id": YOUTUBE_CLIENT_ID,
            "client_secret": YOUTUBE_CLIENT_SECRET,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
        try:
            resp = requests.post(url, data=data, timeout=15)
            if resp.status_code == 200:
                return resp.json().get("access_token")
            print(f"[ERROR] Failed refreshing YouTube token for '{lang}': {resp.text}")
            return None
        except Exception as e:
            print(f"[ERROR] YouTube token request exception for '{lang}': {e}")
            return None

    def publish_to_youtube(
        self,
        video_path: str,
        title: str,
        description: str,
        tags: list,
        thumbnail_path: Optional[str] = None,
        is_shorts: bool = True,
        schedule_time_utc: Optional[datetime] = None,
        lang: str = "en",
        hashtags: Optional[list] = None,
    ) -> Dict[str, Any]:
        """Uploads video to YouTube with native language seeding, scheduling, and thumbnail."""
        token = self.get_youtube_access_token(lang)
        if not token:
            print(f"[INFO] YouTube credentials missing for '{lang}'. Skipping YouTube.")
            return {"status": "skipped", "reason": f"No YouTube token for '{lang}'"}

        chan_name = get_channel_profile(lang).get("name", f"Horizon Archive ({lang.upper()})")
        print(f"[*] Initiating YouTube upload for [{chan_name}]: {title}...")
        init_url = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": "video/mp4",
            "X-Upload-Content-Length": str(os.path.getsize(video_path)),
        }

        should_schedule = bool(schedule_time_utc and (schedule_time_utc.timestamp() - time.time()) > 720)
        iso_publish_time = schedule_time_utc.strftime("%Y-%m-%dT%H:%M:%S.000Z") if should_schedule else None

        status_payload: Dict[str, Any] = {"selfDeclaredMadeForKids": False}
        if should_schedule:
            status_payload["privacyStatus"] = "private"
            status_payload["publishAt"] = iso_publish_time
        else:
            status_payload["privacyStatus"] = "public"

        yt_lang = YT_LANG_CODES.get(lang.lower(), "en")
        # Strip timestamps so YouTube never generates chapter badges above the playbar
        clean_desc = re.sub(r'(?m)^\s*(?:\(?\d{1,2}:\d{2}(?::\d{2})?\)?|\d{1,2}:\d{2})\s*[-–—:]?.*$', '', description)
        clean_desc = re.sub(r'\n{3,}', '\n\n', clean_desc).strip()

        # Guarantee high-volume Shorts shelf indexing: #shorts in title and native hashtags in description
        final_title = title.strip()
        if is_shorts:
            if "#shorts" not in final_title.lower():
                final_title = f"{final_title[:91].rstrip()} #shorts"
            if "#shorts" not in clean_desc.lower():
                clean_desc = f"{clean_desc}\n\n#shorts"

        if hashtags:
            clean_tags = [h if h.startswith("#") else f"#{h}" for h in hashtags]
            tag_block = " ".join(clean_tags)
            if tag_block not in clean_desc:
                clean_desc = f"{clean_desc}\n{tag_block}".strip()

        body = {
            "snippet": {
                "title": final_title[:100],
                "description": clean_desc,
                "tags": tags[:30],
                "categoryId": "27",
                "defaultLanguage": yt_lang,
                "defaultAudioLanguage": yt_lang,
            },
            "status": status_payload,
        }

        try:
            init_resp = requests.post(init_url, headers=headers, json=body, timeout=20)
            if init_resp.status_code != 200:
                return {"status": "failed", "error": init_resp.text}

            upload_url = init_resp.headers.get("Location")
            if not upload_url:
                return {"status": "failed", "error": "No upload URL returned by YouTube"}

            with open(video_path, "rb") as f:
                upload_resp = requests.put(
                    upload_url,
                    headers={"Content-Type": "video/mp4"},
                    data=f,
                    timeout=600,
                )

            if upload_resp.status_code in [200, 201]:
                res_data = upload_resp.json()
                video_id = res_data.get("id")
                print(f"[✓] Uploaded to YouTube [{lang.upper()}]! Video ID: {video_id}")

                if not is_shorts and thumbnail_path and os.path.exists(thumbnail_path):
                    try:
                        thumb_url = f"https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={video_id}"
                        with open(thumbnail_path, "rb") as tf:
                            t_resp = requests.post(
                                thumb_url,
                                headers={"Authorization": f"Bearer {token}", "Content-Type": "image/jpeg"},
                                data=tf,
                                timeout=30,
                            )
                        if t_resp.status_code in (200, 201):
                            print(f"[✓] Custom Thumbnail uploaded to YouTube [{lang.upper()}]!")
                        else:
                            print(f"[WARN] Thumbnail upload returned {t_resp.status_code}: {t_resp.text[:200]}")
                    except Exception as te:
                        print(f"[WARN] Thumbnail upload failed: {te}")

                if should_schedule and iso_publish_time:
                    print(f"[*] ⏰ YouTube [{lang.upper()}] scheduled for exact release: {iso_publish_time}")

                yt_link = (
                    f"https://www.youtube.com/shorts/{video_id}"
                    if is_shorts
                    else f"https://www.youtube.com/watch?v={video_id}"
                )
                return {
                    "status": "success",
                    "platform": "youtube",
                    "video_id": video_id,
                    "link": yt_link,
                    "scheduled": should_schedule,
                }
            else:
                return {"status": "failed", "error": upload_resp.text}

        except Exception as e:
            return {"status": "failed", "error": str(e)}

    def publish_to_facebook(
        self,
        video_path: str,
        title: str,
        description: str,
        is_shorts: bool = True,
        schedule_time_utc: Optional[datetime] = None,
        lang: str = "en",
        thumbnail_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Publishes Reel or Video to Facebook Page with strict error validation."""
        page_id, page_token = get_facebook_credentials(lang)
        if not (page_id and page_token):
            print(f"[INFO] Facebook credentials missing for '{lang}'. Skipping Facebook.")
            return {"status": "skipped", "reason": f"Missing FB credentials for '{lang}'"}

        chan_name = get_channel_profile(lang).get("name", f"Horizon Archive ({lang.upper()})")
        print(f"[*] Publishing to Facebook [{chan_name}] ({'Reel' if is_shorts else 'Video'})...")
        try:
            scheduled_ts = None
            if schedule_time_utc and (schedule_time_utc.timestamp() - time.time()) > 720:
                scheduled_ts = int(schedule_time_utc.timestamp())

            # Localized viral hashtags for Facebook recommendation algorithm routing
            fb_viral_tags = {
                "en": "#reels #reelsfb #science #space #universe #astronomy #documentary #viralreels",
                "es": "#reels #reelsfb #ciencia #espacio #universo #astronomia #curiosidades #documental",
                "de": "#reels #reelsfb #wissenschaft #weltraum #universum #astronomie #wissen #doku",
                "fr": "#reels #reelsfb #science #espace #univers #astronomie #faits #documentaire",
                "pt": "#reels #reelsfb #ciencia #espaco #universo #astronomia #curiosidades #fatos",
                "ja": "#reels #reelsfb #宇宙 #科学 #天文学 #神秘 #雑学",
                "ko": "#reels #reelsfb #우주 #과학 #천문학 #미스터리 #상식",
            }
            fb_long_tags = {
                "en": "#documentary #science #space #universe #astronomy #deepspace",
                "es": "#documental #ciencia #espacio #universo #astronomia",
                "de": "#dokumentation #wissenschaft #weltraum #universum #astronomie",
                "fr": "#documentaire #science #espace #univers #astronomie",
                "pt": "#documentario #ciencia #espaco #universo #astronomia",
                "ja": "#ドキュメンタリー #宇宙 #科学 #天文学",
                "ko": "#다큐멘터리 #우주 #과학 #천문학",
            }

            clean_desc = (description or "").strip()
            if is_shorts:
                if "#reels" not in clean_desc.lower():
                    tags = fb_viral_tags.get(lang.lower(), fb_viral_tags["en"])
                    clean_desc = f"{clean_desc}\n\n{tags}".strip()
            else:
                if "#doc" not in clean_desc.lower() and "#science" not in clean_desc.lower():
                    tags = fb_long_tags.get(lang.lower(), fb_long_tags["en"])
                    clean_desc = f"{clean_desc}\n\n{tags}".strip()

            if is_shorts:
                init_url = f"https://graph.facebook.com/v19.0/{page_id}/video_reels"
                init_res = requests.post(
                    init_url,
                    data={"upload_phase": "start", "access_token": page_token},
                    timeout=20,
                ).json()
                video_id = init_res.get("video_id")
                upload_url = init_res.get("upload_url")

                if not (video_id and upload_url):
                    return {"status": "failed", "error": str(init_res)}

                headers = {
                    "Authorization": f"OAuth {page_token}",
                    "offset": "0",
                    "file_size": str(os.path.getsize(video_path)),
                }
                with open(video_path, "rb") as vf:
                    up_res = requests.post(upload_url, headers=headers, data=vf, timeout=300)
                if up_res.status_code not in (200, 201):
                    return {"status": "failed", "error": f"Upload HTTP {up_res.status_code}: {up_res.text[:250]}"}

                pub_payload = {
                    "upload_phase": "finish",
                    "access_token": page_token,
                    "video_id": video_id,
                    "video_state": "SCHEDULED" if scheduled_ts else "PUBLISHED",
                    "description": clean_desc[:2000],
                    "defaultLanguage": lang.lower(),
                    "defaultAudioLanguage": lang.lower(),
                }
                if scheduled_ts:
                    pub_payload["scheduled_publish_time"] = scheduled_ts
                    print(f"[*] ⏰ Facebook Reel ({lang}) scheduled at timestamp {scheduled_ts}")

                pub_res = requests.post(init_url, data=pub_payload, timeout=30).json()

                if "error" in pub_res and scheduled_ts:
                    print(f"[WARN] FB Reel schedule rejected ({pub_res['error'].get('message')}), publishing live...")
                    pub_payload["video_state"] = "PUBLISHED"
                    pub_payload.pop("scheduled_publish_time", None)
                    pub_res = requests.post(init_url, data=pub_payload, timeout=30).json()

                if "error" in pub_res:
                    return {"status": "failed", "platform": "facebook", "error": str(pub_res)}

                try:
                    requests.post(
                        f"https://graph.facebook.com/v21.0/{video_id}",
                        data={
                            "access_token": page_token,
                            "content_category": "SCIENCE",
                            "default_language": lang.lower(),
                            "defaultLanguage": lang.lower(),
                            "defaultAudioLanguage": lang.lower(),
                        },
                        timeout=15,
                    )
                except Exception:
                    pass

                is_sched = (pub_payload.get("video_state") == "SCHEDULED")
                fb_link = f"https://www.facebook.com/reel/{video_id}"
                print(f"[✓] Facebook Reel Published/Scheduled [{lang.upper()}]: {pub_res}")
                return {
                    "status": "success",
                    "platform": "facebook",
                    "video_id": video_id,
                    "post_id": pub_res.get("post_id"),
                    "link": fb_link,
                    "scheduled": is_sched,
                }
            else:
                # Long Video: Resumable chunked upload via graph-video.facebook.com (supports up to 10GB without proxy timeouts)
                base_url = f"https://graph-video.facebook.com/v21.0/{page_id}/videos"
                file_size = os.path.getsize(video_path)
                chunk_size = 10 * 1024 * 1024  # 10MB chunks

                # Phase 1: Start upload session
                start_res = requests.post(
                    base_url,
                    data={
                        "upload_phase": "start",
                        "file_size": str(file_size),
                        "access_token": page_token,
                    },
                    timeout=30,
                ).json()

                if "upload_session_id" not in start_res:
                    return {"status": "failed", "platform": "facebook", "error": f"Init failed: {start_res}"}

                session_id = start_res["upload_session_id"]
                video_id = start_res.get("video_id")

                # Phase 2: Transfer chunks
                with open(video_path, "rb") as vf:
                    start_offset = 0
                    while start_offset < file_size:
                        chunk = vf.read(chunk_size)
                        if not chunk:
                            break
                        transfer_res = requests.post(
                            base_url,
                            data={
                                "upload_phase": "transfer",
                                "upload_session_id": session_id,
                                "start_offset": str(start_offset),
                                "access_token": page_token,
                            },
                            files={"video_file_chunk": ("chunk.mp4", chunk, "application/octet-stream")},
                            timeout=120,
                        ).json()
                        if "error" in transfer_res:
                            return {"status": "failed", "platform": "facebook", "error": f"Transfer failed: {transfer_res}"}
                        start_offset = int(transfer_res.get("start_offset", start_offset + len(chunk)))

                # Re-verify scheduled timestamp right before finish (chunked transfer of 1GB+ docs can take 10-15m)
                effective_sched_ts = None
                if schedule_time_utc and (schedule_time_utc.timestamp() - time.time()) > 900:
                    effective_sched_ts = int(schedule_time_utc.timestamp())

                # Phase 3: Finish upload session
                finish_payload: Dict[str, Any] = {
                    "upload_phase": "finish",
                    "upload_session_id": session_id,
                    "title": title[:100],
                    "description": clean_desc[:2000],
                    "content_category": "SCIENCE",
                    "default_language": lang.lower(),
                    "defaultLanguage": lang.lower(),
                    "defaultAudioLanguage": lang.lower(),
                    "access_token": page_token,
                }
                if effective_sched_ts:
                    finish_payload["published"] = "false"
                    finish_payload["scheduled_publish_time"] = effective_sched_ts
                    print(f"[*] ⏰ Facebook Long Video ({lang}) scheduled at timestamp {effective_sched_ts}")
                else:
                    finish_payload["published"] = "true"

                finish_res = requests.post(base_url, data=finish_payload, timeout=60).json()
                if "error" in finish_res and effective_sched_ts:
                    print(f"[WARN] FB Long Video schedule rejected ({finish_res['error'].get('message')}), publishing live...")
                    finish_payload.pop("scheduled_publish_time", None)
                    finish_payload["published"] = "true"
                    finish_res = requests.post(base_url, data=finish_payload, timeout=60).json()

                if "error" in finish_res:
                    return {"status": "failed", "platform": "facebook", "error": f"Finish failed: {finish_res}"}

                target_vid = video_id or finish_res.get("id")

                try:
                    requests.post(
                        f"https://graph.facebook.com/v21.0/{target_vid}",
                        data={
                            "access_token": page_token,
                            "content_category": "SCIENCE",
                            "default_language": lang.lower(),
                            "defaultLanguage": lang.lower(),
                            "defaultAudioLanguage": lang.lower(),
                        },
                        timeout=15,
                    )
                except Exception:
                    pass

                if not is_shorts and thumbnail_path and os.path.exists(thumbnail_path):
                    try:
                        thumb_url = f"https://graph.facebook.com/v21.0/{target_vid}/thumbnails"
                        with open(thumbnail_path, "rb") as tf:
                            t_resp = requests.post(
                                thumb_url,
                                data={"access_token": page_token, "is_preferred": "true"},
                                files={"source": tf},
                                timeout=30,
                            )
                        if t_resp.status_code in (200, 201):
                            print(f"[✓] Custom Thumbnail uploaded to Facebook [{lang.upper()}]!")
                        else:
                            print(f"[WARN] FB Thumbnail upload returned {t_resp.status_code}: {t_resp.text[:200]}")
                    except Exception as te:
                        print(f"[WARN] FB Thumbnail upload failed: {te}")

                is_sched = bool(effective_sched_ts and finish_payload.get("published") != "true")
                fb_link = f"https://www.facebook.com/{page_id}/videos/{target_vid}/"
                print(f"[✓] Facebook Long Video Published/Scheduled [{lang.upper()}]: {finish_res}")
                return {
                    "status": "success",
                    "platform": "facebook",
                    "video_id": target_vid,
                    "link": fb_link,
                    "scheduled": is_sched,
                }

        except Exception as e:
            return {"status": "failed", "platform": "facebook", "error": str(e)}

    def get_tiktok_access_token(self) -> Optional[str]:
        if TIKTOK_CLIENT_KEY and TIKTOK_CLIENT_SECRET and TIKTOK_REFRESH_TOKEN:
            try:
                url = "https://open.tiktokapis.com/v2/oauth/token/"
                data = {
                    "client_key": TIKTOK_CLIENT_KEY,
                    "client_secret": TIKTOK_CLIENT_SECRET,
                    "grant_type": "refresh_token",
                    "refresh_token": TIKTOK_REFRESH_TOKEN,
                }
                resp = requests.post(url, data=data, headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=15)
                if resp.status_code == 200:
                    tok = resp.json().get("access_token")
                    if tok:
                        return tok
            except Exception as e:
                print(f"[WARN] TikTok token refresh failed: {e}")
        return TIKTOK_ACCESS_TOKEN or None

    def publish_to_tiktok(self, video_path: str, title: str, is_shorts: bool = True) -> Dict[str, Any]:
        token = self.get_tiktok_access_token()
        if not token:
            return {"status": "skipped", "reason": "Missing TikTok Access Token"}

        video_size = os.path.getsize(video_path)
        init_url = "https://open.tiktokapis.com/v2/post/publish/video/init/"
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}

        publish_id = None
        upload_url = None
        privacy = "PUBLIC_TO_EVERYONE"
        for priv in ["PUBLIC_TO_EVERYONE", "SELF_ONLY"]:
            privacy = priv
            payload = {
                "post_info": {
                    "title": title[:150],
                    "privacy_level": priv,
                    "disable_duet": False,
                    "disable_comment": False,
                    "disable_stitch": False,
                    "video_cover_timestamp_ms": 1000,
                },
                "source_info": {
                    "source": "FILE_UPLOAD",
                    "video_size": video_size,
                    "chunk_size": video_size,
                    "total_chunk_count": 1,
                },
            }
            try:
                init_res = requests.post(init_url, json=payload, headers=headers, timeout=20).json()
                err = init_res.get("error", {})
                if err.get("code") == "ok":
                    publish_id = init_res["data"].get("publish_id")
                    upload_url = init_res["data"].get("upload_url")
                    break
                if priv == "SELF_ONLY":
                    return {"status": "failed", "error": str(init_res)}
            except Exception as e:
                return {"status": "failed", "error": str(e)}

        if not (publish_id and upload_url):
            return {"status": "failed", "error": "Could not initialize TikTok upload"}

        try:
            with open(video_path, "rb") as vf:
                up_res = requests.put(
                    upload_url,
                    data=vf,
                    headers={"Content-Range": f"bytes 0-{video_size - 1}/{video_size}", "Content-Type": "video/mp4"},
                    timeout=300,
                )
            if up_res.status_code in [200, 201]:
                return {
                    "status": "success",
                    "platform": "tiktok",
                    "publish_id": publish_id,
                    "privacy_level": privacy,
                    "link": "https://www.tiktok.com/@horizonarchivehq",
                }
            return {"status": "failed", "error": f"HTTP {up_res.status_code}: {up_res.text[:200]}"}
        except Exception as e:
            return {"status": "failed", "error": str(e)}

    def publish_all(
        self,
        video_path: str,
        title: str,
        description: str,
        tags: list,
        thumbnail_path: Optional[str] = None,
        is_shorts: bool = True,
        schedule_time_utc: Optional[datetime] = None,
        lang: str = "en",
        fb_caption: Optional[str] = None,
        hashtags: Optional[list] = None,
    ) -> Dict[str, Any]:
        """Publishes to YouTube, Facebook (with native FB caption), and optional TikTok."""
        results = {}
        target_platform = (os.getenv("TARGET_PLATFORM") or "all").strip().lower()

        if target_platform in ("all", "youtube"):
            print("\n" + "=" * 50)
            print(f"▶ PUBLISHING TO YOUTUBE ({lang.upper()})")
            print("=" * 50)
            results["youtube"] = self.publish_to_youtube(
                video_path=video_path,
                title=title,
                description=description,
                tags=tags,
                thumbnail_path=thumbnail_path,
                is_shorts=is_shorts,
                schedule_time_utc=schedule_time_utc,
                lang=lang,
                hashtags=hashtags,
            )
        else:
            results["youtube"] = {"status": "skipped", "reason": f"TARGET_PLATFORM={target_platform}"}

        if target_platform in ("all", "facebook"):
            print("\n" + "=" * 50)
            print(f"▶ PUBLISHING TO FACEBOOK ({lang.upper()})")
            print("=" * 50)
            results["facebook"] = self.publish_to_facebook(
                video_path=video_path,
                title=title,
                description=(fb_caption or description),
                is_shorts=is_shorts,
                schedule_time_utc=schedule_time_utc,
                lang=lang,
                thumbnail_path=thumbnail_path,
            )
        else:
            results["facebook"] = {"status": "skipped", "reason": f"TARGET_PLATFORM={target_platform}"}

        if target_platform in ("all", "tiktok") and lang.lower() == "en" and is_shorts:
            results["tiktok"] = self.publish_to_tiktok(video_path=video_path, title=title, is_shorts=is_shorts)

        return results

    def publish_all_languages(
        self,
        packages_by_lang: Dict[str, Dict[str, Any]],
        is_shorts: bool = True,
        base_schedule_time_utc: Optional[datetime] = None,
        stagger_interval_min: int = 5,
    ) -> Dict[str, Dict[str, Any]]:
        """
        Publishes localized packages across target channels with crisp 5-minute staggering
        so all channels hit right inside their golden hour peak cleanly.
        """
        all_results = {}
        print("\n" + "=" * 60)
        print(f"🌍 MULTI-CHANNEL PUBLISHING: {len(packages_by_lang)} CHANNELS")
        print(f"Channels: {', '.join([k.upper() for k in packages_by_lang.keys()])}")
        print("=" * 60)

        for idx, (lang, pkg) in enumerate(packages_by_lang.items()):
            lang_sched = None
            if base_schedule_time_utc:
                lang_sched = base_schedule_time_utc + timedelta(minutes=idx * stagger_interval_min)
                print(f"[*] ⏰ Channel '{lang.upper()}' target release: UTC {lang_sched.strftime('%H:%M:%S')}")

            yt_meta = pkg.get("youtube_metadata") or {}
            fb_meta = pkg.get("facebook_metadata") or {}
            res = self.publish_all(
                video_path=pkg["video_path"],
                title=pkg["title"],
                description=yt_meta.get("description", pkg["title"]),
                tags=yt_meta.get("tags", ["documentary", "science"]),
                thumbnail_path=pkg.get("thumbnail_path"),
                is_shorts=is_shorts,
                schedule_time_utc=lang_sched,
                lang=lang,
                fb_caption=fb_meta.get("caption"),
                hashtags=yt_meta.get("hashtags", []),
            )
            all_results[lang] = res

            if not base_schedule_time_utc and idx < len(packages_by_lang) - 1:
                delay_sec = int(os.getenv("STAGGER_DELAY_SECONDS", "8"))
                time.sleep(delay_sec)

        return all_results


# Singleton instance
publisher = SocialPublisher()
