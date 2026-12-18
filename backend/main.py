"""Squid local API. Run one Uvicorn process per data directory."""
from contextlib import asynccontextmanager
import os
from pathlib import Path
import threading
from typing import Literal, get_args

import cv2
from fastapi import APIRouter, FastAPI, File, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import edits, movie, soundtrack
from .contracts import (
    Analysis, CreateProject, Export, Instruction, Job, Photo, Project, Recipe,
    RecipeChange, Selection, Style, VideoStyle, Health, Grade, InstructionResult,
)
from .database import Store
from .intelligence import claude
from .jobs import Runner
from .processing import media
from .uploads import ingest

ORIGINS = [f"http://{host}:{port}" for host in ("127.0.0.1", "localhost") for port in (5173, 8000)]
DEFAULT_DATA = Path(__file__).resolve().parents[1] / ".afterflash"


class LocalRequests:
    """Bound bodies before multipart parsing and reject foreign browser writes."""
    def __init__(self, app):
        self.app = app
        self.uploads = threading.BoundedSemaphore(2)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("POST", "PATCH", "DELETE", "PUT"):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        origin = headers.get("origin")
        if origin is not None and origin not in ORIGINS:
            return await JSONResponse({"detail": "Untrusted origin"}, 403)(scope, receive, send)
        upload = scope["path"].endswith(("/photos", "/music")) and scope["method"] == "POST"
        remaining = (41 if scope["path"].endswith("/music") else 256) * 1024**2 if upload else 65536
        length = headers.get("content-length", "0")
        if not length.isdecimal() or len(length) > 12 or int(length) > remaining:
            return await JSONResponse({"detail": "Request too large"}, 413)(scope, receive, send)

        async def limited():
            nonlocal remaining
            message = await receive()
            remaining -= len(message.get("body", b""))
            if remaining < 0:
                raise HTTPException(413, "Request too large")
            return message

        if upload and not self.uploads.acquire(blocking=False):
            return await JSONResponse({"detail": "Upload slots busy"}, 503)(scope, receive, send)
        try:
            await self.app(scope, limited, send)
        finally:
            if upload:
                self.uploads.release()


def create_app(root: Path | None = None) -> FastAPI:
    store = Store(root or Path(os.environ.get("SQUID_DATA") or os.environ.get("AFTERFLASH_DATA", DEFAULT_DATA)))
    runner = Runner(store)

    @asynccontextmanager
    async def lifespan(app):
        cv2.setNumThreads(2)
        store.initialize()
        try:
            yield
        finally:
            runner.pool.shutdown(wait=True, cancel_futures=False)

    app = FastAPI(title="Squid", version="1.1", lifespan=lifespan)
    app.add_middleware(LocalRequests)
    app.add_middleware(CORSMiddleware, allow_origins=ORIGINS,
                       allow_methods=["GET", "POST", "PATCH", "DELETE"], allow_headers=["Content-Type"])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
    api = APIRouter(prefix="/api")
    project = "/projects/{pid}"
    photo = project + "/photos/{fid}"

    @api.get("/health")
    def health() -> Health:
        return dict(status="ok", video=movie.available(), ai=claude.available(), provider=claude.provider(),
                    styles=list(get_args(Style)), video_styles=list(get_args(VideoStyle)))

    @api.post("/projects", status_code=201)
    def create(body: CreateProject) -> Project:
        return store.create(body.name)

    @api.get("/projects")
    def projects() -> list[Project]:
        return store.projects()

    @api.get(project)
    def get_project(pid: str) -> Project:
        return store.project(pid)

    @api.delete(project, status_code=204)
    def delete_project(pid: str):
        with runner.mutation(pid):
            store.delete(pid)
        return Response(status_code=204)

    @api.post(project + "/photos", status_code=201, response_model=list[Photo])
    def upload(pid: str, files: list[UploadFile] = File(...)):
        with runner.mutation(pid), runner.decoding():
            return ingest(store, pid, files)

    @api.get(project + "/photos", response_model=list[Photo])
    def photos(pid: str):
        return store.records(pid)

    @api.get(photo + "/thumbnail", response_class=Response,
             responses={200: {"content": {"image/jpeg": {}}}})
    def thumbnail(pid: str, fid: str):
        path = store.frame(store.record(pid, fid)).thumb
        return Response(path.read_bytes(), media_type="image/jpeg")

    @api.get(photo + "/preview", response_class=Response,
             responses={200: {"content": {"image/jpeg": {}}}})
    def preview(pid: str, fid: str, variant: Literal["original", "edited"] = "edited", full: bool = False):
        with runner.decoding():
            record = store.record(pid, fid)
            recipe = record.recipe if variant == "edited" else None
            jpeg = media.render(store.frame(record).original, recipe, None if full else 1600)
            return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @api.post(photo + "/preview", response_class=Response,
              responses={200: {"content": {"image/jpeg": {}}}})
    def preview_draft(pid: str, fid: str, body: Recipe, full: bool = False):
        """Render a draft from this project's immutable original without saving it."""
        with runner.decoding():
            frame = store.frame(store.record(pid, fid))
            jpeg = media.render(frame.original, body, None if full else 1600)
            return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})

    @api.post(project + "/music", status_code=201)
    def upload_music(pid: str, file: UploadFile = File(...)) -> dict[str, str]:
        with runner.mutation(pid), runner.decoding():
            folder = store.root / store.project(pid).id
            return {"music_id": soundtrack.import_track(folder, file)}

    @api.post(project + "/analyze", status_code=202)
    def analyze(pid: str, body: Analysis) -> Job:
        return runner.start(pid, "analysis", body)

    @api.post(project + "/exports", status_code=202)
    def export(pid: str, body: Export) -> Job:
        return runner.start(pid, body.format, export=body)

    @api.get(project + "/jobs")
    def history(pid: str) -> list[Job]:
        return store.jobs(pid)

    @api.get("/jobs/{jid}")
    def job(jid: str) -> Job:
        return store.job(jid)

    @api.post("/jobs/{jid}/cancel")
    def cancel(jid: str) -> Job:
        return runner.cancel(jid)

    @api.get("/jobs/{jid}/download", response_class=FileResponse,
             responses={200: {"content": {"application/zip": {}, "video/mp4": {}}}})
    def download(jid: str):
        item = store.job(jid)
        if not item.download_url or item.status != "succeeded":
            raise HTTPException(409, "No completed export")
        ext, mime = ("mp4", "video/mp4") if item.kind == "video" else ("zip", "application/zip")
        path = store.root / item.project_id / f"{item.id}.{ext}"
        if not path.is_file():
            raise HTTPException(404, "Export missing")
        return FileResponse(path, media_type=mime, filename=f"Squid.{ext}")

    @api.patch(photo + "/selection", response_model=Photo)
    def selection(pid: str, fid: str, body: Selection):
        with runner.mutation(pid):
            record = store.record(pid, fid)
            record.reasons = [r for r in record.reasons if r not in ("Kept manually", "Rejected manually")]
            record.override = body.selected
            record.selected = record.recommended if body.selected is None else body.selected
            with store.connection(True) as db:
                store.save(db, [record])
            return record

    @api.patch(photo + "/recipe", response_model=Photo)
    def recipe(pid: str, fid: str, body: RecipeChange):
        changes = body.model_dump(exclude_unset=True, exclude={"reset", "accept", "expected"})
        if sum((body.reset, body.accept, bool(changes))) != 1:
            raise HTTPException(422, "Send adjustments, accept or reset separately")
        with runner.mutation(pid):
            record = store.record(pid, fid)
            edits.check_version(record, body.expected)
            if body.reset:
                record.recipe = record.automatic
            elif body.accept:
                if not record.suggestion:
                    raise HTTPException(409, "Analyze first")
                record.recipe = record.suggestion
            else:
                record.recipe = Recipe(**(record.recipe.model_dump() | changes))
            record.manual = not body.reset
            with store.connection(True) as db:
                store.save(db, [record])
            return record

    @api.post(photo + "/instruct")
    def instruct(pid: str, fid: str, body: Instruction) -> InstructionResult:
        with runner.mutation(pid), runner.decoding():
            return edits.instruct(store, pid, fid, body)

    @api.patch(project + "/grade", response_model=list[Photo])
    def grade(pid: str, body: Grade):
        with runner.mutation(pid):
            return edits.apply_grade(store, pid, body)

    app.include_router(api)
    return app


app = create_app()
