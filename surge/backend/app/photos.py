"""Validate, re-encode and fingerprint posted photos."""

import uuid
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from . import faces, storage as storage_module

MAX_UPLOAD_MB = 5
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
MAX_LONG_SIDE = 1600
THUMB_LONG_SIDE = 400
JPEG_QUALITY = 85
DUP_HAMMING_MAX = 5
DUP_WINDOW_DAYS = 30
ALLOWED_FORMATS = ("JPEG", "PNG")


class InvalidPhoto(Exception):
    """The uploaded bytes are not a usable JPEG or PNG."""


class PhotoTooLarge(Exception):
    """The uploaded file is larger than MAX_UPLOAD_MB."""


@dataclass(frozen=True)
class ProcessedPhoto:
    photo_file: str
    thumb_file: str
    phash: str


def _load(data: bytes) -> Image.Image:
    """Open and verify JPEG/PNG bytes, returning a fresh decoded image."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise PhotoTooLarge
    try:
        probe = Image.open(BytesIO(data))
        if probe.format not in ALLOWED_FORMATS:
            raise InvalidPhoto
        probe.verify()
        return Image.open(BytesIO(data))
    except (UnidentifiedImageError, OSError) as exc:
        raise InvalidPhoto from exc


def dhash(image: Image.Image) -> str:
    """Return a 64-bit difference hash as 16 hex characters."""
    gray = image.convert("L").resize((9, 8), Image.LANCZOS)
    pixels = gray.load()
    bits = 0
    for y in range(8):
        for x in range(8):
            bit = 1 if pixels[x, y] > pixels[x + 1, y] else 0
            bits = (bits << 1) | bit
    return f"{bits:016x}"


def hamming_distance(first: str, second: str) -> int:
    """Return how many bits differ between two hex hashes."""
    return (int(first, 16) ^ int(second, 16)).bit_count()


def _store(target):
    """Use the given store, a local folder, or the configured backend."""
    if target is None:
        return storage_module.get_storage()
    if isinstance(target, Path):
        return storage_module.LocalStorage(target)
    return target


def _jpeg_bytes(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, "JPEG", quality=JPEG_QUALITY)
    return buffer.getvalue()


def process_photo(data: bytes, target=None) -> ProcessedPhoto:
    """Re-encode a photo without metadata and save the full and thumb images."""
    image = _load(data)
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((MAX_LONG_SIDE, MAX_LONG_SIDE))
    phash = dhash(image)
    if faces.BLUR_FACES:
        image = faces.blur_faces(image)
    thumb = image.copy()
    thumb.thumbnail((THUMB_LONG_SIDE, THUMB_LONG_SIDE))

    name = uuid.uuid4().hex
    photo_file = f"{name}.jpg"
    thumb_file = f"{name}_t.jpg"
    store = _store(target)
    store.save(photo_file, _jpeg_bytes(image))
    store.save(thumb_file, _jpeg_bytes(thumb))
    return ProcessedPhoto(photo_file=photo_file, thumb_file=thumb_file, phash=phash)


def remove_photos(*names: str, target=None) -> None:
    """Delete stored photos, ignoring names that are already gone."""
    store = _store(target)
    for name in names:
        store.delete(name)
