"""Regression coverage for SQUID editor and export state."""
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.intelligence import claude
from backend.main import create_app
from test_api import finish, photograph, project, upload


@pytest.fixture
def studio(tmp_path):
    with TestClient(create_app(tmp_path)) as api:
        pid = project(api)
        items = upload(api, pid, ("a.jpg", photograph()), ("b.jpg", photograph("green")))
        paths = [pid + "/photos/" + r["id"] for r in items]
        for path in paths:
            api.patch(path + "/selection", json={"selected": True}).raise_for_status()
        yield api, pid, *paths


def test_preview_is_read_only_scoped_and_equal_to_zip(studio, tmp_path):
    api, pid, first, second = studio
    photos = pid + "/photos"
    base = api.get(photos).json()[0]["recipe"]
    recipe = {"rotation": 90, "highlights": -.6, "exposure": .4, "sharpness": .2}
    assert api.post(first + "/preview", json={"crop": {"left": 2}}).status_code == 422
    assert api.post(first.replace(pid, project(api)) + "/preview", json=recipe).status_code == 404
    url = first + "/preview?full=true"
    draft = api.post(url, json=recipe).raise_for_status().content
    assert Image.open(BytesIO(draft)).size == (400, 640)
    assert api.get(photos).json()[0]["recipe"] == base
    assert api.get(url).content != draft
    api.patch(first + "/recipe", json=dict(recipe, expected=base)).raise_for_status()
    assert api.patch(first + "/recipe", json={"expected": base, "reset": True}).status_code == 409
    assert api.get(url).content == draft
    job = finish(api, api.post(pid + "/exports", json={"format": "zip"}))
    assert job["is_current"]
    download = api.get(job["download_url"]).content
    with ZipFile(BytesIO(download)) as z:
        assert z.read(z.namelist()[0]) == draft
    api.patch(second + "/selection", json={"selected": False}).raise_for_status()
    assert not api.get(pid + "/jobs").json()[0]["is_current"]
    api.patch(second + "/selection", json={"selected": True}).raise_for_status()
    assert api.get(pid + "/jobs").json()[0]["is_current"]
    api.patch(first + "/recipe", json={"tint": .3}).raise_for_status()
    assert not api.get(pid + "/jobs").json()[0]["is_current"]
    assert api.get(job["download_url"]).content == download
    assert (tmp_path / pid.split("/")[-1] / first.split("/")[-1]).read_bytes() == photograph()


def test_instruction_modes_and_stale_group(studio, monkeypatch):
    api, pid, first, second = studio
    body = {"instruction": "warmer", "mode": "assisted"}
    url = first + "/instruct"
    assert api.post(url, json=body).status_code == 403
    body["allow_ai"] = True
    assert api.post(url, json=body).status_code == 503
    def propose(frame, recipe, *args):
        return recipe.model_copy(update={"warmth": .5}), "Increased warmth."
    monkeypatch.setattr(claude, "propose", propose)
    proposal = api.post(url, json=body).raise_for_status().json()
    assert proposal["proposed_recipe"]["warmth"] == .5 and not proposal["applied"]
    assert api.get(pid + "/photos").json()[0]["recipe"]["warmth"] == 0
    body["batch"] = True
    grade = api.post(url, json=body).json()["grade"]
    assert api.patch(pid + "/grade", json=dict(grade, adjustments={"rotation": 90})).status_code == 422
    api.patch(second + "/recipe", json={"rotation": 90}).raise_for_status()
    assert api.patch(pid + "/grade", json=grade).status_code == 409
    grade = api.post(url, json=body).json()["grade"]
    result = api.patch(pid + "/grade", json=grade).raise_for_status().json()
    assert [r["recipe"]["warmth"] for r in result] == [.5, .5]
    assert result[1]["recipe"]["rotation"] == 90
    api.patch(first + "/recipe", json={"reset": True}).raise_for_status()
    assert api.post(url, json=dict(body, batch=False, mode="autonomous")).json()["applied"]
    assert api.get(pid + "/photos").json()[0]["recipe"]["warmth"] == .5


def test_music_is_project_scoped(studio, monkeypatch):
    api, pid, *_ = studio
    monkeypatch.setattr("backend.movie.available", lambda: True)
    for value, code in [("../secret", 422), ("0" * 32, 404)]:
        response = api.post(pid + "/exports", json={"format": "video", "music_id": value})
        assert response.status_code == code
    assert api.post(pid + "/music", files={"file": ("playlist.m3u", b"no")}).status_code == 400
    assert api.post(pid + "/exports", json={"format": "video", "duration": 12}).status_code == 422
