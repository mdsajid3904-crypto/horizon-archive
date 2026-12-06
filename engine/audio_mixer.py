"""
Horizon Archive - 100% Halal Audio Mixer Module
Mixes natural ambient soundscapes (ocean, space, wind, rain, whooshes)
with randomized start offsets (-ss), smooth scene fade transitions,
and normalizes final audio to broadcast -14 LUFS using FFmpeg.
STRICTLY ZERO MUSIC / ZERO INSTRUMENTS.
"""

import os
import random
import subprocess
from pathlib import Path
from typing import List, Dict, Any

from engine.config import (
    FFMPEG_EXE,
    SFX_DIR,
    TEMP_DIR,
    TARGET_LUFS
)

class AudioMixer:
    def __init__(self):
        self.ffmpeg = FFMPEG_EXE
        self.sfx_dir = SFX_DIR

    def mix_scene_audio(
        self,
        voice_audio_path: str,
        scenes: List[Dict[str, Any]],
        scene_durations: List[float],
        output_audio_path: str,
        lang: str = "en"
    ) -> str:
        """
        Creates a dynamically matched, non-repetitive ambient track and
        mixes it subtly (-22dB) under the voiceover, normalized to -14 LUFS.
        """
        ambient_segments = []

        # 1. Prepare ambient clip for each scene
        for i, scene in enumerate(scenes):
            dur = scene_durations[i] if i < len(scene_durations) else 6.0
            theme = scene.get("sfx_theme", "space").lower()
            if theme not in ["ocean", "space", "wind", "rain"]:
                theme = "space"

            # Pick random variation 1, 2, or 3
            var_idx = random.randint(1, 3)
            sfx_file = self.sfx_dir / theme / f"{theme}_{var_idx}.mp3"
            if not sfx_file.exists():
                files = list((self.sfx_dir / theme).glob("*.mp3"))
                sfx_file = files[0] if files else self.sfx_dir / "space" / "space_1.mp3"

            rand_offset = random.uniform(2.0, 25.0)
            seg_out = str(TEMP_DIR / f"amb_seg_{lang}_{i}.mp3")

            fade_in_d = min(0.6, dur / 3)
            fade_out_d = min(0.6, dur / 3)
            fade_out_st = max(0, dur - fade_out_d)

            cmd = [
                self.ffmpeg, "-y",
                "-ss", f"{rand_offset:.2f}",
                "-i", str(sfx_file),
                "-t", f"{dur:.2f}",
                "-af", f"afade=t=in:ss=0:d={fade_in_d:.2f},afade=t=out:st={fade_out_st:.2f}:d={fade_out_d:.2f}",
                "-c:a", "libmp3lame",
                seg_out
            ]
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            ambient_segments.append(seg_out)

        # 2. Concatenate ambient segments into one continuous background track
        concat_txt = str(TEMP_DIR / f"ambient_concat_{lang}.txt")
        with open(concat_txt, "w", encoding="utf-8") as f:
            for seg in ambient_segments:
                clean_seg = seg.replace("\\", "/")
                f.write(f"file '{clean_seg}'\n")

        full_ambient = str(TEMP_DIR / f"full_ambient_{lang}.mp3")
        concat_cmd = [
            self.ffmpeg, "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", concat_txt,
            "-c:a", "libmp3lame",
            full_ambient
        ]
        subprocess.run(concat_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        # 3. Mix ambient under voiceover (-22dB ducking) & normalize to -14 LUFS
        print(f"[*] Mixing Voiceover and Halal Ambient SFX (Normalizing to {TARGET_LUFS} LUFS)...")
        filter_complex = (
            f"[1:a]volume=0.08[sfx];"
            f"[0:a][sfx]amix=inputs=2:duration=first:dropout_transition=2,"
            f"loudnorm=I={TARGET_LUFS}:LRA=7:TP=-1.5[aout]"
        )

        mix_cmd = [
            self.ffmpeg, "-y",
            "-i", voice_audio_path,
            "-i", full_ambient,
            "-filter_complex", filter_complex,
            "-map", "[aout]",
            "-c:a", "aac",
            "-b:a", "192k",
            output_audio_path
        ]
        res = subprocess.run(mix_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if res.returncode != 0:
            print("[WARN] loudnorm filter failed, using basic mixing fallback...")
            fallback_cmd = [
                self.ffmpeg, "-y",
                "-i", voice_audio_path,
                "-i", full_ambient,
                "-filter_complex", "[1:a]volume=0.08[sfx];[0:a][sfx]amix=inputs=2:duration=first",
                "-c:a", "aac",
                "-b:a", "192k",
                output_audio_path
            ]
            subprocess.run(fallback_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        print(f"[✓] Halal mixed broadcast audio ready: {output_audio_path}")
        return output_audio_path

# Singleton instance
audio_mixer = AudioMixer()
