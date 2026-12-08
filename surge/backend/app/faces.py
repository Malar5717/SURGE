"""Detect faces with OpenCV's YuNet and blur them before a photo is stored."""

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageFilter

from .db import BLUR_FACES, FACE_MODEL_PATH, FACE_SCORE_MIN

BOX_MARGIN = 0.3

class FaceDetectionError(Exception):
    """The face detector could not run for this photo."""


_detector = None
_detector_key = None


def load_detector():
    """Load the YuNet model once and refuse to continue if it is missing."""
    global _detector, _detector_key
    path = Path(FACE_MODEL_PATH)
    key = (str(path.resolve()), FACE_SCORE_MIN)
    if _detector is not None and _detector_key == key:
        return _detector
    if not path.is_file():
        raise RuntimeError(f"face model not found at {path}")
    try:
        _detector = cv2.FaceDetectorYN.create(
            str(path), "", (320, 320), FACE_SCORE_MIN, 0.3, 5000
        )
    except Exception as exc:
        raise RuntimeError(f"face model could not be loaded from {path}") from exc
    _detector_key = key
    return _detector


def detect_faces(image: Image.Image) -> list[tuple[float, float, float, float]]:
    """Return the boxes of faces at or above the score cut-off."""
    detector = load_detector()
    rgb = np.array(image.convert("RGB"))
    height, width = rgb.shape[:2]
    try:
        detector.setInputSize((width, height))
        _, faces = detector.detect(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    except Exception as exc:
        raise FaceDetectionError from exc
    if faces is None:
        return []
    return [
        (float(face[0]), float(face[1]), float(face[2]), float(face[3]))
        for face in faces
        if float(face[-1]) >= FACE_SCORE_MIN
    ]


def _expanded_box(box, width: int, height: int):
    """Grow a detection box by 30% on every side, keeping it inside the image."""
    x, y, w, h = box
    left = max(0, int(round(x - w * BOX_MARGIN)))
    top = max(0, int(round(y - h * BOX_MARGIN)))
    right = min(width, int(round(x + w + w * BOX_MARGIN)))
    bottom = min(height, int(round(y + h + h * BOX_MARGIN)))
    return left, top, right, bottom


def blur_faces(image: Image.Image) -> Image.Image:
    """Blur every detected face and return the changed image."""
    try:
        boxes = detect_faces(image)
    except FaceDetectionError:
        raise
    except Exception as exc:
        raise FaceDetectionError from exc
    if not boxes:
        return image

    result = image.copy()
    width, height = result.size
    for box in boxes:
        left, top, right, bottom = _expanded_box(box, width, height)
        if right - left < 2 or bottom - top < 2:
            continue
        region = result.crop((left, top, right, bottom))
        radius = max(12, min(region.size) // 3)
        result.paste(region.filter(ImageFilter.GaussianBlur(radius)), (left, top))
    return result
