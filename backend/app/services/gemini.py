import asyncio
import base64
import io
import logging

from PIL import Image

from app.services.images import open_image
from app.services.llm import TokenUsage, ai_client

logger = logging.getLogger(__name__)

BASE_INSTRUCTION = (
    "You are a book illustrator. "
    "Create a single illustration that could appear as a page insert "
    "in a published novel or literary work. "
    "The image should depict the scene described below in a "
    "natural, artistic way — NOT an infographic, diagram, "
    "or explanatory image. "
    "Focus on atmosphere, emotion, and composition like "
    "a real book illustration. "
    "No text, labels, or captions in the image.\n\n"
)

STYLE_PROMPTS = {
    "ink_wash": {
        "label": "Ink Wash",
        "description": "Elegant ink wash, like classic novel illustrations",
        "prompt": (
            BASE_INSTRUCTION
            + "Style: Black-and-white ink wash illustration with delicate line "
            "work and subtle grey tones, reminiscent of classic literary novel "
            "illustrations from the 19th-20th century.\n\n"
            "Scene: {text}"
        ),
    },
    "watercolor": {
        "label": "Watercolor",
        "description": "Soft watercolor with muted tones",
        "prompt": (
            BASE_INSTRUCTION
            + "Style: Soft watercolor painting with muted, natural tones and "
            "gentle washes. The feel of a hand-painted book plate illustration."
            "\n\nScene: {text}"
        ),
    },
    "pencil_sketch": {
        "label": "Pencil Sketch",
        "description": "Detailed pencil drawing, like a chapter heading",
        "prompt": (
            BASE_INSTRUCTION
            + "Style: Detailed pencil or graphite sketch with fine hatching and "
            "shading, like a chapter heading illustration in a hardcover novel."
            "\n\nScene: {text}"
        ),
    },
    "woodcut": {
        "label": "Woodcut",
        "description": "Bold woodcut / linocut print style",
        "prompt": (
            BASE_INSTRUCTION
            + "Style: Bold black-and-white woodcut or linocut print illustration "
            "with strong contrast, like illustrations found in classic fairy tales "
            "and folklore collections.\n\n"
            "Scene: {text}"
        ),
    },
    "anime": {
        "label": "Light Novel",
        "description": "Japanese light novel illustration style",
        "prompt": (
            BASE_INSTRUCTION
            + "Style: Japanese light novel illustration — clean line art with "
            "soft cel-shading, a full-color character scene suitable for a "
            "light novel insert page.\n\n"
            "Scene: {text}"
        ),
    },
    "oil_painting": {
        "label": "Oil Painting",
        "description": "Rich oil painting, like a fantasy novel cover",
        "prompt": (
            BASE_INSTRUCTION
            + "Style: Rich oil painting with deep colors, dramatic lighting, "
            "and textured brushwork, like a fantasy or historical novel "
            "frontispiece illustration.\n\n"
            "Scene: {text}"
        ),
    },
}


def get_style_prompts() -> list[dict]:
    return [
        {"key": k, "label": v["label"], "description": v["description"]}
        for k, v in STYLE_PROMPTS.items()
    ]


async def generate_illustration(
    text: str,
    style_prompt: str | None,
    custom_prompt: str | None,
    reference_images: list[bytes] | None = None,
    *,
    db_settings: dict[str, str] | None = None,
) -> tuple[bytes, TokenUsage]:
    """Call Gemini API to generate an image. Returns (resized PNG bytes, usage)."""
    from app.services.llm import _resolve_credentials

    settings = db_settings or {}
    provider = settings.get("image_provider", "")
    model = settings.get("image_model", "")
    api_key, _ = _resolve_credentials(settings, provider)
    if not api_key or not model:
        raise ValueError("Image AI is not configured. Set it in Admin > Settings.")
    if custom_prompt:
        prompt = f"{BASE_INSTRUCTION}{custom_prompt}\n\nScene: {text}"
    elif style_prompt and style_prompt in STYLE_PROMPTS:
        prompt = STYLE_PROMPTS[style_prompt]["prompt"].format(text=text)
    elif reference_images:
        # Reference images provided without explicit style — let the
        # images themselves define the style.
        prompt = (
            f"{BASE_INSTRUCTION}"
            "Style: Match the art style, color palette, and rendering "
            "technique of the reference images as closely as possible.\n\n"
            f"Scene: {text}"
        )
    else:
        prompt = (
            f"{BASE_INSTRUCTION}"
            "Style: A tasteful ink wash illustration suitable for a literary "
            f"novel.\n\nScene: {text}"
        )

    # Build multimodal parts: reference images (optional) + text prompt
    parts: list[dict] = []
    if reference_images:
        for img_bytes in reference_images:
            resized = await asyncio.to_thread(_resize_for_reference, img_bytes)
            parts.append(
                {
                    "inline_data": {
                        "mime_type": "image/png",
                        "data": base64.b64encode(resized).decode(),
                    }
                }
            )
        parts.append(
            {
                "text": (
                    "The above images are style references. "
                    "You MUST closely match their art style, color palette, "
                    "line work, and rendering technique in the illustration "
                    "you generate.\n\n"
                )
            }
        )
    parts.append({"text": prompt})

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    async with ai_client() as client:
        resp = await client.post(
            url,
            headers={"x-goog-api-key": api_key},
            json={
                "contents": [{"parts": parts}],
                "generationConfig": {
                    "responseModalities": ["TEXT", "IMAGE"],
                    "imageConfig": {
                        "aspectRatio": "1:1",
                        "imageSize": "1K",
                    },
                },
            },
        )
        resp.raise_for_status()
        data = resp.json()

    # Parse usage from response
    meta = data.get("usageMetadata", {})
    usage = TokenUsage(
        input_tokens=meta.get("promptTokenCount", 0),
        output_tokens=meta.get("candidatesTokenCount", 0),
        total_tokens=meta.get("totalTokenCount", 0),
    )

    candidates = data.get("candidates", [])
    if not candidates:
        logger.error(f"Gemini response has no candidates: {data}")
        raise ValueError("No candidates in Gemini response")

    content = candidates[0].get("content", {})
    response_parts = content.get("parts", [])
    if not response_parts:
        # Gemini may return empty parts due to safety filters
        finish_reason = candidates[0].get("finishReason", "unknown")
        logger.error(
            f"Gemini response has no parts (finishReason={finish_reason}): {data}"
        )
        raise ValueError(f"Gemini returned no content (finishReason={finish_reason})")

    for part in response_parts:
        if "inlineData" in part:
            raw_bytes = base64.b64decode(part["inlineData"]["data"])
            return _resize_image(raw_bytes), usage
        if "inline_data" in part:
            raw_bytes = base64.b64decode(part["inline_data"]["data"])
            return _resize_image(raw_bytes), usage

    raise ValueError("No image data in Gemini response")


def _resize_for_reference(raw_bytes: bytes, max_size: int = 512) -> bytes:
    """Resize reference image to 512px max for API input budget."""
    img = open_image(io.BytesIO(raw_bytes))
    img = img.convert("RGB")
    if max(img.size) > max_size:
        img.thumbnail((max_size, max_size), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _resize_image(raw_bytes: bytes, max_size: int = 1024) -> bytes:
    """Resize image to max_size on its longest side, return PNG bytes."""
    img = open_image(io.BytesIO(raw_bytes))
    img = img.convert("RGB")
    if max(img.size) > max_size:
        img.thumbnail((max_size, max_size), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
