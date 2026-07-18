"""
AI Documentary Studio - House Style Definition

This is the permanent, immutable visual identity of the studio.
It is prepended to EVERY image generation prompt, regardless of topic,
so that all assets across all projects share the same visual DNA.

Rules:
  - Never change this without updating ALL existing character library assets.
  - The style must work equally well for any historical or educational topic.
  - Prioritise clarity over realism — this is YouTube educational content.
"""

# ──────────────────────────────────────────────────────────────────────────────
# HOUSE STYLE PROMPT
# This string is prepended to every single illustration prompt.
# Keep it under 120 words to leave room for the actual subject matter.
# ──────────────────────────────────────────────────────────────────────────────

HOUSE_STYLE_PROMPT = (
    "2D vector illustration, educational documentary style. "
    "Semi-flat art with subtle cel-shading and soft ambient occlusion. "
    "Clean bold outlines (2-3px), strong colour saturation, "
    "harmonious colour palettes of 4-6 colours per scene. "
    "Cinematic widescreen composition (16:9). "
    "Inspired by high-quality motion graphic documentaries (Kurzgesagt aesthetic). "
    "Characters: stylised proportions, expressive faces, culturally authentic costumes. "
    "Backgrounds: rich environmental storytelling, depth layers (foreground/mid/far), "
    "dramatic lighting with warm key light and cool fill. "
    "No photorealism. No 3D rendering. No watermarks. No text overlays."
)

# ──────────────────────────────────────────────────────────────────────────────
# Per-type prompt suffixes
# Added AFTER the subject description, before the house style prefix.
# ──────────────────────────────────────────────────────────────────────────────

CHARACTER_SUFFIX = (
    "Full body, centred figure. "
    "Isolated on flat solid #00CC44 green background for chroma-key removal. "
    "No background details. Strong clear silhouette. "
    "Highly detailed costume and face. Clean edges."
)

PROP_SUFFIX = (
    "Single isolated object. "
    "Centred on flat solid #00CC44 green background. "
    "No background details. Clean edges. "
    "Show rich material texture and surface detail."
)

BACKGROUND_SUFFIX = (
    "Wide establishing shot, no human figures, no text. "
    "Rich environmental detail: foreground elements, mid-ground focal point, atmospheric far background. "
    "Cinematic composition with dramatic lighting. "
    "Aspect ratio 16:9 landscape orientation."
)

# ──────────────────────────────────────────────────────────────────────────────
# Negative prompt (for models that support it, like Pollinations/SD)
# ──────────────────────────────────────────────────────────────────────────────

NEGATIVE_PROMPT = (
    "photorealistic, 3D render, CGI, photograph, blurry, low quality, "
    "watermark, signature, text, words, letters, ugly, deformed, "
    "extra limbs, bad anatomy, cropped, worst quality, jpeg artifacts"
)
