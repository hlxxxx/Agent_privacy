import asyncio
from dataclasses import dataclass, field
from pathlib import Path
import os
import shutil
import sqlite3
import stat
import time
from filelock import FileLock
from .domain import Intent, uid, digest
from .worker import Worker
from .provider import ModelProvider


def remove_tree(path):
    def unlock(func, name, exc):
        os.chmod(name, stat.S_IWRITE | stat.S_IREAD)
        func(name)

    if path.exists():
        shutil.rmtree(path, onerror=unlock)


@dataclass
class Task:
    root: Path
    id: str = field(default_factory=uid)
    state: str = "UPLOADED"
    created: float = field(default_factory=time.time)
    revision: int = 0
    original_view: bool = False
    text: str = ""
    intent: Intent = field(default_factory=Intent)
    media: list = field(default_factory=list)
    findings: list = field(default_factory=list)
    designs: dict = field(default_factory=dict)
    generating: bool = False
    coverage: list = field(default_factory=list)
    blocks: dict = field(default_factory=dict)
    batch_undo: tuple[list, dict] | None = None
    history: dict = field(default_factory=dict)
    files: list = field(default_factory=list)
    progress: str = ""
    problem: dict | None = None
    token: dict | None = None
    job: asyncio.Task | None = None
    theme: str | None = None
    model_active: bool = False

    @property
    def path(self):
        return self.root / self.id

    @property
    def expires(self):
        return self.created + 3600

    @property
    def input_hash(self):
        return digest(
            [
                self.text,
                self.intent.model_dump(),
                [(m["sha256"], m.get("reference", False)) for m in self.media],
            ]
        )


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = FileLock(self.root / "run.lock")
        self.lock.acquire(timeout=0)
        self.area = self.root / "tasks"
        remove_tree(self.area)
        self.area.mkdir(mode=0o700)
        self.tasks = {}
        self.db = sqlite3.connect(self.root / "audit.sqlite")
        self.db.execute("pragma journal_mode=WAL")
        self.db.execute("pragma secure_delete=ON")
        self.db.execute(
            "create table if not exists audit(ts real,task_id text,event text,status text,duration_ms integer,mode text,external_requests integer)"
        )
        self.rotate()
        self.worker = Worker()
        self.provider = ModelProvider()

    def audit(self, t, event, status, ms=0, external=0):
        self.db.execute(
            "insert into audit values (?,?,?,?,?,?,?)",
            (
                time.time(),
                t.id,
                event,
                status,
                int(ms),
                "local" if (t.model_active or t.theme) else "basic",
                external,
            ),
        )
        self.db.commit()

    def transition(self, t, state):
        t.state = state
        self.audit(t, "task.state", state)

    def rotate(self):
        removed = self.db.execute(
            "delete from audit where ts<?", (time.time() - 7 * 86400,)
        ).rowcount
        self.db.commit()
        if removed:
            self.db.execute("pragma wal_checkpoint(TRUNCATE)")

    async def purge(self, t):
        self.tasks.pop(t.id, None)
        if t.job and not t.job.done():
            t.job.cancel()
            await asyncio.gather(t.job, return_exceptions=True)
        self.transition(t, "PURGED")
        remove_tree(t.path)

    async def janitor(self):
        tick = 0
        while True:
            await asyncio.sleep(0.5)
            for t in list(self.tasks.values()):
                if time.time() >= t.expires:
                    await self.purge(t)
                elif (
                    t.state == "APPROVED"
                    and t.token
                    and time.time() >= t.token["expires"]
                ):
                    t.token = None
                    self.transition(t, "REVIEW_REQUIRED")
            tick += 1
            if tick % 120 == 0:
                self.rotate()

    async def close(self):
        for t in list(self.tasks.values()):
            await self.purge(t)
        self.worker.stop()
        self.db.close()
        self.lock.release()
