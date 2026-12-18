"""Small SQLite store. Each operation uses its own short-lived connection."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3
import shutil
import re
from uuid import uuid4

from fastapi import HTTPException

from .contracts import Frame, Job, Project, Record


def uid() -> str:
    return uuid4().hex


class Store:
    def __init__(self, root: Path):
        self.root = root

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.root / "afterflash.sqlite", timeout=10)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            with db:
                yield db
        finally:
            db.close()

    def initialize(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                PRAGMA journal_mode = WAL;
                CREATE TABLE IF NOT EXISTS projects(
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS photos(
                    id TEXT PRIMARY KEY, project_id TEXT REFERENCES projects ON DELETE CASCADE,
                    record TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS album ON photos(project_id);
                CREATE TABLE IF NOT EXISTS jobs(
                    id TEXT PRIMARY KEY, project_id TEXT REFERENCES projects ON DELETE CASCADE,
                    kind TEXT, status TEXT, stage TEXT, progress INTEGER, error TEXT,
                    download_url TEXT, warnings TEXT DEFAULT '[]');
                CREATE INDEX IF NOT EXISTS history ON jobs(project_id);
                UPDATE jobs SET status='failed', error='Worker interrupted. Retry the job.'
                    WHERE status IN ('queued','running','cancelling');
            """)

        # A crash can occur either side of the SQLite commit. Keep a project
        # only if its database row survived. Never sweep arbitrary directories.
        for folder in self.root.glob(".deleting-*"):
            pid = folder.name.removeprefix(".deleting-")
            if re.fullmatch("[0-9a-f]{32}", pid) and folder.is_dir() and not folder.is_symlink():
                if self.projects(pid):
                    folder.rename(self.root / pid)
                else:
                    shutil.rmtree(folder)

    def delete(self, pid: str):
        folder = self.root / self.project(pid).id
        staged = self.root / (".deleting-" + pid)
        folder.rename(staged)
        try:
            with self.connection(True) as db:
                db.execute("DELETE FROM projects WHERE id=?", (pid,))
        except Exception:
            staged.rename(folder)
            raise
        shutil.rmtree(staged)

    def projects(self, pid=None) -> list[Project]:
        query = """SELECT *, (SELECT count(*) FROM photos WHERE project_id=projects.id)
                   AS photo_count FROM projects"""
        with self.connection() as db:
            rows = db.execute(query + (" WHERE id=?" if pid is not None else " ORDER BY rowid DESC"),
                              (pid,) if pid is not None else ())
            return [Project(**row) for row in rows]

    def project(self, pid: str) -> Project:
        rows = self.projects(pid)
        if not rows:
            raise HTTPException(404, "Project not found")
        return rows[0]

    def create(self, name: str) -> Project:
        project = Project(id=uid(), name=name.strip(), created_at=datetime.now(timezone.utc).isoformat(),
                          photo_count=0)
        folder = self.root / project.id
        folder.mkdir(mode=0o700)
        try:
            with self.connection(True) as db:
                db.execute("INSERT INTO projects VALUES(?,?,?)",
                           (project.id, project.name, project.created_at))
        except Exception:
            folder.rmdir()
            raise
        return project

    def records(self, pid: str) -> list[Record]:
        self.project(pid)
        with self.connection() as db:
            rows = db.execute("SELECT record FROM photos WHERE project_id=? ORDER BY rowid", (pid,))
            return [Record.model_validate_json(row[0]) for row in rows]

    def record(self, pid: str, fid: str) -> Record:
        with self.connection() as db:
            row = db.execute("SELECT record FROM photos WHERE project_id=? AND id=?", (pid, fid)).fetchone()
        if not row:
            raise HTTPException(404, "Photo not found")
        return Record.model_validate_json(row[0])

    def frame(self, photo: Record) -> Frame:
        folder = self.root / photo.project_id
        return Frame(photo.id, folder / photo.id, folder / (photo.id + ".jpg"),
                     photo.captured_at, photo.digest, photo.override)

    @staticmethod
    def save(db, records: list[Record]):
        db.executemany("""INSERT INTO photos VALUES(?,?,?)
            ON CONFLICT(id) DO UPDATE SET record=excluded.record""",
                       [(r.id, r.project_id, r.model_dump_json()) for r in records])

    @staticmethod
    def parse_job(row) -> Job:
        if not row:
            raise HTTPException(404, "Job not found")
        data = dict(row)
        data["warnings"] = json.loads(data["warnings"])
        return Job(**data)

    def job(self, jid: str) -> Job:
        with self.connection() as db:
            return self.parse_job(db.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone())

    def jobs(self, pid: str) -> list[Job]:
        self.project(pid)
        with self.connection() as db:
            return [self.parse_job(row) for row in db.execute(
                "SELECT * FROM jobs WHERE project_id=? ORDER BY rowid DESC", (pid,))]
