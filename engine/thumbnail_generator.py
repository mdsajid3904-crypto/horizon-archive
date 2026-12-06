"""
Horizon Archive - High-CTR Viral Thumbnail Generator Module
Generates ultra-clickable 16:9 thumbnails for Long Documentaries:
- Cloudflare Flux AI (8 steps) creates clean, brand-free 8K cinematic photography
- Pillow renders massive static Black/ExtraBold typography with heavy strokes and auto-width fit.
"""

import os
import json
import base64
import urllib.request
from typing import List
from PIL import Image, ImageDraw, ImageFont, ImageEnhance

from engine.config import (
    CLOUDFLARE_ACCOUNT_ID,
    CLOUDFLARE_API_TOKEN,
    FONT_BLACK_PATH,
    OUTPUT_DIR,
    TEMP_DIR,
    resolve_font_for_language,
    sanitize_flux_prompt,
)


def _split_headline_lines(title_text: str, lang: str) -> List[str]:
    clean = (title_text or "THE UNKNOWN").strip()
    lang_lower = (lang or "en").lower()
    if lang_lower not in ["ja", "ko"]:
        clean = clean.upper()

    if lang_lower == "ja" and " " not in clean:
        if len(clean) > 16:
            clean = clean[:16]
        if len(clean) <= 8:
            return [clean]
        mid = len(clean) // 2
        best_split = mid
        for offset in range(0, 4):
            for pos in (mid + offset, mid - offset):
                if 2 <= pos <= len(clean) - 2 and clean[pos - 1] in ("の", "は", "が", "を", "に", "で", "と", "、", "？", "！"):
                    best_split = pos
                    break
            else:
                continue
            break
        return [clean[:best_split], clean[best_split:]]

    words = clean.split()
    if len(words) > 5:
        words = words[:5]
    if len(words) >= 4:
        mid = len(words) // 2
        return [" ".join(words[:mid]), " ".join(words[mid:])]
    elif len(words) >= 2 and sum(len(w) for w in words) > 14:
        mid = len(words) // 2
        return [" ".join(words[:mid]), " ".join(words[mid:])]
    return [" ".join(words)]


class ThumbnailGenerator:
    def __init__(self):
        self.cf_account = CLOUDFLARE_ACCOUNT_ID
        self.cf_token = CLOUDFLARE_API_TOKEN

    def generate_thumbnail(
        self,
        title_text: str,
        flux_prompt: str,
        output_filename: str = "thumbnail.jpg",
        lang: str = "en",
        reuse_bg: bool = False,
    ) -> str:
        """
        Creates a scroll-stopping 1920x1080 YouTube thumbnail with thick static Black/CJK typography
        auto-scaled to stay inside safe frame margins.
        """
        out_path = str(OUTPUT_DIR / output_filename)
        bg_path = str(TEMP_DIR / f"thumb_bg_{lang}.png")

        # 1. Generate clean text-free background via Cloudflare Flux (unless already copied/shared)
        if not (reuse_bg and os.path.exists(bg_path) and os.path.getsize(bg_path) > 5000):
            self._generate_background(flux_prompt, bg_path)

        # 2. Crop center band from 1024x1024 -> exact 16:9 ratio before scaling (prevents vertical squashing!)
        raw = Image.open(bg_path).convert("RGBA")
        rw, rh = raw.size
        target_ratio = 16.0 / 9.0
        cur_ratio = rw / max(1, rh)
        if cur_ratio < target_ratio:
            crop_h = int(rw / target_ratio)
            top = (rh - crop_h) // 2
            raw = raw.crop((0, top, rw, top + crop_h))
        elif cur_ratio > target_ratio:
            crop_w = int(rh * target_ratio)
            left = (rw - crop_w) // 2
            raw = raw.crop((left, 0, left + crop_w, rh))

        img = raw.resize((1920, 1080), Image.Resampling.LANCZOS)

        # Boost visual vibrancy and sharp documentary contrast
        rgb_tmp = img.convert("RGB")
        rgb_tmp = ImageEnhance.Color(rgb_tmp).enhance(1.32)
        rgb_tmp = ImageEnhance.Contrast(rgb_tmp).enhance(1.20)
        rgb_tmp = ImageEnhance.Sharpness(rgb_tmp).enhance(1.20)
        img = rgb_tmp.convert("RGBA")

        # Cinematic dark vignette & top-zone gradient backdrop for instant mobile readability
        overlay = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
        draw_ov = ImageDraw.Draw(overlay)
        for y in range(0, 560):
            # Strongest dark veil across top 55-420px where headline sits
            alpha = int(205 * max(0.0, 1.0 - (y / 560.0) ** 1.4))
            draw_ov.line([(0, y), (1920, y)], fill=(5, 8, 15, alpha))
        # Subtle bottom edge darken so bottom corners look rich
        for y in range(880, 1080):
            alpha = int(140 * ((y - 880) / 200.0))
            draw_ov.line([(0, y), (1920, y)], fill=(5, 8, 15, alpha))
        img = Image.alpha_composite(img, overlay)

        # 3. Render giant high-CTR headline in upper third (never touches YouTube duration badge!)
        draw = ImageDraw.Draw(img)
        lines = _split_headline_lines(title_text, lang)
        _, font_file = resolve_font_for_language(lang)
        if not os.path.exists(font_file):
            font_file = str(FONT_BLACK_PATH)

        # Dynamic width-fit so long German/Spanish/Japanese words NEVER clip horizontally
        font_size = 158 if len(lines) == 1 else 142
        font = ImageFont.truetype(font_file, font_size)
        while font_size > 68:
            max_line_w = max(draw.textbbox((0, 0), line, font=font)[2] - draw.textbbox((0, 0), line, font=font)[0] for line in lines)
            if max_line_w <= int(1920 * 0.86):
                break
            font_size -= 6
            font = ImageFont.truetype(font_file, font_size)

        line_heights = []
        for line in lines:
            bbox = draw.textbbox((0, 0), line, font=font)
            line_heights.append(bbox[3] - bbox[1])
        line_gap = 28
        y_cursor = 95 if len(lines) == 2 else 140

        for i, line in enumerate(lines):
            bbox = draw.textbbox((0, 0), line, font=font)
            text_w = bbox[2] - bbox[0]
            x = (1920 - text_w) // 2 - bbox[0]
            y = y_cursor

            # Soft deep ambient drop shadow behind stroke
            draw.text((x + 6, y + 10), line, font=font, fill=(0, 0, 0, 210), stroke_width=16, stroke_fill=(0, 0, 0, 180))

            # Line 1: Vivid Electric Gold (#FFE600) | Line 2: Pure Crisp White (#FFFFFF)
            color = (255, 230, 0, 255) if i == 0 else (255, 255, 255, 255)
            draw.text((x, y), line, font=font, fill=color, stroke_width=14, stroke_fill=(0, 0, 0, 255))

            y_cursor += line_heights[i] + line_gap

        final_rgb = img.convert("RGB")
        final_rgb.save(out_path, "JPEG", quality=95)
        print(f"[✓] High-CTR Thumbnail generated [{lang.upper()}]: {out_path}")
        return out_path

    def _generate_background(self, prompt: str, target_path: str):
        if not (self.cf_account and self.cf_token):
            self._procedural_background(target_path)
            return

        try:
            clean_p = sanitize_flux_prompt(prompt).replace("abyss", "deep ocean cavern").strip()
            locked_prompt = (
                f"high-budget dramatic science documentary cover art, extreme cosmic scale contrast, "
                f"glowing golden volcanic energy against dark deep cobalt shadow, open dark empty sky at top, "
                f"anamorphic 8k lens flare, ultra detailed, full bleed borderless frame, "
                f"strictly zero logos, zero watermarks, zero typography, no letters, no humans: {clean_p}"
            )
            url = f"https://api.cloudflare.com/client/v4/accounts/{self.cf_account}/ai/run/@cf/black-forest-labs/flux-1-schnell"
            body = json.dumps({"prompt": locked_prompt, "steps": 8}).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={
                "Authorization": f"Bearer {self.cf_token}",
                "Content-Type": "application/json"
            })
            with urllib.request.urlopen(req, timeout=35) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if "result" in data and "image" in data["result"]:
                    img_bytes = base64.b64decode(data["result"]["image"])
                    with open(target_path, "wb") as f:
                        f.write(img_bytes)
                    print("[✓] Flux 8-step 8K Thumbnail background generated cleanly!")
                    return
        except Exception as e:
            print(f"[WARN] Thumbnail Flux background generation failed: {e}")

        self._procedural_background(target_path)

    def _procedural_background(self, target_path: str):
        img = Image.new("RGB", (1920, 1080), (10, 16, 28))
        draw = ImageDraw.Draw(img)
        for r in range(600, 0, -10):
            alpha = int((1.0 - (r / 600.0)) * 75)
            draw.ellipse([960 - r, 580 - r, 960 + r, 580 + r], fill=(15, 50, alpha + 70))
        img.save(target_path)


# Singleton instance
thumbnail_gen = ThumbnailGenerator()
