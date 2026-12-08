import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select

from app import faces
from app.main import app
from app.models import Incident
from app.photos import process_photo


def _gradient(size=(240, 240)):
    width, height = size
    values = np.zeros((height, width, 3), dtype=np.uint8)
    values[:, :, 0] = np.arange(width, dtype=np.uint8)
    values[:, :, 1] = np.arange(height, dtype=np.uint8)[:, None]
    values[:, :, 2] = 128
    return Image.fromarray(values)


def _stub(monkeypatch, boxes):
    monkeypatch.setattr(faces, "detect_faces", lambda image: boxes)


def _open(path):
    return np.array(Image.open(path).convert("RGB"))


def test_pixels_inside_a_face_box_change_and_outside_do_not(monkeypatch):
    image = _gradient()
    _stub(monkeypatch, [(80, 80, 60, 60)])

    blurred = faces.blur_faces(image)
    before = np.array(image)
    after = np.array(blurred)
    left, top, right, bottom = faces._expanded_box((80, 80, 60, 60), 240, 240)

    assert np.any(after[top:bottom, left:right] != before[top:bottom, left:right])

    outside = np.ones(before.shape[:2], dtype=bool)
    outside[top:bottom, left:right] = False
    assert np.array_equal(after[outside], before[outside])


def test_box_is_grown_by_thirty_percent_on_every_side():
    assert faces._expanded_box((100, 100, 100, 100), 1000, 1000) == (
        70,
        70,
        230,
        230,
    )
    assert faces._expanded_box((0, 0, 40, 40), 100, 100) == (0, 0, 52, 52)


def test_no_detections_leaves_the_image_unchanged(monkeypatch):
    image = _gradient()
    _stub(monkeypatch, [])

    assert np.array_equal(np.array(faces.blur_faces(image)), np.array(image))


def test_thumbnail_is_made_from_the_blurred_image(monkeypatch, tmp_path, make_jpeg):
    data = make_jpeg(seed=11, size=(900, 700))
    monkeypatch.setattr(faces, "BLUR_FACES", True)
    _stub(monkeypatch, [(300, 250, 180, 180)])

    blurred = process_photo(data, tmp_path / "blurred")
    _stub(monkeypatch, [])
    plain = process_photo(data, tmp_path / "plain")

    assert not np.array_equal(
        _open(tmp_path / "blurred" / blurred.photo_file),
        _open(tmp_path / "plain" / plain.photo_file),
    )
    assert not np.array_equal(
        _open(tmp_path / "blurred" / blurred.thumb_file),
        _open(tmp_path / "plain" / plain.thumb_file),
    )


def test_duplicate_hash_does_not_depend_on_blurring(monkeypatch, tmp_path, make_jpeg):
    data = make_jpeg(seed=12, size=(900, 700))
    monkeypatch.setattr(faces, "BLUR_FACES", True)
    _stub(monkeypatch, [(300, 250, 180, 180)])
    blurred = process_photo(data, tmp_path / "blurred")

    _stub(monkeypatch, [])
    plain = process_photo(data, tmp_path / "plain")

    assert blurred.phash == plain.phash


def test_blur_faces_off_skips_the_detector(monkeypatch, tmp_path, make_jpeg):
    def fail(image):
        raise AssertionError("the detector must not run")

    monkeypatch.setattr(faces, "BLUR_FACES", False)
    monkeypatch.setattr(faces, "detect_faces", fail)

    result = process_photo(make_jpeg(seed=13), tmp_path)
    assert (tmp_path / result.photo_file).is_file()


def test_detector_error_gives_503_and_saves_nothing(
    auth_client, post_incident, uploads, session, monkeypatch
):
    def fail(image):
        raise RuntimeError("detector crashed")

    monkeypatch.setattr(faces, "detect_faces", fail)

    response = post_incident(auth_client)
    assert response.status_code == 503
    assert list(uploads.glob("*")) == []
    assert session.scalar(select(func.count()).select_from(Incident)) == 0


def test_app_refuses_to_start_when_the_model_is_missing(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(faces, "BLUR_FACES", True)
    monkeypatch.setattr(faces, "FACE_MODEL_PATH", str(tmp_path / "missing.onnx"))
    monkeypatch.setattr(faces, "_detector", None)

    with pytest.raises(RuntimeError):
        with TestClient(app):
            pass
