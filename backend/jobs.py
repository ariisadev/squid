"""One local worker, bounded backlog and atomic publication of analysis results."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import logging
from pathlib import Path
import threading
from zipfile import ZipFile

from fastapi import HTTPException

from . import movie
from .contracts import Analysis, Export, Job, Recipe, Record
from .database import Store, uid, snapshot
from .intelligence import claude
from .processing import media, vision


class Cancelled(Exception):
    pass


class Runner:
    def __init__(self, store: Store):
        self.store = store
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="squid")
        self.lock = threading.Lock()
        self.busy = set()
        self.pending = {}
        self.queued = {}
        self.decode = threading.BoundedSemaphore(2)

    @contextmanager
    def decoding(self):
        if not self.decode.acquire(timeout=0.8):
            raise HTTPException(503, "Image processors busy. Retry shortly.")
        try:
            yield
        finally:
            self.decode.release()

    def reserve(self, pid):
        with self.lock:
            if pid in self.busy:
                raise HTTPException(409, "Project busy")
            self.busy.add(pid)

    @contextmanager
    def mutation(self, pid):
        self.reserve(pid)
        try:
            yield
        finally:
            with self.lock:
                self.busy.remove(pid)

    def start(self, pid: str, kind: str, options: Analysis | None = None, *, export: Export | None = None) -> Job:
        self.reserve(pid)
        jid = uid()
        try:
            records = self.store.records(pid)
            if not records:
                raise HTTPException(409, "Upload photographs first")
            if kind != "analysis" and not any(r.selected for r in records):
                raise HTTPException(409, "Select photographs first")
            music = None
            if kind == "video":
                if not movie.available():
                    raise HTTPException(503, "Video requires FFmpeg, FFprobe and working MP4 and AAC encoders.")
                if export.music_id:
                    music = self.store.root / pid / ("music-" + export.music_id + ".wav")
                    if not music.is_file() or music.is_symlink():
                        raise HTTPException(404, "Music track not found in this project")
            event = threading.Event()
            with self.lock:
                if len(self.pending) >= 8:
                    raise HTTPException(503, "Job queue full")
                self.pending[jid] = event
            with self.store.connection(True) as db:
                db.execute("""INSERT INTO jobs(id, project_id, kind, status, stage, progress)
                              VALUES(?,?,?,'queued','queued',0)""", (jid, pid, kind))
            job = self.store.job(jid)
            with self.lock:
                self.queued[jid] = (pid, self.pool.submit(self._run, job, records, options, event, export, music))
            return job
        except Exception:
            with self.lock:
                self.pending.pop(jid, None)
                self.busy.remove(pid)
            raise

    def cancel(self, jid):
        with self.store.connection(True) as db:
            changed = db.execute("""UPDATE jobs SET status='cancelling'
                WHERE id=? AND status IN ('queued','running')""", (jid,)).rowcount
            if changed:
                with self.lock:
                    if event := self.pending.get(jid):
                        event.set()
                    queued = self.queued.get(jid)
                    if queued and queued[1].cancel():
                        self.queued.pop(jid)
                        self.busy.remove(queued[0])
                        self.pending.pop(jid)
                        db.execute("UPDATE jobs SET status='cancelled' WHERE id=?", (jid,))
        return self.store.job(jid)

    def _run(self, job, records, options, event, export, music):
        jid, pid = job.id, job.project_id
        with self.lock:
            self.queued.pop(jid, None)
        suffix = ".mp4" if job.kind == "video" else ".zip"
        output = self.store.root / pid / (jid + suffix)
        previous = None

        def update(stage, percent):
            nonlocal previous
            if event.is_set():
                raise Cancelled
            current = (stage, max(0, min(int(percent), 99)))
            if current != previous:
                with self.store.connection(True) as db:
                    if not db.execute("""UPDATE jobs SET stage=?, progress=?, status='running'
                        WHERE id=? AND status IN ('queued','running')""", (*current, jid)).rowcount:
                        raise Cancelled
                previous = current

        try:
            update("inspect", 1)
            # Sort known dates, retaining stable upload order for missing dates and ties.
            records.sort(key=lambda r: (r.captured_at is None, r.captured_at or ""))
            warnings = []
            if options:
                warnings = self._analyze(records, options, update)
            deliver = not options or options.auto_export
            selected = [r for r in records if r.selected]
            if deliver and not selected:
                warnings.append("Nothing selected. No export created.")
                deliver = False
            if deliver:
                base = 80 if options else 2
                def progress(stage, fraction):
                    update(stage, base + (99 - base) * fraction)
                progress("export", 0)
                if job.kind == "video":
                    warnings.extend(movie.render_movie(
                        [(self.store.frame(r), r.recipe) for r in selected],
                        output, progress, export, music))
                else:
                    self._zip(selected, output, progress)

            # Cancellation and result publication compete in a single SQLite transaction.
            with self.store.connection(True) as db:
                if not db.execute("""UPDATE jobs SET status='succeeded', stage='done', progress=100,
                        download_url=?, warnings=?, snapshot=?, options=? WHERE id=? AND status='running'""",
                        (f"/api/jobs/{jid}/download" if deliver else None, json.dumps(warnings),
                         snapshot(records) if deliver else None,
                         export.model_dump_json(exclude_unset=True) if export else None, jid)).rowcount:
                    raise Cancelled
                if options:
                    self.store.save(db, records)
        except Exception as exc:
            cancelled = isinstance(exc, Cancelled) or event.is_set()
            if not cancelled:
                logging.exception("Squid job %s failed", jid)
            failure = ("Video rendering failed. Check your soundtrack, FFmpeg and available disk space."
                       if job.kind == "video" else "Processing failed. Check server logs and retry.")
            with self.store.connection(True) as db:
                db.execute("UPDATE jobs SET status=?, error=? WHERE id=?",
                           ("cancelled" if cancelled else "failed",
                            None if cancelled else failure, jid))
            output.unlink(missing_ok=True)
        finally:
            with self.lock:
                self.pending.pop(jid, None)
                self.busy.remove(pid)

    def _analyze(self, records: list[Record], options: Analysis, update):
        frames = [self.store.frame(r) for r in records]
        insights, warnings = {}, []
        def resolve(sample):
            nonlocal insights, warnings
            update("select", 43)
            insights, warnings = claude.understand(sample, options, frames[0].original.parent / "cache")
            return insights

        phases = {"analyze": (5, 28), "group": (33, 10), "select": (43, 7)}

        def progress(stage, fraction):
            base, span = phases[stage]
            update(stage, base + span * fraction)

        update("analyze", 5)
        decisions = vision.curate(frames, options, resolve, progress)
        end = 80 if options.auto_export else 99
        for i, (record, frame) in enumerate(zip(records, frames)):
            def editing(stage, fraction):
                portion = {"edit": 0, "evaluate": 0.4, "revise": 0.7}[stage]
                update(stage, 50 + (end - 50) * (i + portion + .3 * fraction) / len(records))

            decision = decisions[frame.id]
            record.metrics = decision.metrics
            record.group = decision.group
            record.reasons = decision.reasons
            record.recommended = decision.recommended if decision.unforced is None else decision.unforced
            record.selected = record.override if record.override is not None else record.recommended
            insight = insights.get(frame.id)
            style = options.style
            if insight and insight.style and "style" not in options.model_fields_set:
                style = insight.style
            editing("edit", 0)
            record.suggestion, record.revisions = media.suggest(frame, style, editing)
            record.automatic = record.suggestion if options.mode == "autonomous" else Recipe()
            if not record.manual:
                record.recipe = record.automatic
        return warnings

    def _zip(self, records: list[Record], path: Path, progress):
        with ZipFile(path, "x", allowZip64=True) as archive:
            for index, record in enumerate(records, 1):
                progress("export", (index - 1) / len(records))
                original = self.store.frame(record).original
                archive.writestr(f"Squid-{index:03d}.jpg", media.render(original, record.recipe))
            progress("export", 1)
