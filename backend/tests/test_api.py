"""Local HTTP integration tests for the Afterflash API."""
from io import BytesIO
from threading import Event
from time import monotonic, sleep
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from backend.main import create_app
from backend.aftermovie.renderer import probe_video
from backend.processing import media, vision


def photograph(color="navy", *, oriented=False):
    image = Image.new("RGB", (640, 400), color)
    draw = ImageDraw.Draw(image)
    for x in range(0, 640, 24):
        draw.rectangle((x, 30, x + 10, 350), fill=(x % 256, 170, 90))
    exif = Image.Exif()
    if oriented:
        exif[274] = 6
        exif[306] = "2024:05:06 12:34:56"
    buffer = BytesIO()
    image.save(buffer, "JPEG", exif=exif)
    return buffer.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with TestClient(create_app(tmp_path / "data")) as api:
        yield api


def project(api):
    response = api.post("/api/projects", json={"name": "Opening night"})
    assert response.status_code == 201
    return "/api/projects/" + response.json()["id"]


def upload(api, path, *photos):
    response = api.post(path + "/photos", files=[
        ("files", (name, data, "image/jpeg")) for name, data in photos
    ])
    assert response.status_code == 201, response.text
    return response.json()


def finish(api, response, expected="succeeded", timeout=15):
    assert response.status_code == 202, response.text
    job = response.json()
    deadline = monotonic() + timeout
    while job["status"] not in ("succeeded", "failed", "cancelled"):
        assert monotonic() < deadline, job
        sleep(0.02)
        job = api.get("/api/jobs/" + job["id"]).json()
    assert job["status"] == expected, job
    return job


def test_upload_analyze_export_and_delete(client, tmp_path):
    path = project(client)
    photos = upload(client, path, ("first.jpg", photograph(oriented=True)),
                    ("second.jpg", photograph("green")))
    first = photos[0]
    assert (first["width"], first["height"]) == (400, 640)
    assert first["captured_at"] == "2024-05-06T12:34:56"
    assert first["metrics"] is None
    photo_path = path + "/photos/" + first["id"]
    for endpoint, limit in [("/thumbnail", 512), ("/preview?variant=original", 1600),
                            ("/preview?variant=edited", 1600)]:
        response = client.get(photo_path + endpoint)
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/jpeg"
        with Image.open(BytesIO(response.content)) as image:
            assert max(image.size) <= limit
            assert not image.getexif()
    job = finish(client, client.post(path + "/analyze", json={
        "style": "cinematic", "target_count": 2, "auto_export": True
    }))
    assert job["progress"] == 100
    records = client.get(path + "/photos").json()
    assert all(r["metrics"] and r["suggestion"] and r["reasons"] for r in records)
    assert any(r["selected"] for r in records)
    download = client.get(job["download_url"])
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(download.content)) as archive:
        assert len(archive.namelist()) == sum(r["selected"] for r in records)
        for name in archive.namelist():
            assert name.endswith(".jpg")
            with Image.open(BytesIO(archive.read(name))) as image:
                assert image.format == "JPEG"
                assert not image.getexif()
    second_job = finish(client, client.post(path + "/exports", json={"format": "zip"}))
    assert client.get(second_job["download_url"]).status_code == 200
    assert len(client.get(path + "/jobs").json()) == 2
    assert client.delete(path).status_code == 204
    assert client.get(path).status_code == 404
    assert client.get("/api/jobs/" + job["id"]).status_code == 404
    assert not list((tmp_path / "data").glob(path.split("/")[-1]))


def test_assisted_overrides_and_recipes(client):
    path = project(client)
    photos = upload(client, path, ("one.jpg", photograph()), ("two.jpg", photograph("green")))
    photo_path = path + "/photos/" + photos[0]["id"]
    assert client.patch(photo_path + "/selection", json={"selected": False}).status_code == 200
    finish(client, client.post(path + "/analyze", json={
        "mode": "assisted", "style": "vibrant", "target_count": 1
    }))
    record = client.get(path + "/photos").json()[0]
    assert record["override"] is False and record["selected"] is False
    assert record["suggestion"]["style"] == "vibrant"
    assert record["recipe"]["style"] == "natural" and not record["manual"]
    accepted = client.patch(photo_path + "/recipe", json={"accept": True}).json()
    assert accepted["recipe"] == accepted["suggestion"] and accepted["manual"]
    changed = client.patch(photo_path + "/recipe", json={"warmth": 0.4}).json()
    assert changed["recipe"]["warmth"] == 0.4
    finish(client, client.post(path + "/analyze", json={"mode": "autonomous"}))
    assert client.get(path + "/photos").json()[0]["recipe"]["warmth"] == 0.4
    reset = client.patch(photo_path + "/recipe", json={"reset": True}).json()
    assert not reset["manual"] and reset["recipe"] == reset["suggestion"]
    cleared = client.patch(photo_path + "/selection", json={"selected": None}).json()
    assert cleared["override"] is None and cleared["selected"] == cleared["recommended"]
    assert client.patch(photo_path + "/recipe", json={"exposure": 3}).status_code == 422
    assert client.patch(photo_path + "/recipe", json={"reset": True, "warmth": 0.2}).status_code == 422


def test_invalid_uploads_and_paths_are_safe(client, tmp_path):
    path = project(client)
    response = client.post(path + "/photos", files=[
        ("files", ("ok.jpg", photograph(), "image/jpeg")),
        ("files", ("bad.jpg", b"not an image", "image/jpeg")),
    ])
    assert response.status_code == 400
    assert client.get(path + "/photos").json() == []
    assert not list((tmp_path / "data" / path.split("/")[-1]).iterdir())
    photos = upload(client, path, ("../../escape.jpg", photograph()))
    assert photos[0]["filename"] == "escape.jpg"
    assert not (tmp_path / "escape.jpg").exists()
    assert client.get(path + "/photos/missing/thumbnail").status_code == 404
    assert client.get(path + "/photos/" + photos[0]["id"] + "/preview?variant=other").status_code == 422
    assert client.post(path + "/analyze", json={"target_count": 0}).status_code == 422
    assert client.post(path + "/analyze", json={"unknown": True}).status_code == 422
    assert client.post("/api/projects", json={"name": "x"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/jobs/missing/download").status_code == 404


def test_disabled_ai_and_prerequisites(client):
    assert client.get("/api/health").json()["ai"] is False
    path = project(client)
    assert client.post(path + "/analyze", json={}).status_code == 409
    photo = upload(client, path, ("one.jpg", photograph()))[0]
    photo_path = path + "/photos/" + photo["id"]
    assert client.post(path + "/exports", json={"format": "zip"}).status_code == 409
    assert client.post(photo_path + "/instruct", json={"instruction": "Warm shadows"}).status_code == 403
    assert client.post(photo_path + "/instruct", json={
        "instruction": "Warm shadows", "allow_ai": True
    }).status_code == 503
    job = finish(client, client.post(path + "/analyze", json={"allow_ai": True}))
    assert job["warnings"]


def test_cancel_and_busy_project(client, monkeypatch):
    entered, release = Event(), Event()
    original = vision.curate

    def blocked(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(*args, **kwargs)

    monkeypatch.setattr(vision, "curate", blocked)
    path = project(client)
    photo = upload(client, path, ("one.jpg", photograph()))[0]
    response = client.post(path + "/analyze", json={})
    assert response.status_code == 202
    jid = response.json()["id"]
    try:
        assert entered.wait(5)
        assert client.post(path + "/analyze", json={}).status_code == 409
        assert client.delete(path).status_code == 409
        assert client.patch(path + "/photos/" + photo["id"] + "/selection",
                            json={"selected": True}).status_code == 409
        assert client.get("/api/jobs/" + jid + "/download").status_code == 409
        assert client.post("/api/jobs/" + jid + "/cancel").status_code == 200
    finally:
        release.set()
    finish(client, response, expected="cancelled")
    assert client.get(path + "/photos").json()[0]["metrics"] is None


def test_reanalysis_does_not_turn_rejection_into_recommendation(client):
    path = project(client)
    photo = upload(client, path, ("one.jpg", photograph()))[0]
    endpoint = path + "/photos/" + photo["id"] + "/selection"
    client.patch(endpoint, json={"selected": False})
    job = finish(client, client.post(path + "/analyze", json={"auto_export": True}))
    assert job["warnings"] and not job["download_url"]
    cleared = client.patch(endpoint, json={"selected": None}).json()
    assert cleared["recommended"] and cleared["selected"]
    assert "Rejected manually" not in cleared["reasons"]


def test_queued_cancel_releases_project_immediately(client, monkeypatch):
    entered, release = Event(), Event()
    original = vision.curate

    def blocked(*args):
        entered.set()
        assert release.wait(5)
        return original(*args)

    monkeypatch.setattr(vision, "curate", blocked)
    a, b = project(client), project(client)
    for path in (a, b):
        upload(client, path, ("opening.jpg", photograph()))
    running = client.post(a + "/analyze", json={})
    try:
        assert entered.wait(3)
        queued = client.post(b + "/analyze", json={}).json()
        cancel = client.post("/api/jobs/" + queued["id"] + "/cancel")
        assert cancel.json()["status"] == "cancelled"
        assert client.delete(b).status_code == 204
    finally:
        release.set()
    finish(client, running)


def test_transparent_pixels_are_hidden_and_upload_limits_apply(client):
    path = project(client)
    data = BytesIO()
    Image.new("RGBA", (60, 30), (255, 0, 0, 0)).save(data, "PNG")
    photo = upload(client, path, ("hidden.png", data.getvalue()))[0]
    thumbnail = client.get(path + "/photos/" + photo["id"] + "/thumbnail")
    with Image.open(BytesIO(thumbnail.content)) as image:
        assert image.getpixel((0, 0)) == (255, 255, 255)
    assert client.post(path + "/photos", headers={"Content-Length": str(257 * 1024**2)}).status_code == 413
    oversized = BytesIO()
    Image.new("RGB", (32769, 1)).save(oversized, "PNG")
    assert client.post(path + "/photos", files={"files": ("large.png", oversized.getvalue())}).status_code == 413


def test_recovery_after_interrupted_delete(tmp_path):
    from backend.database import Store
    store = Store(tmp_path)
    store.initialize()
    a, b = store.create("A"), store.create("B")
    for item in (a, b):
        (tmp_path / item.id).rename(tmp_path / (".deleting-" + item.id))
    with store.connection(True) as db:
        db.execute("DELETE FROM projects WHERE id=?", (b.id,))
        db.execute("INSERT INTO jobs(id, project_id, kind, status, stage, progress) VALUES(?,?,'zip','running','export',20)",
                   ("interrupted", a.id))
    store.initialize()
    assert (tmp_path / a.id).is_dir()
    assert not list(tmp_path.glob(".deleting-*"))
    assert store.job("interrupted").status == "failed"


needs_video = pytest.mark.skipif(not media.video_available(), reason="FFmpeg with libx264 and FFprobe required")


def selected_project(api):
    path = project(api)
    for photo in upload(api, path, ("one.jpg", photograph()), ("two.jpg", photograph("green"))):
        api.patch(path + "/photos/" + photo["id"] + "/selection", json={"selected": True})
    return path


@needs_video
def test_video_export_with_options(client, tmp_path):
    path = selected_project(client)
    job = finish(client, client.post(path + "/exports", json={
        "format": "video", "video_style": "energetic", "duration": 15,
        "resolution": "1080x1080", "title": "Linz", "closing": "Danke",
    }), timeout=120)
    assert job["kind"] == "video" and job["progress"] == 100
    download = client.get(job["download_url"])
    assert download.headers["content-type"] == "video/mp4"
    saved = tmp_path / "download.mp4"
    saved.write_bytes(download.content)
    facts = probe_video(str(saved))
    assert (facts["width"], facts["height"], facts["frame_count"]) == (1080, 1080, 450)


@needs_video
def test_video_export_can_be_cancelled_while_rendering(client, tmp_path):
    path = selected_project(client)
    # The exact request the existing frontend sends.
    response = client.post(path + "/exports", json={"format": "video"})
    jid = response.json()["id"]
    deadline = monotonic() + 60
    while client.get("/api/jobs/" + jid).json()["progress"] < 30:
        assert monotonic() < deadline
        sleep(0.02)
    assert client.post("/api/jobs/" + jid + "/cancel").json()["status"] == "cancelling"
    finish(client, response, expected="cancelled", timeout=10)
    folder = tmp_path / "data" / path.split("/")[-1]
    assert not [f for f in folder.iterdir() if f.suffix == ".mp4" or f.name.startswith(".")]
    assert client.delete(path).status_code == 204


def test_invalid_film_options_are_rejected(client):
    path = selected_project(client)
    for body in ({"format": "video", "duration": 20}, {"format": "video", "video_style": "vibrant"},
                 {"format": "video", "resolution": "1x1"}, {"format": "video", "title": "  "},
                 {"format": "video", "title": "x" * 101}, {"format": "video", "subtitle": "only"},
                 {"format": "zip", "duration": 15}):
        assert client.post(path + "/exports", json=body).status_code == 422, body
    assert client.get("/api/health").json()["video_styles"] == [
        "cinematic", "energetic", "minimal", "documentary"]
