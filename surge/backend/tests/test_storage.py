from io import BytesIO

from app.models import Event
from app.storage import LocalStorage, R2Storage


class MissingError(Exception):
    response = {"Error": {"Code": "NoSuchKey"}}


class FakeS3:
    """An in-memory stand-in for the boto3 S3 client."""

    def __init__(self):
        self.objects = {}
        self.calls = []

    def put_object(self, *, Bucket, Key, Body, ContentType):
        self.calls.append(("put", Bucket, Key))
        self.objects[Key] = Body

    def get_object(self, *, Bucket, Key):
        self.calls.append(("get", Bucket, Key))
        if Key not in self.objects:
            raise MissingError
        return {"Body": BytesIO(self.objects[Key])}

    def delete_object(self, *, Bucket, Key):
        self.calls.append(("delete", Bucket, Key))
        self.objects.pop(Key, None)


def _hide_event(session, event_id):
    event = session.get(Event, event_id)
    event.visibility = "hidden"
    event.hidden_reason = "spam"
    session.commit()


def test_local_backend_saves_loads_and_deletes(tmp_path):
    store = LocalStorage(tmp_path / "photos")

    store.save("photo.jpg", b"image bytes")
    assert store.load("photo.jpg") == b"image bytes"

    store.delete("photo.jpg")
    assert store.load("photo.jpg") is None


def test_local_backend_missing_file_is_none(tmp_path):
    assert LocalStorage(tmp_path).load("missing.jpg") is None
    LocalStorage(tmp_path).delete("missing.jpg")


def test_r2_backend_uses_the_bucket_and_key():
    fake = FakeS3()
    store = R2Storage("surge-photos", fake)

    store.save("photo.jpg", b"image bytes")
    assert store.load("photo.jpg") == b"image bytes"
    store.delete("photo.jpg")

    assert fake.calls == [
        ("put", "surge-photos", "photo.jpg"),
        ("get", "surge-photos", "photo.jpg"),
        ("delete", "surge-photos", "photo.jpg"),
    ]
    assert store.load("missing.jpg") is None


def test_hidden_photo_is_404_on_the_local_backend(
    auth_client, owner_client, post_incident, session
):
    incident = post_incident(auth_client).json()
    photo_url = incident["photo_url"]
    assert auth_client.get(photo_url).status_code == 200

    _hide_event(session, incident["events"][0]["id"])
    assert auth_client.get(photo_url).status_code == 404
    assert owner_client.get(photo_url).status_code == 200


def test_hidden_photo_is_404_on_the_r2_backend(
    auth_client, owner_client, post_incident, session, monkeypatch
):
    fake = FakeS3()
    monkeypatch.setattr(
        "app.storage._storage", R2Storage("surge-photos", fake)
    )

    incident = post_incident(auth_client).json()
    photo_url = incident["photo_url"]
    assert auth_client.get(photo_url).status_code == 200

    _hide_event(session, incident["events"][0]["id"])
    assert auth_client.get(photo_url).status_code == 404
    assert owner_client.get(photo_url).status_code == 200


def test_failed_post_leaves_no_file_on_the_local_backend(
    auth_client, post_incident, uploads
):
    response = post_incident(auth_client, link_to=[999999])
    assert response.status_code == 422
    assert list(uploads.glob("*")) == []


def test_failed_post_leaves_no_file_on_the_r2_backend(
    auth_client, post_incident, monkeypatch
):
    fake = FakeS3()
    monkeypatch.setattr(
        "app.storage._storage", R2Storage("surge-photos", fake)
    )

    response = post_incident(auth_client, link_to=[999999])
    assert response.status_code == 422
    assert fake.objects == {}
