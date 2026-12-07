"""Call the hosted moderation endpoint for text and one photo."""

import base64
from pathlib import Path

import httpx

from .db import MODERATION_API_KEY
from .moderation import MODERATION_TIMEOUT_S

API_URL = "https://api.openai.com/v1/moderations"
MODEL = "omni-moderation-latest"

PLAIN_WORDS = {
    "harassment": "abusive or threatening language",
    "hate": "hateful content",
    "sexual": "sexual content",
    "violence": "graphic violence",
    "self-harm": "content about self-harm",
    "illicit": "content about illegal activity",
}
OTHER_WORD = "content that may break the rules"


class ModerationError(Exception):
    """The moderation service could not be reached or gave a bad reply."""


def plain_words(categories: list[str]) -> list[str]:
    """Turn API category names into short plain-language reasons."""
    words = []
    for key in categories:
        word = PLAIN_WORDS.get(key.split("/")[0], OTHER_WORD)
        if word not in words:
            words.append(word)
    return words


def check_content(
    texts: list[str | None],
    image_path: Path | None,
    category: str,
) -> list[str]:
    """Return the flagged category names, or an empty list when clean."""
    text = "\n".join(value.strip() for value in texts if value and value.strip())
    inputs = []
    text_index = None
    image_index = None
    if text:
        text_index = len(inputs)
        inputs.append({"type": "text", "text": text})
    if image_path is not None and image_path.is_file():
        image_index = len(inputs)
        encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
        inputs.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
            }
        )
    if not inputs:
        return []

    try:
        response = httpx.post(
            API_URL,
            headers={"Authorization": f"Bearer {MODERATION_API_KEY}"},
            json={"model": MODEL, "input": inputs},
            timeout=MODERATION_TIMEOUT_S,
        )
        response.raise_for_status()
        results = response.json().get("results") or []
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise ModerationError from exc

    flagged = set()
    for index, result in enumerate(results):
        if not result.get("flagged"):
            continue
        is_photo = index == image_index
        for key, value in (result.get("categories") or {}).items():
            if not value:
                continue
            if is_photo and category == "dead_animal" and key.startswith("violence"):
                continue
            flagged.add(key)
    return sorted(flagged)


def enabled() -> bool:
    """Return whether a moderation key is configured."""
    return bool(MODERATION_API_KEY)
