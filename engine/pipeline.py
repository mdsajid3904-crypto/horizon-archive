"""
Horizon Archive - Master Automation Pipeline Coordinator
Integrates script generation, native localization, WordBoundary TTS & ASS subtitles,
Halal media & SFX mixing, anti-duplicate variation, multi-region 1.5h pre-scheduling,
auto-commenting, and clean Telegram reporting.
"""

import os
import time
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional, Tuple

from engine.config import (
    TEMP_DIR,
    OUTPUT_DIR,
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHAT_ID,
    SHORTS_MIN_DUR,
    SHORTS_MAX_DUR,
    MEDIUM_MIN_DUR,
    MEDIUM_MAX_DUR,
    DEEP_DIVE_MIN_DUR,
    DEEP_DIVE_MAX_DUR,
    get_active_languages,
    get_channel_profile,
)
from engine.db import db
from engine.script_generator import script_gen
from engine.voice_synthesizer import voice_engine
from engine.media_fetcher import media_fetcher
from engine.audio_mixer import audio_mixer
from engine.video_composer import video_composer
from engine.thumbnail_generator import thumbnail_gen


def send_telegram_notification(message: str):
    """Sends immediate execution summary alert to user's Telegram."""
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        data = urllib.parse.urlencode({
            "chat_id": TELEGRAM_CHAT_ID,
            "text": message,
            "disable_web_page_preview": "true",
        }).encode("utf-8")
        req = urllib.request.Request(url, data=data)
        urllib.request.urlopen(req, timeout=15)
    except Exception as e:
        print(f"[WARN] Failed sending Telegram alert: {e}")


def get_schedule_plan(now_utc: Optional[datetime] = None) -> Tuple[str, str, Optional[datetime]]:
    """
    Determines exact (mode, region, target_publish_utc) for 5-6h advance pre-generation windows:
    - 01:00-07:30 UTC (Starts 03:07 UTC / 09:07 AM BST) -> Target 09:00 UTC (03:00 PM BST / 18:00 JST&KST): Asia Shorts ('ja', 'ko')
    - 07:30-14:30 UTC (Starts 11:07 UTC / 05:07 PM BST) -> Target 16:00 UTC (10:00 PM BST / 17:00 CET / 11:00 EST): West Shorts ('en','es','de','fr','pt')
    - 14:30-24:00 UTC (Starts 17:07 UTC / 11:07 PM BST) -> Target 22:00 UTC (04:00 AM BST / 17:00 EST): All 7 channels:
        Mon & Wed = 'medium' (8-12m), Fri = 'deep_dive' (30-40m), Tue/Thu/Sat/Sun = 'short'
    """
    now = now_utc or datetime.now(timezone.utc)
    utc_day = now.strftime("%a")
    hour_float = now.hour + (now.minute / 60.0)

    settings = db.get_dashboard_settings()
    long_enabled = settings.get("long_engine_enabled", True)

    target: Optional[datetime] = None
    mode = "short"
    region = "all"

    if 1.0 <= hour_float < 7.5:
        target = now.replace(hour=9, minute=0, second=0, microsecond=0)
        mode = "short"
        region = "asia"
    elif 7.5 <= hour_float < 14.5:
        target = now.replace(hour=16, minute=0, second=0, microsecond=0)
        mode = "short"
        region = "west"
    elif 14.5 <= hour_float <= 24.0 or 0.0 <= hour_float < 1.0:
        target = now.replace(hour=22, minute=0, second=0, microsecond=0)
        region = "all"
        if long_enabled:
            if utc_day in ["Mon", "Wed"]:
                mode = "medium"
            elif utc_day == "Fri":
                mode = "deep_dive"
            else:
                mode = "short"

    if target and (target - now).total_seconds() < 780:
        target = None

    return mode, region, target


def _calibrate_voice(
    text: str,
    voice_path: str,
    voice_name: Optional[str],
    min_dur: float,
    max_dur: float,
    target_match_dur: Optional[float] = None,
) -> Tuple[list, float]:
    """Synthesizes speech cleanly and adjusts speed if outside target monetization duration window."""
    bounds = voice_engine.synthesize(text, voice_path, rate="+0%", voice=voice_name)
    dur = bounds[-1]["end"] if bounds else min_dur

    desired_target = target_match_dur or ((min_dur + max_dur) / 2.0)

    if dur < min_dur or dur > max_dur or (target_match_dur and dur > target_match_dur + 2.5):
        ratio = ((dur - desired_target) / max(1.0, desired_target)) * 100.0
        rate_adj = max(-18, min(22, int(round(ratio))))
        if abs(rate_adj) >= 3:
            rate_str = f"+{rate_adj}%" if rate_adj > 0 else f"{rate_adj}%"
            print(f"  [*] Calibrating speech rate to {rate_str} (measured {dur:.1f}s -> target ~{desired_target:.1f}s)...")
            bounds = voice_engine.synthesize(text, voice_path, rate=rate_str, voice=voice_name)
            dur = bounds[-1]["end"] if bounds else dur

    return bounds, dur


def _compute_scene_durations(scenes: list, total_dur: float, min_scene_sec: float = 2.8) -> list:
    total_chars = sum(max(1, len(s.get("narration", ""))) for s in scenes)
    durs = []
    for s in scenes:
        c = max(1, len(s.get("narration", "")))
        d = max(min_scene_sec, (c / max(1, total_chars)) * total_dur)
        durs.append(d)
    s_sum = max(0.1, sum(durs))
    return [(d / s_sum) * total_dur for d in durs]


def _format_telegram_report(
    header: str,
    title: str,
    duration_label: str,
    core_subject: str,
    pub_results: Dict[str, Dict[str, Any]],
) -> str:
    lines = []
    for l_code, l_res in pub_results.items():
        yt = l_res.get("youtube", {})
        fb = l_res.get("facebook", {})
        yt_s = yt.get("link") or f"{yt.get('status', 'n/a')} ({str(yt.get('error', yt.get('reason', '')))[:60]})"
        fb_s = fb.get("link") or f"{fb.get('status', 'n/a')} ({str(fb.get('error', fb.get('reason', '')))[:60]})"
        lines.append(f"🌐 [{l_code.upper()}]:\n  🔴 YouTube: {yt_s}\n  🔵 Facebook: {fb_s}")

    return (
        f"{header}\n\n"
        f"📌 Title: {title}\n"
        f"⏱ Duration: {duration_label}\n"
        f"🏷 Topic: {core_subject}\n\n"
        + "\n\n".join(lines)
        + "\n\n🌟 Horizon Archive 100% Autonomous Factory"
    )


def _cleanup_workspace_artifacts():
    """Removes all generated video, audio, image, and subtitle files after publishing completes."""
    removed = 0
    for folder in (TEMP_DIR, OUTPUT_DIR):
        if not folder.exists():
            continue
        for item in folder.iterdir():
            try:
                if item.is_file() or item.is_symlink():
                    item.unlink(missing_ok=True)
                    removed += 1
            except Exception:
                pass
    if removed:
        print(f"[✓] Post-upload cleanup removed {removed} temporary & rendered media files.")


def _generate_unique_script(generator_fn, custom_topic: Optional[str], attempts: int = 2) -> Dict[str, Any]:
    """Generates script and re-rolls if it collides with db.is_topic_or_script_duplicate."""
    data = generator_fn(custom_topic)
    if custom_topic:
        return data
    for _ in range(attempts):
        if not db.is_topic_or_script_duplicate(
            data.get("topic_slug", ""),
            data.get("script_hash", ""),
            data.get("title", ""),
            data.get("core_subject", ""),
        ):
            return data
        print(f"[WARN] Duplicate topic '{data.get('topic_slug')}' detected — regenerating fresh topic...")
        data = generator_fn(None)
    return data


class VideoPipeline:
    def __init__(self):
        pass

    def run_shorts_pipeline(
        self,
        custom_topic: Optional[str] = None,
        region: str = "all",
        target_schedule_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Creates localized 9:16 Shorts/Reels strictly 46-56s with exact WordBoundary captions."""
        print("\n" + "=" * 60)
        print(f"🎬 STARTING HORIZON ARCHIVE SHORTS PIPELINE (Region: {region.upper()})")
        print("=" * 60)

        if not db.acquire_lock("video_generation", "shorts_pipeline"):
            print("[WARN] Another generation job lock active. Continuing carefully...")

        try:
            active_langs = get_active_languages(region=region)
            print(f"[*] Target Languages ({region.upper()}): {', '.join(l.upper() for l in active_langs)}")

            print("[1/6] Generating viral Halal Shorts script...")
            script_data = _generate_unique_script(script_gen.generate_shorts_script, custom_topic)
            title = script_data.get("title", "Horizon Mystery")
            topic_slug = script_data.get("topic_slug", f"horizon-{int(time.time())}")
            core_subject = script_data.get("core_subject", "Science Mystery")
            script_hash = script_data.get("script_hash", "hash")
            scenes = script_data.get("scenes", [])
            if not scenes:
                raise RuntimeError("Script generator returned no scenes.")
            print(f"  [✓] Master Title: {title} ({len(scenes)} scenes)")

            print("[2/6] Computing master voice pacing & subtitles...")
            full_en = " ".join([s["narration"] for s in scenes])
            en_voice = str(TEMP_DIR / f"{topic_slug}_en_voice.mp3")
            en_boundaries, en_dur = _calibrate_voice(
                full_en, en_voice, get_channel_profile("en").get("voice"), SHORTS_MIN_DUR, SHORTS_MAX_DUR
            )
            scene_durations = _compute_scene_durations(scenes, en_dur, min_scene_sec=2.8)
            print(f"  [✓] Master Duration Baseline: {en_dur:.2f}s")

            print("[3/6] Fetching 9:16 Halal visuals & rendering shared base clips (+4s tail cushion)...")
            rendered_clips = []
            for i, scene in enumerate(scenes):
                dur = scene_durations[i]
                pad = 4.0 if i == len(scenes) - 1 else 0.0
                media_path, media_type, _ = media_fetcher.fetch_scene_visual(
                    i + 1,
                    scene.get("visual_keywords", "deep space nebula"),
                    scene.get("flux_prompt", "8k anamorphic film photography cosmos"),
                    is_shorts=True,
                )
                clip_path = video_composer.render_scene_clip(
                    media_path, media_type, dur, i + 1, is_shorts=True, pad_tail_seconds=pad
                )
                rendered_clips.append(clip_path)

            print("[4/6] Localizing, synthesizing WordBoundary ASS & rendering target channels...")
            packages_by_lang: Dict[str, Dict[str, Any]] = {}

            def _build_lang_short(lang: str) -> Tuple[str, Dict[str, Any]]:
                chan_prof = get_channel_profile(lang)
                if lang == "en":
                    pkg_script = script_data
                    l_voice = en_voice
                    l_bounds = en_boundaries
                    l_dur = en_dur
                else:
                    print(f"  [*] Translating Shorts package -> {lang.upper()}...")
                    pkg_script = script_gen.translate_script_package(script_data, lang)
                    l_voice = str(TEMP_DIR / f"{topic_slug}_{lang}_voice.mp3")
                    l_narration = " ".join([s.get("narration", "") for s in pkg_script.get("scenes", scenes)])
                    l_bounds, l_dur = _calibrate_voice(
                        l_narration,
                        l_voice,
                        chan_prof.get("voice"),
                        SHORTS_MIN_DUR,
                        min(SHORTS_MAX_DUR, en_dur + 3.0),
                        target_match_dur=min(en_dur, 52.0),
                    )

                l_scenes = pkg_script.get("scenes", scenes)
                l_ass = str(TEMP_DIR / f"{topic_slug}_{lang}_subtitles.ass")
                l_mixed = str(TEMP_DIR / f"{topic_slug}_{lang}_mixed.aac")
                l_out = f"HorizonArchive_Short_{topic_slug}_{lang}.mp4" if lang != "en" else f"HorizonArchive_Short_{topic_slug}.mp4"

                voice_engine.generate_ass_subtitles(l_bounds, l_ass, is_shorts=True, lang=lang)
                l_scene_durs = _compute_scene_durations(l_scenes, l_dur, min_scene_sec=2.5)
                audio_mixer.mix_scene_audio(l_voice, l_scenes, l_scene_durs, l_mixed, lang=lang)

                l_mp4 = video_composer.compose_final_video(
                    rendered_clips, l_mixed, l_ass, l_dur, l_out, is_shorts=True, lang=lang
                )
                return lang, {
                    "video_path": l_mp4,
                    "title": pkg_script.get("title", title),
                    "duration": l_dur,
                    "youtube_metadata": pkg_script.get("youtube_metadata"),
                    "facebook_metadata": pkg_script.get("facebook_metadata"),
                    "tiktok_metadata": pkg_script.get("tiktok_metadata"),
                }

            # Translate LLM scripts sequentially (respecting API limits), compose FFmpeg in 2 workers
            # Better yet: translate & synthesize first, compose parallel 2 workers
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = {pool.submit(_build_lang_short, l): l for l in active_langs}
                for fut in as_completed(futures):
                    lang_key = futures[fut]
                    try:
                        k, val = fut.result()
                        packages_by_lang[k] = val
                    except Exception as le:
                        print(f"[ERROR] Failed generating Short for '{lang_key}': {le}")

            # Preserve deterministic language ordering
            ordered_pkgs = {l: packages_by_lang[l] for l in active_langs if l in packages_by_lang}

            print("[5/6] Recording topic in Anti-Duplicate Shield...")
            db.record_used_topic(topic_slug, core_subject, title, script_hash, "short")
            primary_pkg = next(iter(ordered_pkgs.values()), {})
            video_id = db.create_video_record({
                "topic_slug": topic_slug,
                "title": title,
                "script_hash": script_hash,
                "video_type": "short",
                "storage_path": primary_pkg.get("video_path", ""),
                "review_status": "pending_review",
                "metadata": {
                    "region": region,
                    "duration": en_dur,
                    "languages": list(ordered_pkgs.keys()),
                    "youtube": script_data.get("youtube_metadata"),
                    "facebook": script_data.get("facebook_metadata"),
                },
            })

            print("[6/6] Multi-Channel Publishing & Engagement...")
            settings = db.get_dashboard_settings()
            master_mode = os.getenv("MASTER_MODE") or settings.get("master_mode", "full_auto")

            if master_mode == "full_auto" and ordered_pkgs:
                sched = target_schedule_utc
                if sched and (sched.timestamp() - time.time()) < 780:
                    print("[*] Schedule time already near/passed; switching to immediate publish...")
                    sched = None

                from engine.publisher import publisher
                pub_results = publisher.publish_all_languages(
                    packages_by_lang=ordered_pkgs,
                    is_shorts=True,
                    base_schedule_time_utc=sched,
                    stagger_interval_min=5,
                )

                first_res = next(iter(pub_results.values()), {})
                db.update_video_status(video_id, {
                    "review_status": "published",
                    "yt_status": "posted" if any(r.get("youtube", {}).get("status") == "success" for r in pub_results.values()) else "failed",
                    "fb_status": "posted" if any(r.get("facebook", {}).get("status") == "success" for r in pub_results.values()) else "failed",
                    "tt_status": "posted" if first_res.get("tiktok", {}).get("status") == "success" else "failed",
                })

                if sched:
                    bst_str = (sched + timedelta(hours=6)).strftime("%I:%M %p")
                    header = (
                        f"⏰ PRE-SCHEDULED ({region.upper()}) READY!\n"
                        f"🎯 Launch: {bst_str} BST ({sched.strftime('%H:%M')} UTC)\n"
                        f"✨ {len(pub_results)} Channels Locked & Subtitled!"
                    )
                else:
                    header = f"🚀 PUBLISHED LIVE ({len(pub_results)} CHANNELS - {region.upper()})!"

                send_telegram_notification(_format_telegram_report(
                    header, title, f"{en_dur:.1f}s", core_subject, pub_results
                ))

            return {"status": "success", "video_id": video_id, "video_path": primary_pkg.get("video_path"), "packages": ordered_pkgs}
        except Exception as e:
            err_msg = f"⚠️ HORIZON PIPELINE ERROR (Shorts - {region.upper()}):\n\n❌ {str(e)[:300]}\n\nServer will automatically retry on next schedule."
            print(f"[FATAL] Pipeline error: {e}")
            send_telegram_notification(err_msg)
            raise e
        finally:
            db.release_lock("video_generation")
            _cleanup_workspace_artifacts()

    def run_long_video_pipeline(
        self,
        custom_topic: Optional[str] = None,
        is_deep_dive: bool = False,
        region: str = "all",
        target_schedule_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Creates localized 16:9 Documentaries (8-12m Medium or 30-40m Deep-Dive) across target channels."""
        doc_label = "30-40M DEEP-DIVE DOCUMENTARY" if is_deep_dive else "8-12M MEDIUM DOCUMENTARY"
        print("\n" + "=" * 60)
        print(f"🎥 STARTING {doc_label} (Region: {region.upper()})")
        print("=" * 60)

        if not db.acquire_lock("video_generation", "long_pipeline"):
            print("[WARN] Another generation job lock active. Continuing carefully...")

        try:
            active_langs = get_active_languages(region=region)
            print(f"[*] Target Languages ({region.upper()}): {', '.join(l.upper() for l in active_langs)}")

            print(f"[1/7] Generating {doc_label} script...")
            gen_fn = script_gen.generate_deep_dive_script if is_deep_dive else script_gen.generate_long_script
            script_data = _generate_unique_script(gen_fn, custom_topic)
            title = script_data["title"]
            thumb_title = script_data.get("thumbnail_title", title[:24])
            thumb_flux_p = script_data.get("thumbnail_flux_prompt", "cosmic horizon light against deep void")
            topic_slug = script_data["topic_slug"]
            core_subject = script_data["core_subject"]
            script_hash = script_data["script_hash"]
            scenes = script_data["scenes"]
            print(f"  [✓] Master Title: {title} ({len(scenes)} scenes)")

            min_dur = DEEP_DIVE_MIN_DUR if is_deep_dive else MEDIUM_MIN_DUR
            max_dur = DEEP_DIVE_MAX_DUR if is_deep_dive else MEDIUM_MAX_DUR

            print("[2/7] Generating base thumbnail artwork & voice baseline...")
            en_thumb = thumbnail_gen.generate_thumbnail(thumb_title, thumb_flux_p, f"Thumbnail_{topic_slug}_en.jpg", lang="en")
            # Copy background master once so all 7 thumbnails share clean 8K art instantaneously
            master_bg = TEMP_DIR / f"thumb_bg_en.png"
            for l in active_langs:
                l_bg = TEMP_DIR / f"thumb_bg_{l}.png"
                if l != "en" and master_bg.exists() and not l_bg.exists():
                    l_bg.write_bytes(master_bg.read_bytes())

            print("[3/7] Synthesizing English baseline narration...")
            full_en = " ".join([s["narration"] for s in scenes])
            en_voice = str(TEMP_DIR / f"{topic_slug}_en_long_voice.mp3")
            en_bounds, en_dur = _calibrate_voice(
                full_en, en_voice, get_channel_profile("en").get("voice"), min_dur, max_dur
            )
            scene_durations = _compute_scene_durations(scenes, en_dur, min_scene_sec=6.0)
            print(f"  [✓] Baseline Duration: {en_dur / 60:.2f} minutes")

            print("[4/7] Fetching 16:9 Halal stock clips & rendering base visuals (+15s tail cushion)...")
            rendered_clips = []
            for i, scene in enumerate(scenes):
                dur = scene_durations[i]
                pad = 15.0 if i == len(scenes) - 1 else 0.0
                media_path, media_type, _ = media_fetcher.fetch_scene_visual(
                    i + 1,
                    scene.get("visual_keywords", "deep cosmos stars"),
                    scene.get("flux_prompt", "8k anamorphic film photography cosmos"),
                    is_shorts=False,
                )
                clip_path = video_composer.render_scene_clip(
                    media_path, media_type, dur, i + 1, is_shorts=False, pad_tail_seconds=pad
                )
                rendered_clips.append(clip_path)

            print("[5/7] Localizing, generating native thumbnails & rendering MP4s...")
            packages_by_lang: Dict[str, Dict[str, Any]] = {}

            def _build_lang_long(lang: str) -> Tuple[str, Dict[str, Any]]:
                chan_prof = get_channel_profile(lang)
                if lang == "en":
                    pkg_script = script_data
                    l_thumb = en_thumb
                    l_voice = en_voice
                    l_bounds = en_bounds
                    l_dur = en_dur
                else:
                    print(f"  [*] Translating Documentary package -> {lang.upper()}...")
                    pkg_script = script_gen.translate_script_package(script_data, lang)
                    l_thumb_title = pkg_script.get("thumbnail_title", thumb_title)
                    l_thumb = thumbnail_gen.generate_thumbnail(
                        l_thumb_title, thumb_flux_p, f"Thumbnail_{topic_slug}_{lang}.jpg", lang=lang, reuse_bg=True
                    )
                    l_voice = str(TEMP_DIR / f"{topic_slug}_{lang}_long_voice.mp3")
                    l_text = " ".join([s.get("narration", "") for s in pkg_script.get("scenes", scenes)])
                    l_bounds, l_dur = _calibrate_voice(
                        l_text,
                        l_voice,
                        chan_prof.get("voice"),
                        min_dur,
                        min(max_dur, en_dur + 12.0),
                        target_match_dur=en_dur,
                    )

                l_scenes = pkg_script.get("scenes", scenes)
                l_ass = str(TEMP_DIR / f"{topic_slug}_{lang}_long_subtitles.ass")
                l_mixed = str(TEMP_DIR / f"{topic_slug}_{lang}_long_mixed.aac")
                l_out = f"HorizonArchive_Doc_{topic_slug}_{lang}.mp4" if lang != "en" else f"HorizonArchive_Doc_{topic_slug}.mp4"

                voice_engine.generate_ass_subtitles(l_bounds, l_ass, is_shorts=False, lang=lang)
                l_scene_durs = _compute_scene_durations(l_scenes, l_dur, min_scene_sec=5.0)
                audio_mixer.mix_scene_audio(l_voice, l_scenes, l_scene_durs, l_mixed, lang=lang)

                l_mp4 = video_composer.compose_final_video(
                    rendered_clips, l_mixed, l_ass, l_dur, l_out, is_shorts=False, lang=lang
                )
                return lang, {
                    "video_path": l_mp4,
                    "title": pkg_script.get("title", title),
                    "thumbnail_path": l_thumb,
                    "duration": l_dur,
                    "youtube_metadata": pkg_script.get("youtube_metadata"),
                    "facebook_metadata": pkg_script.get("facebook_metadata"),
                    "tiktok_metadata": pkg_script.get("tiktok_metadata"),
                }

            workers = 1 if is_deep_dive else 2
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {pool.submit(_build_lang_long, l): l for l in active_langs}
                for fut in as_completed(futures):
                    lang_key = futures[fut]
                    try:
                        k, val = fut.result()
                        packages_by_lang[k] = val
                    except Exception as le:
                        print(f"[ERROR] Failed generating Doc for '{lang_key}': {le}")

            ordered_pkgs = {l: packages_by_lang[l] for l in active_langs if l in packages_by_lang}

            print("[6/7] Recording in Database (constraint-compliant 'long')...")
            db.record_used_topic(topic_slug, core_subject, title, script_hash, "long")
            primary_pkg = next(iter(ordered_pkgs.values()), {})
            video_id = db.create_video_record({
                "topic_slug": topic_slug,
                "title": title,
                "script_hash": script_hash,
                "video_type": "long",
                "storage_path": primary_pkg.get("video_path", ""),
                "thumbnail_path": primary_pkg.get("thumbnail_path", en_thumb),
                "review_status": "pending_review",
                "metadata": {
                    "format": "deep_dive" if is_deep_dive else "medium",
                    "region": region,
                    "duration": en_dur,
                    "languages": list(ordered_pkgs.keys()),
                    "youtube": script_data.get("youtube_metadata"),
                    "facebook": script_data.get("facebook_metadata"),
                },
            })

            print("[7/7] Multi-Channel Publishing & Engagement...")
            settings = db.get_dashboard_settings()
            master_mode = os.getenv("MASTER_MODE") or settings.get("master_mode", "full_auto")

            if master_mode == "full_auto" and ordered_pkgs:
                sched = target_schedule_utc
                if sched and (sched.timestamp() - time.time()) < 780:
                    print("[*] Schedule time already near/passed; switching to immediate publish...")
                    sched = None

                from engine.publisher import publisher
                pub_results = publisher.publish_all_languages(
                    packages_by_lang=ordered_pkgs,
                    is_shorts=False,
                    base_schedule_time_utc=sched,
                    stagger_interval_min=5,
                )

                db.update_video_status(video_id, {
                    "review_status": "published",
                    "yt_status": "posted" if any(r.get("youtube", {}).get("status") == "success" for r in pub_results.values()) else "failed",
                    "fb_status": "posted" if any(r.get("facebook", {}).get("status") == "success" for r in pub_results.values()) else "failed",
                    "tt_status": "disabled",
                })

                if sched:
                    bst_str = (sched + timedelta(hours=6)).strftime("%I:%M %p")
                    header = (
                        f"⏰ {doc_label} PRE-SCHEDULED!\n"
                        f"🎯 Launch: {bst_str} BST ({sched.strftime('%H:%M')} UTC)\n"
                        f"✨ {len(pub_results)} Channels Ready!"
                    )
                else:
                    header = f"🚀 {doc_label} PUBLISHED ({len(pub_results)} CHANNELS)!"

                send_telegram_notification(_format_telegram_report(
                    header, title, f"{en_dur / 60:.1f} min", core_subject, pub_results
                ))

            return {"status": "success", "video_id": video_id, "video_path": primary_pkg.get("video_path"), "thumbnail_path": primary_pkg.get("thumbnail_path"), "packages": ordered_pkgs}
        except Exception as e:
            err_msg = f"⚠️ HORIZON PIPELINE ERROR ({doc_label} - {region.upper()}):\n\n❌ {str(e)[:300]}\n\nServer will automatically retry on next schedule."
            print(f"[FATAL] Pipeline error: {e}")
            send_telegram_notification(err_msg)
            raise e
        finally:
            db.release_lock("video_generation")
            _cleanup_workspace_artifacts()

    def run_medium_video_pipeline(
        self,
        custom_topic: Optional[str] = None,
        region: str = "all",
        target_schedule_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        return self.run_long_video_pipeline(
            custom_topic=custom_topic, is_deep_dive=False, region=region, target_schedule_utc=target_schedule_utc
        )

    def run_deep_dive_video_pipeline(
        self,
        custom_topic: Optional[str] = None,
        region: str = "all",
        target_schedule_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        return self.run_long_video_pipeline(
            custom_topic=custom_topic, is_deep_dive=True, region=region, target_schedule_utc=target_schedule_utc
        )


# Singleton instance
pipeline = VideoPipeline()
