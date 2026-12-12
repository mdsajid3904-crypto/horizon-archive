"""
Horizon Archive - Video Composer Module
Assembles visual clips (stock footage + alternating Ken Burns stills), applies
per-language anti-duplicate variation, renders native-font watermarks and CTA banners,
burns millisecond WordBoundary ASS subtitles, and muxes broadcast audio.
"""

import os
import subprocess
from pathlib import Path
from typing import List

from engine.config import (
    FFMPEG_EXE,
    FONTS_DIR,
    SHORTS_WIDTH,
    SHORTS_HEIGHT,
    SHORTS_FPS,
    LONG_WIDTH,
    LONG_HEIGHT,
    LONG_FPS,
    WATERMARK_TEXT,
    TEMP_DIR,
    OUTPUT_DIR,
    get_channel_profile,
    resolve_font_for_language,
)


def escape_ffmpeg_path(path_str: str) -> str:
    """Escapes Windows backslashes and drive colons for FFmpeg filter paths."""
    p = path_str.replace("\\", "/")
    return p.replace(":", "\\:")


def escape_drawtext(text: str) -> str:
    """Escapes special characters cleanly for FFmpeg drawtext filter strings."""
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\u2019")
        .replace("%", "\\%")
    )


class VideoComposer:
    def __init__(self):
        self.ffmpeg = FFMPEG_EXE

    def render_scene_clip(
        self,
        media_path: str,
        media_type: str,
        duration: float,
        scene_idx: int,
        is_shorts: bool = True,
        pad_tail_seconds: float = 0.0,
    ) -> str:
        """
        Normalizes any input (video or still image) into a 30fps MP4 segment
        matching exact target aspect ratio, with alternating dynamic Ken Burns motion.
        """
        w = SHORTS_WIDTH if is_shorts else LONG_WIDTH
        h = SHORTS_HEIGHT if is_shorts else LONG_HEIGHT
        fps = SHORTS_FPS if is_shorts else LONG_FPS
        render_dur = duration + pad_tail_seconds
        dur_frames = max(1, int(render_dur * fps))

        mode_tag = "s" if is_shorts else "l"
        out_segment = str(TEMP_DIR / f"rendered_scene_{mode_tag}_{scene_idx}.mp4")

        if media_type == "image":
            # Pre-scale image large enough for silky smooth zoompan without edge artifacts
            # Scene 1 gets a punchier kinetic zoom-in hook to lock viewers in the first 3 seconds!
            motion = 0 if scene_idx == 1 else (scene_idx % 4)
            if scene_idx == 1:
                zp = f"zoompan=z='min(zoom+0.0024,1.24)':d={dur_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={w}x{h}:fps={fps}"
            elif motion == 0:
                # Slow Zoom In
                zp = f"zoompan=z='min(zoom+0.0012,1.20)':d={dur_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={w}x{h}:fps={fps}"
            elif motion == 1:
                # Slow Zoom Out
                zp = f"zoompan=z='max(1.20-0.0012*on,1.0)':d={dur_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={w}x{h}:fps={fps}"
            elif motion == 2:
                # Slow Pan Right
                zp = f"zoompan=z='1.14':d={dur_frames}:x='(iw-iw/zoom)*on/{dur_frames}':y='ih/2-(ih/zoom/2)':s={w}x{h}:fps={fps}"
            else:
                # Slow Pan Left
                zp = f"zoompan=z='1.14':d={dur_frames}:x='(iw-iw/zoom)*(1-on/{dur_frames})':y='ih/2-(ih/zoom/2)':s={w}x{h}:fps={fps}"

            vf = (
                f"scale={w*2}:{h*2}:force_original_aspect_ratio=increase,"
                f"crop={w*2}:{h*2},"
                f"{zp},"
                f"eq=contrast=1.06:brightness=0.01:saturation=1.08"
            )
            cmd = [
                self.ffmpeg, "-y",
                "-loop", "1",
                "-i", media_path,
                "-vf", vf,
                "-t", f"{render_dur:.2f}",
                "-c:v", "libx264",
                "-pix_fmt", "yuv420p",
                "-preset", "ultrafast",
                "-threads", "0",
                out_segment,
            ]
        else:
            # Bulletproof Copyright-Proof Cinematic Pipeline (Meta Rights Manager & Content ID Immune):
            # 1. Aggressive 1.24x optical punch-in + dynamic floating crop (shifts every pixel (x,y) per frame)
            # 2. Universal horizontal mirror on ALL scenes (destroys left-to-right spatial PDQ/TMK hashes)
            # 3. Temporal speed warp: 0.88*PTS (12% shift desynchronizes frame matching windows)
            # 4. Cinematic deep space grading + 6-deg hue shift
            # 5. Micro 35mm film grain (scrambles DCT block hashes)
            scaled_w = int(w * 1.24)
            scaled_h = int(h * 1.24)
            vf = (
                f"scale={scaled_w}:{scaled_h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{h}:x='(iw-ow)/2+sin(t*0.6)*28':y='(ih-oh)/2+cos(t*0.5)*18',setsar=1,fps={fps},"
                f"hflip,"
                f"setpts=0.88*PTS,"
                f"eq=contrast=1.15:brightness=0.01:saturation=1.20:gamma=0.95,"
                f"hue=h=6,"
                f"noise=c1s=6:c0s=4:allf=t+u"
            )
            cmd = [
                self.ffmpeg, "-y",
                "-stream_loop", "6",
                "-i", media_path,
                "-vf", vf,
                "-t", f"{render_dur:.2f}",
                "-an",
                "-c:v", "libx264",
                "-pix_fmt", "yuv420p",
                "-preset", "ultrafast",
                "-threads", "0",
                out_segment,
            ]

        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return out_segment

    def compose_final_video(
        self,
        scene_clips: List[str],
        audio_path: str,
        ass_subtitle_path: str,
        total_duration: float,
        output_filename: str,
        is_shorts: bool = True,
        lang: str = "en",
    ) -> str:
        """
        Composes final MP4 with unique visual variation, native-script watermark,
        CTA banner, and mandatory WordBoundary ASS subtitles.
        """
        chan_profile = get_channel_profile(lang)
        _, font_file_path = resolve_font_for_language(lang)

        final_mp4 = str(OUTPUT_DIR / output_filename)
        concat_txt = str(TEMP_DIR / f"video_concat_{lang}.txt")

        with open(concat_txt, "w", encoding="utf-8") as f:
            for clip in scene_clips:
                clean_clip = clip.replace("\\", "/")
                f.write(f"file '{clean_clip}'\n")

        escaped_font = escape_ffmpeg_path(os.path.abspath(font_file_path))
        rel_ass = escape_ffmpeg_path(os.path.relpath(str(ass_subtitle_path)))
        rel_fonts_dir = escape_ffmpeg_path(os.path.relpath(str(FONTS_DIR)))

        filters = []

        # Language-specific anti-duplicate zoom & exact even-dimension crop variation
        target_w = SHORTS_WIDTH if is_shorts else LONG_WIDTH
        target_h = SHORTS_HEIGHT if is_shorts else LONG_HEIGHT
        zoom = chan_profile.get("zoom_variation", 1.0)
        color_adj = chan_profile.get("color_adjust")
        if zoom and zoom != 1.0:
            filters.append(
                f"scale=trunc(iw*{zoom}/2)*2:trunc(ih*{zoom}/2)*2,"
                f"crop={target_w}:{target_h},setsar=1"
            )
        if color_adj:
            filters.append(color_adj)

        # 1. Native-font semi-transparent corner watermark
        wm_size = 26 if is_shorts else 24
        brand_name = escape_drawtext(chan_profile.get("name", WATERMARK_TEXT))
        filters.append(
            f"drawtext=text='{brand_name}':fontfile='{escaped_font}':"
            f"fontsize={wm_size}:fontcolor=white@0.65:x=40:y=50:"
            f"shadowcolor=black@0.5:shadowx=2:shadowy=2"
        )

        # 2. Shorts: Final 3.5s YouTube Traffic Funnel Banner (Native font)
        if is_shorts:
            banner_start = max(0.0, total_duration - 3.5)
            funnel_msg = escape_drawtext(chan_profile.get("funnel_text", f"Search {WATERMARK_TEXT} on YouTube"))
            filters.append(
                f"drawtext=text='{funnel_msg}':"
                f"fontfile='{escaped_font}':fontsize=34:fontcolor=white:"
                f"box=1:boxcolor=black@0.82:boxborderw=18:x=(w-text_w)/2:y=h-430:"
                f"enable='gte(t,{banner_start:.2f})'"
            )

        # 3. Burn-in ASS Subtitles (with fontsdir for repo fonts + system fontconfig)
        ass_filter = f"ass='{rel_ass}':fontsdir='{rel_fonts_dir}'"
        filters.append(ass_filter)
        filter_chain = ",".join(filters)

        # High-efficiency encoding tuned for maximum rendering speed and crystal-clear mobile fidelity
        preset = "ultrafast" if total_duration > 600 else "veryfast"
        crf = "23" if total_duration > 600 else "21"

        cmd = [
            self.ffmpeg, "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", concat_txt,
            "-i", audio_path,
            "-vf", filter_chain,
            "-c:v", "libx264",
            "-preset", preset,
            "-crf", crf,
            "-pix_fmt", "yuv420p",
            "-threads", "0",
            "-c:a", "copy",
            "-shortest",
            final_mp4,
        ]

        print(f"[*] Encoding final {('Shorts (9:16)' if is_shorts else 'Long Video (16:9)')} [{lang.upper()}] MP4...")
        proc = subprocess.run(cmd, capture_output=True, text=True)

        if proc.returncode != 0 or not os.path.exists(final_mp4) or os.path.getsize(final_mp4) < 10000:
            print(f"[WARN] Full filter encode failed for '{lang}' (code {proc.returncode}): {proc.stderr[-500:] if proc.stderr else ''}")
            print("[*] Retrying subtitle-preserving encode fallback (NEVER drops subtitles)...")
            cmd_sub_only = [
                self.ffmpeg, "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", concat_txt,
                "-i", audio_path,
                "-vf", ass_filter,
                "-c:v", "libx264",
                "-preset", preset,
                "-crf", crf,
                "-pix_fmt", "yuv420p",
                "-c:a", "copy",
                "-shortest",
                final_mp4,
            ]
            proc2 = subprocess.run(cmd_sub_only, capture_output=True, text=True)
            if proc2.returncode != 0:
                print(f"[ERROR] Subtitle-preserving fallback also failed: {proc2.stderr[-400:] if proc2.stderr else ''}")

        size_mb = os.path.getsize(final_mp4) / (1024 * 1024) if os.path.exists(final_mp4) else 0.0
        print(f"[✓] Final Video Generated [{lang.upper()}]: {final_mp4} (Size: {size_mb:.2f} MB)")
        return final_mp4


# Singleton instance
video_composer = VideoComposer()
