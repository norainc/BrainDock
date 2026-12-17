"""受控 JSON 批准权威。pending 先于正文修改，实际索引读回后才 active。"""
import copy
import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import stat
from pathlib import PurePosixPath
from threading import get_ident
from types import MappingProxyType
from uuid import uuid4

import yaml

from ..errors import KCEError
from ..knowledge import ReadGrant, WikiProjectionRef, parse_note, read_note_bytes, safe_note_path
from ..router import terms
from ..validation import validate_agent_draft, validate_knowledge, validate_schema
from ..wiki import split_sections
from ..wiki_projection import MAX_PROJECTION_BYTES, compile_projection, encode_projection, verify_published_projection
from .. import validation
from .identity import current_principal
from .read_paths import make_read_path_pass, _metadata
from .io import atomic_json, checked, commit_lock, install_new, private_directory, publication_state_bytes, publication_state_snapshot, strict_json, strict_json_snapshot, write_new, writer_lock

NOTE_LIMIT = 1024 * 1024
FORMAL = {"wiki", "memory", "sources", "experience", "principles"}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _freeze_input(value):
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze_input(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze_input(item) for item in value)
    return value


class PublicationAuthority:
    def __init__(self, root: Path, domain_id: str):
        self.root = Path(root).absolute()
        if not self.root.is_dir() or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", domain_id):
            raise KCEError("INVALID_ARGUMENT", "批准权威部署无效")
        self.domain_id = domain_id
        self._read_context = ContextVar("kce_authority_read_scope", default=None)
        self._policy()
        self._state()

    @classmethod
    def bootstrap(cls, root: Path, domain_id: str, *, reviewers=None):
        root = Path(root).absolute()
        if not root.is_dir():
            raise KCEError("INVALID_ARGUMENT", "先准备知识根目录")
        control = checked(root, ".knowledge")
        try:
            control.mkdir(mode=0o755, exist_ok=True)
        except OSError:
            raise KCEError("UNAVAILABLE", "批准元数据目录不可用") from None
        policy_path, state_path = checked(root, ".knowledge/review-policy.json"), checked(root, ".knowledge/publications.json")
        if policy_path.exists() or state_path.exists():
            raise KCEError("CONFLICT", "批准权威已存在，不覆盖")
        allowed = list(reviewers) if reviewers is not None else [current_principal(domain_id)]
        atomic_json(policy_path, dict(version=1, domain_id=domain_id, reviewers=allowed), initial=True)
        atomic_json(state_path, dict(version=1, domain_id=domain_id, access_epoch=0, records={}, reviews=[]), initial=True)
        write_new(checked(root, ".knowledge/commit.lock"), b"0", mode=0o644)
        return cls(root, domain_id)

    def _policy(self, *, _snapshot=False):
        policy, fingerprint = strict_json_snapshot(checked(self.root, ".knowledge/review-policy.json"))
        if set(policy) != {"version", "domain_id", "reviewers"} or type(policy.get("version")) is not int or policy["version"] != 1:
            raise KCEError("UNSUPPORTED", "审核策略格式未验证")
        if policy["domain_id"] != self.domain_id:
            raise KCEError("FORBIDDEN", "审核策略不属于当前域")
        reviewers = policy["reviewers"]
        if not isinstance(reviewers, list) or not 1 <= len(reviewers) <= 64 or any(not isinstance(value, str) or not re.fullmatch(r"os-[0-9a-f]{64}", value) for value in reviewers):
            raise KCEError("UNAVAILABLE", "审核身份策略无效")
        return (policy, fingerprint) if _snapshot else policy

    def _authorize(self):
        actor = current_principal(self.domain_id)
        if actor not in self._policy()["reviewers"]:
            raise KCEError("FORBIDDEN", "当前 OS 身份没有审核权限")
        return actor

    def _target(self, relative, *, _path_pass=None, _return_key=False):
        path = None
        if _path_pass is not None:
            context = self._owned_read_context()
            if (context is None or context.get("path_pass") is not _path_pass or not _path_pass.active
                    or _path_pass.owner is not self or _path_pass.context is not context or str(_path_pass.root) != str(self.root)):
                raise KCEError("FORBIDDEN", "路径批次不属于当前受信读取")
            result = _path_pass.target(relative, _return_key=_return_key)
            if result is not None and _return_key:
                path, key = result
                if key.split('/', 1)[0] not in FORMAL:
                    raise KCEError("FORBIDDEN", "正式目标不在允许的知识目录")
                return path, key
            path = result
        if path is None:
            path = safe_note_path(self.root, relative)
        relative_path = path.relative_to(self.root)
        if relative_path.parts[0].casefold() not in FORMAL:
            raise KCEError("FORBIDDEN", "正式目标不在允许的知识目录")
        return (path, relative_path.as_posix().casefold()) if _return_key else path

    def _owned_read_context(self):
        context = self._read_context.get()
        try:
            task = asyncio.current_task()
        except RuntimeError:
            task = None
        if (context is not None and context["active"] and context["authority"] is self
                and context["domain"] == self.domain_id and context["thread"] == get_ident()
                and context["task"] is task):
            return context
        return None

    @contextmanager
    def read_scope(self):
        """受信网关完整请求的固定控制输入；不得跨Task/线程复用。"""
        try:
            task = asyncio.current_task()
        except RuntimeError:
            task = None
        context = dict(authority=self, domain=self.domain_id, thread=get_ident(), task=task,
            active=True, signature=None, final_paths=False)
        token = self._read_context.set(context)
        def final_paths():
            if self._owned_read_context() is not context:
                raise KCEError("FORBIDDEN", "只读作用域不属于当前调用")
            self._state(_scope=True, _full_paths=True)
            context["final_paths"] = True
        try:
            schema_sha = validation.publication_schema_digest()
            state = self._state(_scope=True, _full_paths=True)
            if validation.publication_schema_digest() != schema_sha:
                raise KCEError('CONFLICT', '批准Schema在初检期间发生变化')
            context['lookup_snapshot'] = _freeze_input({'records': state['records']})
            context['lookup_schema_sha'] = schema_sha
            yield final_paths
            self._state(_scope=True, _full_paths=not context["final_paths"])
        finally:
            context["active"] = False
            context.pop('lookup_snapshot', None)
            context.pop('lookup_schema_sha', None)
            self._read_context.reset(token)

    def _lookup_state(self):
        context = self._owned_read_context()
        if context is None or 'lookup_snapshot' not in context:
            return self._state(_scope=True)
        # 每次新读完整控制字节；仅复用本请求递归不可变的解析输入，绝不复用有效性。
        for name in ('.knowledge/review-policy.json', '.knowledge/publications.json'):
            lexical = self.root / name
            for component in (lexical, *lexical.parents):
                _metadata(component)
        _, policy_sha = self._policy(_snapshot=True)
        state_sha = digest(publication_state_bytes(checked(self.root, '.knowledge/publications.json')))
        if ((str(self.root), policy_sha, state_sha) != context['signature']
                or validation.publication_schema_digest() != context['lookup_schema_sha']):
            raise KCEError('CONFLICT', '只读请求期间批准、策略、根或Schema变化')
        return context['lookup_snapshot']

    def _state(self, *, _scope=False, _full_paths=False):
        context = self._owned_read_context() if _scope else None
        def check_schema():
            if (context is not None and 'lookup_schema_sha' in context
                    and validation.publication_schema_digest() != context['lookup_schema_sha']):
                raise KCEError('CONFLICT', '只读请求期间批准Schema变化')
        check_schema()
        _, policy_sha = self._policy(_snapshot=True)
        state, state_sha = publication_state_snapshot(checked(self.root, ".knowledge/publications.json"))
        if state.get("version") != 1:
            raise KCEError("UNSUPPORTED", "批准权威版本未验证")
        if state["domain_id"] != self.domain_id:
            raise KCEError("FORBIDDEN", "批准记录不属于当前域")
        if type(state["version"]) is not int or type(state["access_epoch"]) is not int:
            raise KCEError("UNAVAILABLE", "批准记录整数类型无效")
        signature = (str(self.root), policy_sha, state_sha)
        if context is not None and context["signature"] is not None and context["signature"] != signature:
            raise KCEError("CONFLICT", "只读请求期间批准或审核策略变化")
        reuse = context is not None and context["signature"] is not None and not _full_paths
        if reuse and context.get("records_signature") == signature:
            # 同一owned请求内已完成的纯记录一致性证明；对象仍是本次新解析结果。
            # 每次仍新读控制/Schema，_valid及选中正文/来源/最终全路径检查不复用。
            check_schema()
            return state
        targets = set()
        path_pass = make_read_path_pass(self.root, owner=self, context=context) if context is not None and not reuse else None
        previous = context.get("path_pass") if path_pass is not None else None
        if path_pass is not None:
            context["path_pass"] = path_pass
        try:
            for identifier, record in state["records"].items():
                if reuse:
                    target = PurePosixPath(record["relative"].replace("\\", "/")).as_posix().casefold()
                elif path_pass is not None:
                    _, target = self._target(record["relative"], _path_pass=path_pass, _return_key=True)
                else:
                    path = self._target(record["relative"])
                    target = path.relative_to(self.root).as_posix().casefold()
                if (identifier != record["id"] or type(record["revision"]) is not int
                        or type(record["access_epoch"]) is not int or record["access_epoch"] > state["access_epoch"] or target in targets):
                    raise KCEError("UNAVAILABLE", "批准记录一致性无效")
                targets.add(target)
            if path_pass is not None:
                path_pass.verify()
        finally:
            if path_pass is not None:
                path_pass.close()
                context["path_pass"] = previous
        if context is not None:
            context["signature"] = signature
            if reuse:
                context["records_signature"] = signature
        check_schema()
        return state

    def commit_stamp(self):
        """返回提交临界区核验的控制面不可变摘要。"""
        for name in (".knowledge/review-policy.json", ".knowledge/publications.json"):
            lexical = self.root / name
            for component in (lexical, *lexical.parents):
                _metadata(component)
        _, policy_sha = self._policy(_snapshot=True)
        state_sha = digest(publication_state_bytes(checked(self.root, ".knowledge/publications.json")))
        return (str(self.root), policy_sha, state_sha)

    def _save(self, state):
        validate_schema(state, "publication-state.schema.json")
        path = checked(self.root, ".knowledge/publications.json")
        with commit_lock(self.root, required=False, timeout_seconds=0.5):
            atomic_json(path, state)

    def _transition(self, state, record, action, actor):
        state["access_epoch"] += 1
        record["access_epoch"] = state["access_epoch"]
        state["records"][record["id"]] = record
        state["reviews"].append(dict(action=action, actor=actor, record=copy.deepcopy(record)))
        self._save(state)

    def _store_projection(self, record, epoch, projection):
        if projection is None:
            return None
        binding = dict(
            domain_id=self.domain_id, id=record["id"], revision=record["revision"],
            checksum=record["sha256"], access_epoch=epoch, source_refs=record["source_refs"],
        )
        raw = encode_projection(dict(binding=binding, projection=projection))
        if raw is None:
            return None
        checksum = digest(raw)
        directory = ".knowledge/candidates/" + record["candidate_id"]
        path = checked(self.root, directory + "/wiki-projection.json")
        if not path.exists():
            install_new(path, raw)
        if publication_state_bytes(path) != raw:
            raise KCEError("CONFLICT", "Wiki 派生文件正文冲突，保留现场")
        return checksum

    def _cas(self, state, identifier, revision, checksum, relative):
        if type(revision) is not int or revision < 0:
            raise KCEError("INVALID_ARGUMENT", "expected_revision 必须为非负整数")
        old = state["records"].get(identifier)
        path = self._target(relative)
        for record in state["records"].values():
            if record["id"] != identifier and record["relative"].casefold() == relative.casefold():
                raise KCEError("CONFLICT", "正式路径属于另一资产")
        if old is None:
            if revision != 0 or checksum is not None or path.exists():
                raise KCEError("CONFLICT", "新资产 CAS 不匹配或目标已存在")
        elif (old["state"] in {"deleted", "pending_index"} or old["revision"] != revision or old["sha256"] != checksum
              or old["relative"] != relative or not path.is_file() or digest(read_note_bytes(path, NOTE_LIMIT)) != checksum):
            raise KCEError("CONFLICT", "正式版本、状态或实际字节已变化")
        return old

    def prepare(self, draft, relative, *, normalizer, asset_id=None, expected_revision=0, expected_checksum=None):
        actor = self._authorize()
        draft_path = safe_note_path(self.root, draft)
        if draft_path.relative_to(self.root).parts[0].casefold() != "inbox":
            raise KCEError("FORBIDDEN", "审核候选必须来自 inbox")
        raw = read_note_bytes(draft_path, NOTE_LIMIT)
        original, body = parse_note(raw.replace(b"\r\n", b"\n").decode("utf-8"))
        canonical = validate_agent_draft(original)
        identifier = asset_id or "KB-" + uuid4().hex
        relative = self._target(relative).relative_to(self.root).as_posix()
        with writer_lock(self.root):
            state = self._state()
            if asset_id is not None and asset_id not in state["records"]:
                raise KCEError("CONFLICT", "更新目标尚未登记")
            old = self._cas(state, identifier, expected_revision, expected_checksum, relative)
            epoch = old["access_epoch"] if old else 0
        candidate_id = uuid4().hex
        private_directory(self.root, ".knowledge/candidates")
        bundle = checked(self.root, ".knowledge/candidates/" + candidate_id)
        vault = bundle / "vault"
        candidate = checked(vault, relative)
        try:
            candidate.parent.mkdir(parents=True)
        except OSError:
            raise KCEError("UNAVAILABLE", "候选目录不可用，保留现场") from None
        write_new(bundle / "draft.md", raw, mode=0o600)
        prepared = canonical | dict(id=identifier, status="reviewed", revision=expected_revision + 1,
                                     updated_at=datetime.now(timezone.utc).date().isoformat())
        content = "---\n" + yaml.safe_dump(prepared | {"embed": False}, allow_unicode=True) + "---\n" + body.rstrip()
        write_new(candidate, content.encode("utf-8"))
        try:
            normalizer(vault)
        except Exception:
            raise KCEError("UNAVAILABLE", "候选规范化失败，保留候选供核查") from None
        normalized = read_note_bytes(candidate, NOTE_LIMIT)
        canonical_lf = normalized.replace(b"\r\n", b"\n")
        if canonical_lf != normalized:
            try:
                candidate.write_bytes(canonical_lf)
            except OSError:
                raise KCEError("UNAVAILABLE", "候选 LF 规范化失败，禁止批准") from None
            normalized = canonical_lf
        normalized_meta, normalized_body = parse_note(normalized.decode("utf-8"))
        if validate_knowledge(normalized_meta) != prepared or normalized_meta.get("embed") is not False or normalized_body != body.rstrip():
            raise KCEError("CONFLICT", "规范化改变候选语义，必须重新审核")
        with writer_lock(self.root):
            self._authorize()
            self._cas(self._state(), identifier, expected_revision, expected_checksum, relative)
            if digest(read_note_bytes(draft_path, NOTE_LIMIT)) != digest(raw):
                raise KCEError("CONFLICT", "准备期间草稿变化")
            metadata = dict(version=1, domain_id=self.domain_id, id=identifier, relative=relative, draft=draft,
                draft_sha256=digest(raw), revision=expected_revision + 1, expected_revision=expected_revision,
                expected_checksum=expected_checksum, expected_epoch=epoch, sha256=digest(normalized), prepared_by=actor)
            atomic_json(bundle / "candidate.json", metadata, initial=True)
        return dict(candidate_id=candidate_id, candidate_vault=str(vault), id=identifier,
                    revision=prepared["revision"], sha256=digest(normalized), state="prepared")

    def _candidate(self, candidate_id):
        if not isinstance(candidate_id, str) or not re.fullmatch(r"[0-9a-f]{32}", candidate_id):
            raise KCEError("INVALID_ARGUMENT", "候选 ID 无效")
        bundle = checked(self.root, ".knowledge/candidates/" + candidate_id)
        value = strict_json(checked(bundle, "candidate.json"))
        keys = {"version", "domain_id", "id", "relative", "draft", "draft_sha256", "revision", "expected_revision", "expected_checksum", "expected_epoch", "sha256", "prepared_by"}
        if (set(value) != keys or type(value["version"]) is not int or value["version"] != 1 or value["domain_id"] != self.domain_id
                or any(type(value[field]) is not int for field in ("revision", "expected_revision", "expected_epoch"))
                or value["revision"] != value["expected_revision"] + 1 or value["expected_epoch"] < 0):
            raise KCEError("UNAVAILABLE", "候选控制记录无效")
        return value, checked(bundle / "vault", value["relative"])

    async def approve(self, candidate_id, checksum, *, indexer, backend):
        actor = self._authorize()
        candidate, candidate_path = self._candidate(candidate_id)
        raw = read_note_bytes(candidate_path, NOTE_LIMIT)
        frozen_draft = checked(self.root, ".knowledge/candidates/" + candidate_id + "/draft.md")
        if digest(read_note_bytes(frozen_draft, NOTE_LIMIT)) != candidate["draft_sha256"]:
            raise KCEError("CONFLICT", "冻结草稿快照已变化")
        if checksum != candidate["sha256"] or digest(raw) != checksum:
            raise KCEError("CONFLICT", "批准的候选 SHA 与实际内容不一致")
        metadata, body = parse_note(raw.decode("utf-8"))
        canonical = validate_knowledge(metadata)
        if canonical["id"] != candidate["id"] or canonical["revision"] != candidate["revision"] or canonical["status"] not in {"reviewed", "verified"} or metadata.get("embed") is not False or not canonical["sources"]:
            raise KCEError("CONFLICT", "候选身份、版本或审核状态不一致")
        projection = compile_projection(metadata=metadata, body=body, split_sections=split_sections, terms=terms)
        with writer_lock(self.root):
            self._authorize()
            state = self._state()
            old = self._cas(state, candidate["id"], candidate["expected_revision"], candidate["expected_checksum"], candidate["relative"])
            if (old["access_epoch"] if old else 0) != candidate["expected_epoch"]:
                raise KCEError("CONFLICT", "候选准备后批准 epoch 已改变")
            draft_raw = read_note_bytes(safe_note_path(self.root, candidate["draft"]), NOTE_LIMIT)
            if digest(draft_raw) != candidate["draft_sha256"]:
                raise KCEError("CONFLICT", "原草稿已变更，重新准备")
            draft_metadata = validate_agent_draft(parse_note(draft_raw.replace(b"\r\n", b"\n").decode("utf-8"))[0])
            source_refs = []
            source_memo, source_budget = {}, {"nodes": 0, "edges": 0}
            dependencies = canonical["sources"] + [edge["target"] for edge in canonical["related"]
                if edge["type"] in {"depends_on", "derived_from", "validated_by"}]
            for edge in canonical["related"]:
                source = state["records"].get(edge["target"])
                if source is not None and edge["type"] in {"depends_on", "derived_from", "validated_by"} and "revision" in edge and edge["revision"] != str(source["revision"]):
                    raise KCEError("CONFLICT", "声明的依赖版本与当前批准不一致")
            for source in dict.fromkeys(dependencies):
                known = state["records"].get(source)
                resolved = known is not None and known["state"] == "active" and self._valid(state, source, set(), source_memo, source_budget)
                if known is not None and not resolved:
                    raise KCEError("CONFLICT", "已登记来源不可用，必须复审后再发布")
                source_refs.append(dict(id=source, state="resolved" if resolved else "unresolved",
                                        revision=known["revision"] if resolved else None, sha256=known["sha256"] if resolved else None))
            record = dict(id=candidate["id"], candidate_id=candidate_id, relative=candidate["relative"], revision=candidate["revision"], sha256=checksum,
                access_epoch=0, state="pending_index", reviewer_ref=actor, reviewed_at=datetime.now(timezone.utc).isoformat(),
                draft_id=draft_metadata["id"],
                draft_sha256=candidate["draft_sha256"], sources=canonical["sources"], related=canonical["related"], source_refs=source_refs)
            self._transition(state, record, "publish", actor)
            pending_epoch = record["access_epoch"]
            target = self._target(record["relative"])
            try:
                if old is not None:
                    history = checked(self.root, ".knowledge/history/" + uuid4().hex + ".md")
                    private_directory(self.root, ".knowledge/history")
                    os.rename(target, history)
                    if digest(read_note_bytes(history, NOTE_LIMIT)) != candidate["expected_checksum"]:
                        raise KCEError("CONFLICT", "移入历史的实际旧文件发生竞争，保留双方")
                target.parent.mkdir(parents=True, exist_ok=True)
                install_new(target, raw)
            except (KCEError, OSError):
                record["state"] = "quarantined"
                self._transition(state, record, "quarantine", actor)
                raise KCEError("CONFLICT", "发布文件阶段失败，保留现场且不放行") from None
        try:
            await indexer()
            payload = await backend.read(record["relative"])
            if not isinstance(payload, dict) or payload.get("content") != raw.decode("utf-8") or payload.get("checksum") != checksum:
                raise KCEError("STALE_INDEX", "BM 实际返回与批准版本不同")
            if read_note_bytes(self._target(record["relative"]), NOTE_LIMIT) != raw:
                raise KCEError("STALE_INDEX", "索引改变或外部修改了批准文件")
        except Exception as failure:
            with writer_lock(self.root):
                state = self._state()
                current = state["records"].get(record["id"])
                if current and current["state"] == "pending_index" and current["access_epoch"] == pending_epoch:
                    current["state"] = "quarantined"
                    self._transition(state, current, "quarantine", actor)
            if isinstance(failure, KCEError):
                raise failure
            raise KCEError("UNAVAILABLE", "索引或实际读回失败，不恢复旧批准") from None
        with writer_lock(self.root):
            self._authorize()
            state = self._state()
            current = state["records"].get(record["id"])
            if not current or current["state"] != "pending_index" or current["access_epoch"] != pending_epoch:
                raise KCEError("CONFLICT", "索引期间批准发生变化，禁止晚到激活")
            if read_note_bytes(self._target(current["relative"]), NOTE_LIMIT) != raw:
                current["state"] = "quarantined"
                self._transition(state, current, "quarantine", actor)
                raise KCEError("STALE_INDEX", "激活前文件已改变")
            probe = state | {"records": state["records"] | {current["id"]: current | {"state": "active"}}}
            try:
                projection_sha = self._store_projection(current, state["access_epoch"] + 1, projection)
                if not self._valid(probe, current["id"], set()):
                    raise KCEError("CONFLICT", "来源在索引期间变化，必须重新审核")
            except KCEError:
                current["state"] = "quarantined"
                self._transition(state, current, "quarantine", actor)
                raise
            if projection_sha is not None:
                current["wiki_projection_sha256"] = projection_sha
            current["state"] = "active"
            self._transition(state, current, "activate", actor)
            return dict(id=current["id"], revision=current["revision"], checksum=current["sha256"], state="active", access_epoch=current["access_epoch"])

    def lookup(self, identifier):
        state = self._lookup_state()
        if not self._valid(state, identifier, set()):
            return None
        record = state["records"].get(identifier)
        projection = None
        if "wiki_projection_sha256" in record:
            sources = tuple((ref["id"], ref["state"], ref["revision"], ref["sha256"]) for ref in record["source_refs"])
            projection = WikiProjectionRef(record["candidate_id"], record["wiki_projection_sha256"], sources)
        return ReadGrant(self.domain_id, record["id"], record["relative"], record["revision"], record["sha256"],
                         record["access_epoch"], record["reviewer_ref"], projection)

    def _read_wiki_projection(self, grant):
        """隔离读取器。接收同一次正常授权流程已核验的 grant。"""
        reference = grant.wiki_projection
        if (grant.domain_id != self.domain_id or not isinstance(reference, WikiProjectionRef)
                or not re.fullmatch("[0-9a-f]{32}", reference.candidate_id)):
            raise KCEError("FORBIDDEN", "Wiki 派生引用越界")
        relative = ".knowledge/candidates/" + reference.candidate_id + "/wiki-projection.json"
        lexical = self.root / relative
        for part in (lexical, *lexical.parents):
            info = _metadata(part)
            if part == lexical and not stat.S_ISREG(info.st_mode):
                raise KCEError("UNAVAILABLE", "Wiki 派生文件不可用")
            if part == self.root:
                break
        path = checked(self.root, relative)
        try:
            with path.open("rb") as stream:
                raw = stream.read(MAX_PROJECTION_BYTES + 1)
        except OSError:
            raise KCEError("UNAVAILABLE", "Wiki 派生文件不可读") from None
        binding = dict(domain_id=self.domain_id, id=grant.id, revision=grant.revision, checksum=grant.sha256,
                       access_epoch=grant.access_epoch, source_refs=[
                           dict(id=id_, state=state, revision=revision, sha256=checksum)
                           for id_, state, revision, checksum in reference.sources
                       ])
        value = verify_published_projection(raw, checksum=reference.sha256, binding=binding)
        if value is None:
            raise KCEError("UNAVAILABLE", "Wiki 派生文件与批准版本不一致")
        return value

    def _valid(self, state, identifier, visited, memo=None, budget=None):
        memo = {} if memo is None else memo
        budget = {"nodes": 0, "edges": 0} if budget is None else budget
        if len(visited) >= 64:
            raise KCEError("BUDGET_EXCEEDED", "来源复核超过深度预算")
        if identifier in memo:
            valid, height = memo[identifier]
            if len(visited) + height > 64:
                raise KCEError("BUDGET_EXCEEDED", "来源复核超过深度预算")
            return valid
        budget["nodes"] += 1
        if budget["nodes"] > 4096:
            raise KCEError("BUDGET_EXCEEDED", "来源复核超过节点预算")
        record = state["records"].get(identifier)
        if not record or record["state"] != "active":
            memo[identifier] = (False, 0)
            return False
        if identifier in visited:
            return False
        path = self._target(record["relative"])
        if not path.is_file() or digest(read_note_bytes(path, NOTE_LIMIT)) != record["sha256"]:
            memo[identifier] = (False, 0)
            return False
        height = 1
        for reference in record["source_refs"]:
            budget["edges"] += 1
            if budget["edges"] > 16384:
                raise KCEError("BUDGET_EXCEEDED", "来源复核超过边预算")
            if reference["state"] == "unresolved" and reference["id"] in state["records"]:
                memo[identifier] = (False, 0)
                return False
            if reference["state"] == "resolved":
                source = state["records"].get(reference["id"])
                if (not source or source["revision"] != reference["revision"] or source["sha256"] != reference["sha256"]
                        or not self._valid(state, reference["id"], visited | {identifier}, memo, budget)):
                    memo[identifier] = (False, 0)
                    return False
                height = max(height, 1 + memo[reference["id"]][1])
        memo[identifier] = (True, height)
        return True

    def status(self, identifier=None):
        self._authorize()
        state = self._state()
        records = state["records"]
        memo, budget = {}, {"nodes": 0, "edges": 0}
        def view(record):
            if record is None:
                return None
            readable = self._valid(state, record["id"], set(), memo, budget)
            return copy.deepcopy(record) | dict(readable=readable, validity="readable" if readable else "stale" if record["state"] == "active" else "inactive")
        return view(records.get(identifier)) if identifier is not None else [view(record) for record in records.values()]

    def revoke(self, identifier, *, expected_revision, delete=False):
        actor = self._authorize()
        with writer_lock(self.root):
            self._authorize()
            state = self._state()
            record = state["records"].get(identifier)
            if type(expected_revision) is not int or not record or record["revision"] != expected_revision:
                raise KCEError("CONFLICT", "撤回版本不匹配")
            if record["state"] == "deleted":
                return dict(id=identifier, state="deleted", access_epoch=record["access_epoch"])
            record["state"] = "deleted" if delete else "revoked"
            record.pop("wiki_projection_sha256", None)
            self._transition(state, record, "delete" if delete else "revoke", actor)
            if delete:
                path = self._target(record["relative"])
                if path.is_file():
                    history = checked(self.root, ".knowledge/history/" + uuid4().hex + ".md")
                    try:
                        private_directory(self.root, ".knowledge/history")
                        os.rename(path, history)
                    except (OSError, KCEError):
                        raise KCEError("UNAVAILABLE", "批准已撤回，正文移动未完成，保留现场") from None
            return dict(id=identifier, state=record["state"], access_epoch=record["access_epoch"])
