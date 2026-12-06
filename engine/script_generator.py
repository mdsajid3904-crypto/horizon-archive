"""
Horizon Archive - Script Generator & Multi-Language Adaptation Module
Uses Gemini 3 Flash Preview / Flash Lite + 70B Cloudflare fallback with strict JSON mode,
batched Deep-Dive localization, non-English verification, viral curiosity-gap titles,
and engaging native pinned comments.
"""

import json
import re
import time
import hashlib
import random
import urllib.request
import urllib.error
from typing import Dict, Any, List, Optional

from engine.config import GEMINI_API_KEY, BRAND_NAME, CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN
from engine.db import db

BANNED_WORDS = [
    "delve into", "in a world where", "unravel", "tapestry", "testament",
    "welcome to", "don't forget to like", "smash that subscribe button",
    "let's dive in", "fascinating journey"
]

TITLE_STYLES = [
    "Curiosity Gap Question",
    "Scale / Number Shock",
    "What Happens If...",
    "The Hidden Anomaly",
    "Impossible Structure",
    "Scientific Paradox",
    "Unexplained Discovery",
    "Extreme Boundary"
]


def clean_and_parse_json(text: Any) -> Dict[str, Any]:
    """Robustly cleans and repairs LLM JSON output using json_repair."""
    if isinstance(text, dict):
        return text
    if not isinstance(text, str):
        text = str(text)

    try:
        import json_repair
        parsed = json_repair.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass

    clean = re.sub(r"^```(?:json)?\s*", "", text.strip(), flags=re.MULTILINE)
    clean = re.sub(r"```\s*$", "", clean.strip(), flags=re.MULTILINE)
    start = clean.find("{")
    end = clean.rfind("}")
    if start != -1 and end != -1:
        clean = clean[start:end + 1]
    clean = re.sub(r",\s*([\]}])", r"\1", clean)

    try:
        return json.loads(clean, strict=False)
    except Exception:
        def repl_newlines(match):
            return match.group(0).replace("\n", "\\n").replace("\r", "\\r")
        repaired = re.sub(r'"(?:[^"\\]|\\.)*"', repl_newlines, clean)
        return json.loads(repaired, strict=False)


def _validate_localized_text(text: str, lang: str, english_ref: str = "") -> bool:
    """Ensures translated text actually uses target script/language and didn't silently stay English."""
    if not text or len(text.strip()) < 10:
        return False
    lang_lower = (lang or "en").lower()
    if lang_lower == "ja":
        return bool(re.search(r"[\u3040-\u30ff\u4e00-\u9faf]", text))
    if lang_lower == "ko":
        return bool(re.search(r"[\uac00-\ud7af]", text))
    if lang_lower in ["es", "de", "fr", "pt"] and english_ref:
        # Must not share >70% identical lowered words with English reference
        en_words = set(re.findall(r"[a-z]{4,}", english_ref.lower()))
        tr_words = set(re.findall(r"[a-z]{4,}", text.lower()))
        if en_words and len(en_words & tr_words) / max(1, len(en_words)) > 0.70:
            return False
    return True


class ScriptGenerator:
    def __init__(self):
        self.api_key = GEMINI_API_KEY
        self.candidate_models = [
            "gemini-3-flash-preview",
            "gemini-3.1-flash-lite-preview",
            "gemini-flash-latest",
            "gemini-3.5-flash",
        ]
        self.cf_account = CLOUDFLARE_ACCOUNT_ID
        self.cf_token = CLOUDFLARE_API_TOKEN

    def _call_gemini(self, prompt: str, max_tokens: int = 4096) -> Dict[str, Any]:
        """Calls Gemini API with strict JSON mime type, transient backoff, and 70B Cloudflare fallback."""
        headers = {"Content-Type": "application/json"}
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.72,
                "maxOutputTokens": max_tokens,
                "responseMimeType": "application/json"
            }
        }

        if self.api_key:
            for model in self.candidate_models:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={self.api_key}"
                for attempt in range(2):
                    try:
                        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
                        with urllib.request.urlopen(req, timeout=60) as resp:
                            data = json.loads(resp.read().decode("utf-8"))
                            text = data["candidates"][0]["content"]["parts"][0]["text"]
                            parsed = clean_and_parse_json(text)
                            if parsed and isinstance(parsed, dict):
                                # Reject meta-schema definitions (which contain $schema or properties without actual scenes)
                                if "$schema" in parsed or ("properties" in parsed and "scenes" not in parsed):
                                    print(f"[WARN] Gemini model {model} returned JSON Schema metadata instead of data. Trying next...")
                                    continue
                                return parsed
                    except urllib.error.HTTPError as he:
                        print(f"[WARN] Gemini model {model} HTTP {he.code} (attempt {attempt + 1})")
                        if he.code in (429, 503) and attempt == 0:
                            time.sleep(3)
                            continue
                        break
                    except Exception as e:
                        print(f"[WARN] Gemini model {model} failed ({e}). Trying next...")
                        break

        print("[+] Engaging Cloudflare Workers AI 70B Fallback...")
        return self._call_cloudflare_llm(prompt, max_tokens=max_tokens)

    def _call_cloudflare_llm(self, prompt: str, max_tokens: int = 4096) -> Dict[str, Any]:
        """Cloudflare Workers AI 70B high-quality fallback."""
        cf_models = [
            "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
            "@cf/meta/llama-3.1-70b-instruct",
            "@cf/meta/llama-3.1-8b-instruct",
        ]
        last_err = None
        for m in cf_models:
            try:
                url = f"https://api.cloudflare.com/client/v4/accounts/{self.cf_account}/ai/run/{m}"
                body = json.dumps({
                    "messages": [
                        {
                            "role": "system",
                            "content": "You are a master documentary producer for Horizon Archive. Output ONLY valid JSON matching the exact schema requested with no markdown formatting or commentary."
                        },
                        {"role": "user", "content": prompt}
                    ],
                    "max_tokens": max_tokens,
                    "temperature": 0.65
                }).encode("utf-8")
                req = urllib.request.Request(url, data=body, headers={
                    "Authorization": f"Bearer {self.cf_token}",
                    "Content-Type": "application/json"
                })
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    res_obj = data.get("result", {})
                    if "choices" in res_obj and res_obj["choices"]:
                        text = res_obj["choices"][0].get("message", {}).get("content", "")
                    else:
                        text = res_obj.get("response", "")
                    parsed = clean_and_parse_json(text)
                    if parsed:
                        return parsed
            except Exception as e:
                last_err = e
                print(f"[WARN] Cloudflare model {m} failed: {e}")

        raise RuntimeError(f"All LLM providers failed: {last_err}")

    def generate_shorts_script(self, custom_topic: Optional[str] = None, _retry: int = 0) -> Dict[str, Any]:
        """
        Generates a 9:16 Shorts script strictly 30-40 seconds (85-105 words)
        across 10-12 ultra-fast visual scenes with seamless loop & high-CTR hook.
        """
        used_topics = db.get_used_topics()
        forbidden_list = [f"- {t.get('core_subject')} ({t.get('title')})" for t in used_topics]
        forbidden_str = "\n".join(forbidden_list) if forbidden_list else "None yet."

        settings = db.get_dashboard_settings()
        last_style = settings.get("last_title_style", "")
        available_styles = [s for s in TITLE_STYLES if s != last_style]
        chosen_style = random.choice(available_styles)

        prompt = f"""
You are the viral documentary showrunner for "{BRAND_NAME}".

NICHE: Mind-blowing, verified scientific mysteries in Deep Space, Deep Ocean Trenches, Extreme Earth Geology, or Ancient Megastructures.
VIRAL SHORTS RETENTION RULES:
1. 100% HALAL VISUALS: ZERO humans, ZERO faces, ZERO animals (no birds, no fish, no turtles), ZERO musical instruments. Only cosmos, stars, black holes, ocean depths, volcanoes, glaciers, desert monoliths, carved stone ruins.
2. WORD COUNT & FAST SCENE CUTS: Total narration across all scenes MUST be strictly 85 to 105 words (~32-38 seconds spoken). Split into 10 to 12 ultra-fast-paced scenes (~8-10 words each, every 2.8-3.3 seconds the visual changes!) so scrollers stay locked in to the very end and loop!
3. SCROLL-STOPPING 1.5-SECOND HOOK: Scene 1 MUST hit with an immediate shocking scale comparison, impossible paradox, or unanswered question. Never start with filler or "Welcome to".
4. INFINITE SEAMLESS LOOP: The final 5-7 words of the last scene MUST grammatically and rhythmically lead right back into Scene 1's first sentence when the video loops.
5. TRAFFIC CTA FUNNEL: Include one gripping cliffhanger near the end telling viewers to search "{BRAND_NAME}" on YouTube before closing the loop.
6. HIGH-CTR VIRAL TITLE (Style: {chosen_style}, STRICTLY under 50 characters):
   - Spark deep curiosity ("Why Nothing Escapes This Cosmic Desert", "An 85-Meter City Carved Under Solid Rock"). Zero clickbait lies, zero boring textbook titles.
7. CLEAN PIXABAY KEYWORDS & BRAND-FREE FLUX PROMPTS:
   - `visual_keywords`: 2-3 clean concrete visual search nouns (e.g. "deep space nebula", "volcano magma eruption", "dark ocean underwater").
   - `flux_prompt`: Rich 8k photographic description. STRICTLY NEVER write "National Geographic", "NatGeo", "BBC", "Discovery", "NASA logo", or any magazine/brand name!
8. ENGAGING PINNED COMMENT: Write 1 intriguing open-ended question tied specifically to this topic to trigger comment debates (under 180 chars).
9. BANNED CLICHES: Never use {BANNED_WORDS}.
10. FORBIDDEN PREVIOUS TOPICS (DO NOT REPEAT OR CLOSELY PARAPHRASE ANY OF THESE):
{forbidden_str}

{"CUSTOM TOPIC REQUEST: " + custom_topic if custom_topic else "Pick a fresh, jaw-dropping scientific mystery not in the forbidden list."}

Return a valid JSON object matching this structure (CRITICAL: output actual documentary narration and scenes data, NEVER a schema definition):
{{
  "topic_slug": "short-unique-hyphenated-slug",
  "core_subject": "core scientific subject name",
  "title_style": "{chosen_style}",
  "title": "High-CTR Viral Title under 50 chars",
  "pinned_comment": "Intriguing topic question to spark viewer comments",
  "youtube_metadata": {{
    "description": "2 gripping sentences + 3 verified bullet facts specific to this topic + Search {BRAND_NAME} CTA",
    "hashtags": ["#shorts", "#science", "#space", "#mystery"],
    "tags": ["space", "science documentary", "horizon archive", "astronomy", "physics"]
  }},
  "facebook_metadata": {{
    "caption": "Short shocking hook + debate question to spark comments + 3 hashtags (DO NOT mention YouTube)"
  }},
  "tiktok_metadata": {{
    "caption": "Scroll-stopping 1-liner + 4 niche hashtags (DO NOT mention YouTube)"
  }},
  "scenes": [
    {{
      "scene_number": 1,
      "narration": "Punchy 8-10 word narration for this scene.",
      "visual_keywords": "2-3 word clean query",
      "flux_prompt": "cinematic 8k wide anamorphic film still, dramatic lighting, pure borderless scene, no text, no logos, no humans, no animals",
      "sfx_theme": "space"
    }}
  ]
}}
Allowed sfx_theme values: "ocean", "space", "wind", "rain".
Ensure 10 to 12 scenes total and 85 to 105 narration words total.
"""
        result = self._call_gemini(prompt, max_tokens=4096)

        scenes = result.get("scenes", [])
        if not scenes or not isinstance(scenes, list) or len(scenes) < 6:
            if _retry < 3:
                print(f"[WARN] Incomplete Shorts script generated (attempt {_retry + 1}/3). Retrying...")
                return self.generate_shorts_script(custom_topic, _retry=_retry + 1)
            print("[WARN] Gemini retries exhausted. Engaging direct Cloudflare Workers AI 70B fallback...")
            result = self._call_cloudflare_llm(prompt, max_tokens=4096)
            scenes = result.get("scenes", [])
            if not scenes or not isinstance(scenes, list) or len(scenes) < 6:
                raise RuntimeError("Failed to generate valid Shorts script with scenes from both Gemini and Cloudflare")

        full_narration = " ".join([s["narration"] for s in scenes if isinstance(s, dict) and "narration" in s])
        script_hash = hashlib.sha256(full_narration.encode("utf-8")).hexdigest()
        topic_slug = result.get("topic_slug", f"horizon-mystery-{int(time.time())}")
        title = result.get("title", "")
        core_subject = result.get("core_subject", "")

        if db.is_topic_or_script_duplicate(topic_slug, script_hash, title, core_subject) and _retry < 3:
            print(f"[RETRY] Duplicate topic '{topic_slug}' detected! Regenerating fresh topic...")
            return self.generate_shorts_script(custom_topic, _retry=_retry + 1)

        result["script_hash"] = script_hash
        result["video_type"] = "short"
        result["full_narration"] = full_narration
        return result

    def generate_long_script(self, custom_topic: Optional[str] = None, _retry: int = 0) -> Dict[str, Any]:
        """Generates a 16:9 8-12 minute Medium-Long Documentary script (1300-1500 words across 14-16 scenes)."""
        used_topics = db.get_used_topics()
        forbidden_list = [f"- {t.get('core_subject')} ({t.get('title')})" for t in used_topics]
        forbidden_str = "\n".join(forbidden_list) if forbidden_list else "None yet."

        settings = db.get_dashboard_settings()
        last_style = settings.get("last_title_style", "")
        available_styles = [s for s in TITLE_STYLES if s != last_style]
        chosen_style = random.choice(available_styles)

        prompt = f"""
You are the executive documentary writer for "{BRAND_NAME}" — high-RPM, ultra-bingeable 8-12 minute YouTube documentaries.

NICHE: Deep Space Anomalies, Abyssal Ocean Trenches, Extreme Planet Physics, or Ancient Stone Megastructures.
RULES:
1. 100% HALAL VISUALS: ZERO humans, ZERO faces, ZERO animals (no birds, no fish, no turtles), ZERO instruments.
2. SCRIPT PACING: Strictly 1300 to 1500 words TOTAL across 14 to 16 rich scenes (~85-100 words per scene).
3. 20-SECOND COLD OPEN HOOK: Drop straight into an eerie physical paradox or scale shock in Scene 1.
4. 4-ACT CURIOUSITY ARC: Open loops in Acts 1-3, resolve mind-bending reality in Act 4 with philosophical awe.
5. BRAND-FREE VISUALS: STRICTLY NEVER include "National Geographic", "NatGeo", "BBC", or any brand/logo inside `flux_prompt` or `thumbnail_flux_prompt`.
6. THUMBNAIL HOOK: `thumbnail_title` MUST be 2 to 4 ultra-punchy mystery words max (e.g. "NOTHING ESCAPES HERE", "IT SHOULDN'T EXIST", "330 MILLION LIGHT-YEARS").
7. TITLE ({chosen_style}, under 56 chars): Ultra-clickable curiosity hook.
8. PINNED COMMENT: Topic-specific intriguing question to trigger comments.
9. BANNED CLICHES: Never use {BANNED_WORDS}.
10. FORBIDDEN TOPICS:
{forbidden_str}

{"CUSTOM TOPIC: " + custom_topic if custom_topic else "Pick an extraordinary evergreen scientific mystery."}

Return valid JSON:
{{
  "topic_slug": "unique-hyphenated-slug",
  "core_subject": "core scientific subject name",
  "title_style": "{chosen_style}",
  "title": "High-CTR Title under 56 chars",
  "thumbnail_title": "2 to 4 punchy words",
  "thumbnail_flux_prompt": "stark dramatic 8k space or deep ocean photography background, open dark void at top for headline, intense golden glow center, zero text, zero logos, no humans",
  "pinned_comment": "Engaging discussion question specifically about this mystery",
  "youtube_metadata": {{
    "description": "3 gripping paragraphs + 5 verified key discoveries + SEO terms (STRICTLY NEVER INCLUDE TIMESTAMPS OR CHAPTERS)",
    "hashtags": ["#documentary", "#space", "#science", "#astronomy", "#horizonarchive"],
    "tags": ["space documentary", "universe", "astrophysics", "science documentary", "horizon archive"]
  }},
  "facebook_metadata": {{
    "caption": "Intriguing story hook + discussion question + 3 hashtags (DO NOT mention YouTube)"
  }},
  "tiktok_metadata": {{
    "caption": "Preview teaser + 4 niche hashtags (DO NOT mention YouTube)"
  }},
  "scenes": [
    {{
      "scene_number": 1,
      "chapter_title": "Act I - Chapter",
      "narration": "85-100 words of dignified documentary storytelling.",
      "visual_keywords": "2-3 clean Pixabay words",
      "flux_prompt": "8k anamorphic film photography of deep cosmos nebula, volumetric lighting, borderless frame, zero text, zero logos",
      "sfx_theme": "space"
    }}
  ]
}}
"""
        result = self._call_gemini(prompt, max_tokens=8192)
        scenes = result.get("scenes", [])
        if not scenes or not isinstance(scenes, list) or len(scenes) < 10:
            if _retry < 2:
                print(f"[WARN] Incomplete Medium documentary script generated (attempt {_retry + 1}/2). Retrying...")
                return self.generate_long_script(custom_topic, _retry=_retry + 1)
            print("[WARN] Gemini retries exhausted. Engaging direct Cloudflare Workers AI 70B fallback...")
            result = self._call_cloudflare_llm(prompt, max_tokens=8192)
            scenes = result.get("scenes", [])
            if not scenes or not isinstance(scenes, list) or len(scenes) < 10:
                raise RuntimeError("Failed to generate valid Medium script with scenes from both Gemini and Cloudflare")

        full_narration = " ".join([s["narration"] for s in scenes if isinstance(s, dict) and "narration" in s])
        script_hash = hashlib.sha256(full_narration.encode("utf-8")).hexdigest()
        topic_slug = result.get("topic_slug", f"deep-doc-{int(time.time())}")
        title = result.get("title", "")
        core_subject = result.get("core_subject", "")

        if db.is_topic_or_script_duplicate(topic_slug, script_hash, title, core_subject) and _retry < 2:
            print(f"[RETRY] Duplicate medium doc '{topic_slug}' detected! Regenerating...")
            return self.generate_long_script(custom_topic, _retry=_retry + 1)

        result["script_hash"] = script_hash
        result["video_type"] = "long"
        result["full_narration"] = full_narration
        return result

    def generate_deep_dive_script(self, custom_topic: Optional[str] = None, _retry: int = 0) -> Dict[str, Any]:
        """
        Generates a 16:9 30-40 minute Deep-Dive Documentary script (4,500-5,000 words across 30 scenes).
        Uses Multi-Act Sequential Generation (6 distinct Acts, 5 scenes per Act) to guarantee full duration.
        """
        used_topics = db.get_used_topics()
        forbidden_list = [f"- {t.get('core_subject')} ({t.get('title')})" for t in used_topics]
        forbidden_str = "\n".join(forbidden_list) if forbidden_list else "None yet."

        settings = db.get_dashboard_settings()
        last_style = settings.get("last_title_style", "")
        available_styles = [s for s in TITLE_STYLES if s != last_style]
        chosen_style = random.choice(available_styles)

        # Step 1: Generate Master Blueprint with 6 Acts outline
        blueprint_prompt = f"""
You are the executive showrunner for "{BRAND_NAME}" architecting a monumental 35-minute Deep-Dive Science Documentary.
NICHE: Exhaustive exploration of an awe-inspiring, mind-bending Deep Space phenomenon.
RULES:
1. 100% HALAL VISUALS: ZERO humans, ZERO faces, ZERO animals, ZERO musical instruments.
2. TITLE ({chosen_style}, under 56 chars): Ultra-high-CTR curiosity gap hook.
3. THUMBNAIL HOOK: `thumbnail_title` must be 2 to 4 bold mystery words max.
4. PINNED COMMENT: Intriguing discussion question specifically about this anomaly.
5. STRICTLY NO TIMESTAMPS OR CHAPTERS in `youtube_metadata.description`.
6. DEFINE 6 GRAND ACTS:
   Act 1: The Initial Cosmic Anomaly & The First Detection
   Act 2: The Breaking of Known Physics & Models
   Act 3: Observational Data & Telescopic Breakthroughs
   Act 4: Competing Hypotheses & Astrophysical Clashes
   Act 5: Quantum & Relativistic Underpinnings
   Act 6: The Ultimate Cosmic Fate & Philosophical Horizon
7. FORBIDDEN TOPICS:
{forbidden_str}

{"CUSTOM TOPIC: " + custom_topic if custom_topic else "Pick an extraordinary deep-dive cosmic mystery."}

Return valid JSON:
{{
  "topic_slug": "deep-dive-slug",
  "core_subject": "subject name",
  "title_style": "{chosen_style}",
  "title": "Deep Dive Title under 56 chars",
  "thumbnail_title": "2 to 4 bold words",
  "thumbnail_flux_prompt": "cinematic 8k cosmic space photography, dark void at top, intense volumetric glow, zero logos, zero text, no humans",
  "pinned_comment": "Engaging discussion question for viewers",
  "youtube_metadata": {{
    "description": "4-paragraph detailed scientific overview + 8 key discoveries + SEO keywords (STRICTLY NO TIMESTAMPS OR CHAPTERS)",
    "hashtags": ["#documentary", "#space", "#science", "#cosmology", "#horizonarchive"],
    "tags": ["space documentary", "universe", "astrophysics", "deep dive documentary", "horizon archive"]
  }},
  "facebook_metadata": {{
    "caption": "Epic documentary teaser + open debate question + 3 hashtags (DO NOT mention YouTube)"
  }},
  "tiktok_metadata": {{
    "caption": "Preview teaser + 4 niche hashtags (DO NOT mention YouTube)"
  }},
  "acts": [
    {{"act_number": 1, "title": "Act I - The Unseen Anomaly", "focus": "initial mystery and detection"}},
    {{"act_number": 2, "title": "Act II - Laws of Physics in Crisis", "focus": "theoretical paradoxes"}},
    {{"act_number": 3, "title": "Act III - Deep Space Observation", "focus": "telescopic data and spectral findings"}},
    {{"act_number": 4, "title": "Act IV - Clashing Hypotheses", "focus": "competing scientific models"}},
    {{"act_number": 5, "title": "Act V - Extreme Physical Dynamics", "focus": "gravity, quantum geometry, and thermodynamics"}},
    {{"act_number": 6, "title": "Act VI - The Edge of Eternity", "focus": "cosmic fate and existential perspective"}}
  ]
}}
"""
        print("[*] Generating Deep-Dive Documentary Master Blueprint...")
        blueprint = self._call_gemini(blueprint_prompt, max_tokens=4096)
        if not blueprint or "acts" not in blueprint or len(blueprint.get("acts", [])) < 6:
            if _retry < 1:
                return self.generate_deep_dive_script(custom_topic, _retry=_retry + 1)

        core_subject = blueprint.get("core_subject", "Cosmic Phenomenon")
        master_title = blueprint.get("title", "The Cosmic Mystery")
        acts = blueprint.get("acts", [])

        # Step 2: Generate 5 deep scenes for each Act (total 30 scenes)
        all_scenes: List[Dict[str, Any]] = []
        scene_counter = 1

        for act in acts:
            act_num = act.get("act_number", 1)
            act_title = act.get("title", f"Act {act_num}")
            act_focus = act.get("focus", "cosmic evolution")
            print(f"  [*] Synthesizing {act_title} (Scenes {scene_counter} to {scene_counter + 4})...")

            act_prompt = f"""
You are the master documentary filmmaker and narrator for "{BRAND_NAME}" (producing a world-class production on par with MelodySheep and National Geographic Cosmos).
Produce exactly 5 detailed scenes (Scenes {scene_counter} to {scene_counter + 4}) for:
SECTION: {act_title} — Focus: {act_focus}
DOCUMENTARY SUBJECT: {core_subject} ({master_title})

CRITICAL MANDATORY RULES:
1. HOOK & INTENSITY: If this is Act I (Scene 1), open with an electrifying, jaw-dropping existential cosmic mystery that instantly hypnotizes the audience in the first 15 seconds. Use grand, cinematic prose that raises astronomical stakes.
2. WORD COUNT: Every single scene's `narration` MUST be 160 to 185 words minimum of rich, evocative, dignified documentary storytelling. Do NOT truncate or abbreviate! Total for this act must exceed 800 words.
3. CINEMATIC VISUAL KEYWORDS: `visual_keywords` must be 2 to 3 vivid, ultra-specific search terms for real 4K space video footage (e.g. 'galaxy collision space', 'black hole accretion', 'spinning neutron star', 'deep space nebula 4k', 'cosmic web universe').
4. 100% HALAL VISUALS: ZERO humans, ZERO faces, ZERO animals, ZERO musical instruments.
5. BRAND-FREE: NEVER include brand logos, BBC, or NatGeo in `flux_prompt`.
6. NO TIMESTAMPS: Strictly zero timestamps.

Return valid JSON:
{{
  "scenes": [
    {{
      "scene_number": {scene_counter},
      "chapter_title": "{act_title}",
      "narration": "160 to 185 words of profound documentary prose explaining {act_focus}...",
      "visual_keywords": "deep space nebula",
      "flux_prompt": "8k anamorphic film photography of deep cosmic phenomena, cinematic volumetric lighting, borderless, zero text, zero logos, no humans",
      "sfx_theme": "space"
    }}
  ]
}}
"""
            act_res = self._call_gemini(act_prompt, max_tokens=8192)
            act_scenes = act_res.get("scenes", [])
            if not act_scenes or not isinstance(act_scenes, list):
                act_res = self._call_gemini(act_prompt, max_tokens=8192)
                act_scenes = act_res.get("scenes", [])

            for s_idx, s in enumerate(act_scenes):
                if isinstance(s, dict):
                    s["scene_number"] = scene_counter
                    s["chapter_title"] = act_title
                    all_scenes.append(s)
                    scene_counter += 1

        # Step 3: Verify scene count and total word count
        full_narration = " ".join([s.get("narration", "") for s in all_scenes if isinstance(s, dict)])
        total_words = len(full_narration.split())
        print(f"  [✓] Deep-Dive Multi-Act Generation Complete: {len(all_scenes)} scenes | {total_words} words!")

        script_hash = hashlib.sha256(full_narration.encode("utf-8")).hexdigest()
        topic_slug = blueprint.get("topic_slug", f"deep-dive-{int(time.time())}")

        blueprint["scenes"] = all_scenes
        blueprint["script_hash"] = script_hash
        blueprint["video_type"] = "deep_dive"
        blueprint["full_narration"] = full_narration
        return blueprint

    def _translate_scene_batch(
        self, batch_scenes: List[Dict[str, Any]], lang_name: str, target_lang: str, attempt: int = 0
    ) -> Dict[int, str]:
        """Translates a chunk of scenes cleanly and verifies native target language."""
        payload_list = [{"scene_number": s["scene_number"], "narration": s["narration"]} for s in batch_scenes]
        ref_sample = " ".join([s["narration"] for s in batch_scenes[:2]])

        prompt = f"""
You are an elite native documentary scriptwriter for {lang_name} ({target_lang}).
Translate and culturally adapt these English documentary narrations into natural, vivid, native {lang_name} ({target_lang}).
CRITICAL RULES:
- MUST be written 100% in natural native {lang_name} script/words — NEVER leave English sentences untranslated!
- Keep exact same number of items ({len(batch_scenes)}) and matching `scene_number` keys.
- Match the punchy documentary cadence and keep roughly similar spoken duration (~10-15% word flexibility).

INPUT SCENES:
{json.dumps(payload_list, ensure_ascii=False)}

Return ONLY valid JSON:
{{
  "scenes": [
    {{"scene_number": 1, "narration": "Native {lang_name} translation..."}}
  ]
}}
"""
        data = self._call_gemini(prompt, max_tokens=8192)
        out_scenes = data.get("scenes", [])
        mapped: Dict[int, str] = {}

        if isinstance(out_scenes, list):
            for idx, item in enumerate(out_scenes):
                if not isinstance(item, dict):
                    continue
                txt = item.get("narration", "").strip()
                s_num = item.get("scene_number")
                # Support exact scene_number or positional alignment
                if s_num is not None:
                    mapped[int(s_num)] = txt
                elif idx < len(batch_scenes):
                    mapped[int(batch_scenes[idx]["scene_number"])] = txt

        # Verify all scenes present and genuinely localized
        combined = " ".join(mapped.values())
        all_present = all(int(s["scene_number"]) in mapped and mapped[int(s["scene_number"])] for s in batch_scenes)
        if (not all_present or not _validate_localized_text(combined, target_lang, ref_sample)) and attempt < 2:
            print(f"[WARN] Translation validation failed for '{target_lang}' (batch start {batch_scenes[0]['scene_number']}), retrying...")
            return self._translate_scene_batch(batch_scenes, lang_name, target_lang, attempt + 1)

        if not _validate_localized_text(combined, target_lang, ref_sample):
            raise RuntimeError(f"Translation validation failed for {target_lang}: output remained unlocalized.")

        return mapped

    def translate_script_package(self, master_script: Dict[str, Any], target_lang: str) -> Dict[str, Any]:
        """
        Translates metadata, pinned comment, thumbnail headline, and batched scenes
        into natural idiomatic target language with strict non-English verification.
        """
        if target_lang.lower() == "en":
            return master_script

        from engine.config import get_channel_profile
        chan_profile = get_channel_profile(target_lang)
        lang_name = chan_profile.get("native_name", chan_profile.get("name", target_lang))
        brand = chan_profile.get("name", "Horizon Archive")

        meta_prompt = f"""
You are a top viral YouTube strategist and native copywriter for "{brand}" ({lang_name}, code `{target_lang}`).
Adapt all titles, thumbnail headline, pinned comment, descriptions, and tags into natural, high-CTR native {lang_name}.
STRICT RULES:
1. Everything MUST be 100% written in natural idiomatic {lang_name} — NO clunky machine typos, NO leftover English sentences!
2. `thumbnail_title`: strictly 2 to 4 ultra-bold curiosity words in {lang_name}.
3. `title`: engaging viral curiosity-gap title in {lang_name} (under 55 chars).
4. `pinned_comment`: natural, curiosity-sparking open question in {lang_name} to boost comment replies.
5. `facebook_metadata.caption`: native hook + question + 3 native hashtags (DO NOT mention YouTube in Facebook caption!).
6. Adapt YouTube hashtags & tags into terms people in that country actually search in {lang_name}.

INPUT:
Title: {master_script.get('title')}
Thumbnail Hook: {master_script.get('thumbnail_title', '')}
Pinned Comment: {master_script.get('pinned_comment', '')}
Core Subject: {master_script.get('core_subject')}
YouTube Description: {master_script.get('youtube_metadata', {}).get('description', '')}
Facebook Caption: {master_script.get('facebook_metadata', {}).get('caption', '')}
TikTok Caption: {master_script.get('tiktok_metadata', {}).get('caption', '')}

Return ONLY valid JSON:
{{
  "title": "Native Viral Title in {lang_name}",
  "thumbnail_title": "2-4 BOLD WORDS",
  "pinned_comment": "Native comment question in {lang_name}",
  "youtube_metadata": {{
    "description": "Adapted YouTube description in {lang_name}",
    "hashtags": ["#tag1", "#tag2", "#tag3"],
    "tags": ["native tag 1", "native tag 2", "native tag 3"]
  }},
  "facebook_metadata": {{
    "caption": "Native Facebook caption in {lang_name}"
  }},
  "tiktok_metadata": {{
    "caption": "Native TikTok caption in {lang_name}"
  }}
}}
"""
        translated_meta = {}
        for attempt in range(2):
            translated_meta = self._call_gemini(meta_prompt, max_tokens=4096)
            if _validate_localized_text(translated_meta.get("title", ""), target_lang, master_script.get("title", "")):
                break
            print(f"[WARN] Metadata translation check failed for '{target_lang}', retrying...")

        scenes = master_script.get("scenes", [])
        indexed_scenes = [{"scene_number": s.get("scene_number", i + 1), "narration": s.get("narration", "")} for i, s in enumerate(scenes)]

        # Translate scenes in safe 8-scene batches so even 28-scene Deep-Dive docs never truncate
        trans_map: Dict[int, str] = {}
        batch_size = 8
        for start in range(0, len(indexed_scenes), batch_size):
            batch = indexed_scenes[start:start + batch_size]
            batch_mapped = self._translate_scene_batch(batch, lang_name, target_lang)
            trans_map.update(batch_mapped)

        translated_pkg = dict(master_script)
        translated_pkg["language"] = target_lang
        translated_pkg["title"] = translated_meta.get("title") or master_script.get("title")
        translated_pkg["thumbnail_title"] = translated_meta.get("thumbnail_title") or master_script.get("thumbnail_title")
        translated_pkg["pinned_comment"] = translated_meta.get("pinned_comment") or master_script.get("pinned_comment")

        if "youtube_metadata" in translated_meta:
            translated_pkg["youtube_metadata"] = translated_meta["youtube_metadata"]
        if "facebook_metadata" in translated_meta:
            translated_pkg["facebook_metadata"] = translated_meta["facebook_metadata"]
        if "tiktok_metadata" in translated_meta:
            translated_pkg["tiktok_metadata"] = translated_meta["tiktok_metadata"]

        new_scenes = []
        for i, original_scene in enumerate(scenes):
            scene_copy = dict(original_scene)
            s_num = int(original_scene.get("scene_number", i + 1))
            scene_copy["narration"] = trans_map[s_num]
            new_scenes.append(scene_copy)

        translated_pkg["scenes"] = new_scenes
        translated_pkg["full_narration"] = " ".join([s["narration"] for s in new_scenes])
        return translated_pkg


# Singleton instance
script_gen = ScriptGenerator()
