"""固定 runtime 下的单域 SQLite 事件库；无自动迁移/清理或原文日志。"""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from ..deployment import resolve_within
from ..errors import KCEError
from .events import FIELDS, utc_timestamp, validate_event, _validate_event
from ..validation import event_schema_batch
from .._compat import is_junction
from .._compat import resource_path

APP_ID = 0x4B43454F
MIGRATION = resource_path("migrations/001_observatory.sql")


def checked_path(root: Path, relative: str) -> Path:
    path = resolve_within(root, relative)
    lexical = root / relative
    for component in (lexical, *lexical.parents):
        if component.is_symlink() or is_junction(component):
            raise KCEError("FORBIDDEN", "事件路径不允许链接")
        if component == root:
            break
    return path


class EventStore:
    def __init__(self, runtime_root: Path, domain_id: str, *, create=False, retain_days=30,
                 clock=None, timeout=0.1):
        self.root = Path(runtime_root).absolute()
        if not isinstance(domain_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", domain_id):
            raise KCEError("INVALID_ARGUMENT", "事件域标识无效")
        if type(retain_days) is not int or not 1 <= retain_days <= 3650:
            raise KCEError("INVALID_ARGUMENT", "事件保留期无效")
        self.domain_id, self.retain_days, self.timeout = domain_id, retain_days, timeout
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        if not self.root.is_dir():
            raise KCEError("UNAVAILABLE", "事件 runtime 尚未准备")
        self.path = checked_path(self.root, "observatory.sqlite3")
        if not self.path.exists():
            if not create:
                raise KCEError("UNAVAILABLE", "事件库尚未初始化")
            self._initialize()
        with self._connect(readonly=True):
            pass

    def _paths(self):
        for suffix in ("", "-wal", "-shm", "-journal"):
            checked_path(self.root, "observatory.sqlite3" + suffix)

    def _initialize(self):
        self._paths()
        try:
            # 不接管已存在的 DB；同身份并发初始化仍需部署层串行控制。
            descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(descriptor)
            connection = sqlite3.connect(self.path, timeout=self.timeout)
            try:
                if connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                    raise KCEError("UNAVAILABLE", "SQLite WAL 不可用")
                connection.execute("BEGIN IMMEDIATE")
                for statement in MIGRATION.read_text(encoding="utf-8").split(";"):
                    if statement.strip():
                        connection.execute(statement)
                connection.execute("INSERT INTO deployment VALUES (1, ?)", (self.domain_id,))
                connection.execute(f"PRAGMA application_id={APP_ID}")
                connection.execute("PRAGMA user_version=1")
                connection.commit()
            finally:
                connection.close()
        except (OSError, sqlite3.Error):
            raise KCEError("UNAVAILABLE", "事件库初始化失败；保留文件供核查") from None

    @contextmanager
    def _connect(self, *, readonly=False):
        self._paths()
        connection = None
        try:
            connection = sqlite3.connect(self.path.as_uri() + ("?mode=ro" if readonly else "?mode=rw"),
                                         uri=True, timeout=self.timeout)
            if connection.execute("PRAGMA application_id").fetchone()[0] != APP_ID:
                raise KCEError("UNSUPPORTED", "事件库不属于已识别的 KCE 格式")
            if connection.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                raise KCEError("UNSUPPORTED", "事件库未使用已验证的 WAL 模式")
            if connection.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise KCEError("UNSUPPORTED", "事件库版本未验证，禁止自动迁移")
            if connection.execute("SELECT version FROM schema_version").fetchall() != [(1,)]:
                raise KCEError("UNSUPPORTED", "事件库版本记录不一致")
            if connection.execute("SELECT domain_id FROM deployment WHERE singleton=1").fetchone() != (self.domain_id,):
                raise KCEError("FORBIDDEN", "事件库不属于当前域")
            yield connection
        except sqlite3.Error:
            raise KCEError("UNAVAILABLE", "事件库暂不可用") from None
        finally:
            if connection is not None:
                connection.close()

    def _now(self):
        now = self.clock()
        if not isinstance(now, datetime) or now.tzinfo is None:
            raise KCEError("INVALID_ARGUMENT", "受信时钟必须包含时区")
        return now.astimezone(timezone.utc)

    def append(self, event) -> str:
        canonical = validate_event(event, self.domain_id)
        occurred = datetime.fromisoformat(canonical["occurred_at"].replace("Z", "+00:00"))
        now = self._now()
        if not now - timedelta(days=self.retain_days) <= occurred <= now + timedelta(minutes=5):
            raise KCEError("INVALID_ARGUMENT", "事件超出准入时间窗口")
        values = tuple(canonical[field] for field in FIELDS)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute("SELECT " + ",".join(FIELDS) + " FROM event_log WHERE event_id=?", (canonical["event_id"],)).fetchone()
            if existing is not None:
                if existing != values:
                    raise KCEError("CONFLICT", "event_id 已用于不同事件")
                return "duplicate"
            connection.execute("INSERT INTO event_log(" + ",".join(FIELDS) + ") VALUES (" + ",".join("?" for _ in FIELDS) + ")", values)
            connection.commit()
        return "recorded"

    def read_events(self, start: str, end: str) -> list[dict]:
        start, end = utc_timestamp(start), utc_timestamp(end)
        if start >= end:
            raise KCEError("INVALID_ARGUMENT", "报告时间窗口无效")
        with self._connect(readonly=True) as connection:
            rows = connection.execute("SELECT " + ",".join(FIELDS) + " FROM event_log WHERE occurred_at>=? AND occurred_at<? ORDER BY occurred_at,event_id", (start, end)).fetchall()
        try:
            with event_schema_batch() as check:
                frozen = check.check_rows([dict(zip(FIELDS, row)) for row in rows])
                # 结构证明只绑定这些冻结行；领域/计量/标识/关联/时间仍逐行复核。
                return [_validate_event(row, self.domain_id, lambda value: None) for row in frozen]
        except KCEError:
            raise KCEError("UNAVAILABLE", "持久事件不符合受控格式；禁止输出") from None

    def prune(self) -> int:
        cutoff = utc_timestamp((self._now() - timedelta(days=self.retain_days)).isoformat())
        with self._connect() as connection:
            result = connection.execute("DELETE FROM event_log WHERE occurred_at<?", (cutoff,))
            connection.commit()
            return result.rowcount

    def backup(self, relative: str) -> Path:
        target = checked_path(self.root, relative)
        for suffix in ("-wal", "-shm", "-journal"):
            checked_path(self.root, relative + suffix)
        if target.exists():
            raise KCEError("CONFLICT", "备份目标已存在")
        if target.suffix != ".sqlite3":
            raise KCEError("INVALID_ARGUMENT", "备份须为独立 SQLite 文件")
        try:
            descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(descriptor)
            with self._connect(readonly=True) as source:
                destination = sqlite3.connect(target)
                try:
                    source.backup(destination)
                finally:
                    destination.close()
        except (OSError, sqlite3.Error):
            raise KCEError("UNAVAILABLE", "备份未确认完成；保留目标供核查") from None
        return target


class EventCollector:
    def __init__(self, store: EventStore):
        self.store = store
        self.recorded_count = self.duplicate_count = self.dropped_count = 0

    def try_record(self, event) -> bool:
        try:
            state = self.store.append(event)
            if state == "recorded":
                self.recorded_count += 1
            else:
                self.duplicate_count += 1
            return True
        except Exception:
            self.dropped_count += 1
            return False

    def record_read(self, asset_id: str, revision: int, *, domain_id: str) -> bool:
        return self.try_record(dict(event_id="evt-" + uuid4().hex, request_id="req-" + uuid4().hex,
            domain=domain_id, harness="kce", event_type="knowledge.read", asset_kind="knowledge",
            asset_id=asset_id, revision=str(revision), occurred_at=datetime.now(timezone.utc).isoformat(),
            evidence_kind="observed", result_code="ok"))
