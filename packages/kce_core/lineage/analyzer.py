"""KCE-015：固定快照下的血缘图构建、变更影响分析与周报生成；不自动发布或调用模型。"""
from collections import defaultdict, deque
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from uuid import uuid4

from ..capabilities import DEPENDENCY, _files, _snapshot
from ..errors import KCEError
from ..knowledge import parse_note, read_note_bytes, safe_note_path
from ..observatory.heat import HeatService
from ..observatory.store import EventStore
from ..publication.authority import NOTE_LIMIT, PublicationAuthority
from ..publication.io import checked
from ..validation import parse_yaml, validate_knowledge, validate_schema
from .store import LineageStore, checked_lineage_path

WEEK_PATTERN = re.compile(r"^([0-9]{4})-W(0[1-9]|[1-4][0-9]|5[0-3])$")
COMMIT_SHA_PATTERN = re.compile(r"^[0-9a-f]{40,64}$")
DEPENDENCY_EDGES = {"derived_from", "validated_by", "depends_on", "part_of", "supersedes", "implemented_by", "applied_in"}
RISK_RANKS = {"critical": 4, "high": 3, "medium": 2, "low": 1}


def _authority_stamp(authority: PublicationAuthority):
    return authority.commit_stamp()


def _checked_dir(root: Path, label: str) -> Path:
    path = Path(root).absolute()
    for component in (path, *path.parents):
        if component.is_symlink() or component.is_junction():
            raise KCEError("FORBIDDEN", f"{label}根目录不允许链接")
    if not path.is_dir():
        raise KCEError("UNAVAILABLE", f"{label}根目录不可用")
    return path.resolve()


def _validate_roots(knowledge_root: Path, capability_root: Path, runtime_root: Path) -> tuple[Path, Path, Path]:
    roots = (
        _checked_dir(knowledge_root, "知识"),
        _checked_dir(capability_root, "能力"),
        _checked_dir(runtime_root, "运行"),
    )
    for i, first in enumerate(roots):
        for second in roots[i + 1:]:
            if first.is_relative_to(second) or second.is_relative_to(first):
                raise KCEError("FORBIDDEN", "血缘分析的三个根目录必须独立且不重叠")
    return roots


def _parse_as_of_and_week(as_of: datetime | None, schedule_bucket: str | None) -> tuple[datetime, str]:
    if as_of is None:
        current = datetime.now(timezone.utc)
    else:
        if not isinstance(as_of, datetime) or as_of.tzinfo is None:
            raise KCEError("INVALID_ARGUMENT", "血缘分析基准时间必须包含时区")
        current = as_of.astimezone(timezone.utc)
    if schedule_bucket is None:
        iso_year, iso_week, _ = current.date().isocalendar()
        return current, f"{iso_year:04d}-W{iso_week:02d}"
    if not isinstance(schedule_bucket, str):
        raise KCEError("INVALID_ARGUMENT", "周报周期格式无效")
    match = WEEK_PATTERN.fullmatch(schedule_bucket)
    if match is None:
        raise KCEError("INVALID_ARGUMENT", "周报周期必须为 YYYY-Www")
    try:
        date.fromisocalendar(int(match.group(1)), int(match.group(2)), 1)
    except ValueError:
        raise KCEError("INVALID_ARGUMENT", "周报 ISO 周序号无效") from None
    return current, schedule_bucket


def _git_env(root: Path) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}
    }
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_OPTIONAL_LOCKS="0",
        GIT_CEILING_DIRECTORIES=str(root.parent),
    )
    return env


def _run_git(root: Path, *arguments: str) -> bytes:
    try:
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull, "-C", str(root), *arguments],
            env=_git_env(root),
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise KCEError("UNAVAILABLE", "Git 检查不可用") from None
    if result.returncode != 0:
        raise KCEError("UNAVAILABLE", "Git 工作区不可检查")
    return result.stdout


def _inspect_git_root(root: Path, *, require_git: bool) -> str | None:
    dot_git = root / ".git"
    if dot_git.is_symlink() or dot_git.is_junction():
        raise KCEError("FORBIDDEN", "Git 元数据不允许链接")
    if not dot_git.exists():
        if require_git:
            raise KCEError("UNAVAILABLE", "缺少受控 Git 仓库")
        return None
    toplevel = Path(_run_git(root, "rev-parse", "--show-toplevel").decode("utf-8", errors="replace").strip()).resolve()
    if toplevel != root.resolve():
        raise KCEError("FORBIDDEN", "Git 仓库根与受控域根目录不一致")
    if _run_git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all"):
        raise KCEError("CONFLICT", "Git 存在未提交变更或冲突；停止血缘分析")
    head = _run_git(root, "rev-parse", "--verify", "HEAD").decode("ascii", errors="replace").strip()
    if not COMMIT_SHA_PATTERN.fullmatch(head):
        raise KCEError("UNAVAILABLE", "Git HEAD 版本格式无效")
    return head


def _git_diff_entries(root: Path, prev_head: str | None, curr_head: str | None) -> list[dict]:
    if not prev_head or not curr_head or prev_head == curr_head:
        return []
    if not COMMIT_SHA_PATTERN.fullmatch(prev_head) or not COMMIT_SHA_PATTERN.fullmatch(curr_head):
        return []
    raw = _run_git(root, "diff", "--name-status", "-z", prev_head, curr_head)
    tokens = [token.decode("utf-8", errors="replace") for token in raw.split(b"\x00") if token]
    entries, index = [], 0
    while index < len(tokens):
        status = tokens[index]
        index += 1
        if index >= len(tokens):
            break
        path = tokens[index].replace("\\", "/")
        index += 1
        if status.startswith(("R", "C")) and index < len(tokens):
            new_path = tokens[index].replace("\\", "/")
            index += 1
            entries.append(dict(status=status, path=new_path, old_path=path))
        else:
            entries.append(dict(status=status, path=path))
    return sorted(entries, key=lambda item: (item["path"], item["status"]))


def _classify_knowledge_kind(relative: str, asset_type: str) -> str:
    top = relative.split("/", 1)[0].casefold()
    if asset_type == "source" or top == "sources":
        return "source"
    if top == "wiki" or asset_type in {"concept", "research"}:
        return "wiki"
    return "knowledge"


def _scan_knowledge_files(knowledge_root: Path) -> tuple[dict[str, list[dict]], list[tuple[str, str]]]:
    entries_by_id: dict[str, list[dict]] = defaultdict(list)
    digest_pairs: list[tuple[str, str]] = []

    def refuse_walk(error):
        raise error

    try:
        for directory, dirs, files in os.walk(knowledge_root, followlinks=False, onerror=refuse_walk):
            for name in dirs + files:
                child = Path(directory) / name
                if child.is_symlink() or child.is_junction():
                    raise KCEError("FORBIDDEN", "知识目录不允许链接")
            dirs[:] = sorted(name for name in dirs if name not in {".git", ".obsidian", ".knowledge", "inbox"})
            for name in sorted(files):
                if not name.lower().endswith(".md"):
                    continue
                path = Path(directory) / name
                relative = path.relative_to(knowledge_root).as_posix()
                safe_note_path(knowledge_root, relative)
                raw = read_note_bytes(path, NOTE_LIMIT)
                raw_sha = hashlib.sha256(raw).hexdigest()
                digest_pairs.append((relative, raw_sha))
                metadata, body = parse_note(raw.decode("utf-8"))
                canonical = validate_knowledge(metadata)
                entries_by_id[canonical["id"]].append(
                    dict(
                        id=canonical["id"],
                        relative=relative,
                        sha256=raw_sha,
                        metadata=canonical,
                        body=body,
                    )
                )
    except KCEError:
        raise
    except (OSError, UnicodeError):
        raise KCEError("UNAVAILABLE", "无法检查知识目录") from None
    return entries_by_id, sorted(digest_pairs)


def _load_knowledge_snapshot(knowledge_root: Path, domain_id: str) -> dict:
    control_dir = checked(knowledge_root, ".knowledge")
    policy_path = checked(knowledge_root, ".knowledge/review-policy.json")
    state_path = checked(knowledge_root, ".knowledge/publications.json")
    has_control = policy_path.exists() or state_path.exists()
    authority = None
    start_stamp = None
    authority_records = {}
    control_digest = None
    if has_control or (control_dir.exists() and any(control_dir.iterdir())):
        authority = PublicationAuthority(knowledge_root, domain_id)
        start_stamp = _authority_stamp(authority)
        state = authority._state()
        authority_records = dict(state["records"])
        control_digest = start_stamp[2]

    disk_by_id, digest_pairs = _scan_knowledge_files(knowledge_root)
    if control_digest is not None:
        digest_pairs.append((".knowledge/publications.json", control_digest))
    snapshot_sha = hashlib.sha256(
        json.dumps(digest_pairs, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    nodes: dict[str, dict] = {}
    findings: list[dict] = []
    disk_by_rel: dict[str, dict] = {}
    body_texts: dict[str, str] = {}

    for identifier, items in sorted(disk_by_id.items()):
        for item in items:
            disk_by_rel[item["relative"]] = item
        if len(items) > 1:
            findings.append(
                dict(
                    kind="duplicate_id",
                    severity="high",
                    node_id=identifier,
                    target_id=identifier,
                    message="知识仓库存在重复 ID",
                    details=dict(paths=[item["relative"] for item in items]),
                )
            )
        chosen = items[0]
        meta = chosen["metadata"]
        node_kind = _classify_knowledge_kind(chosen["relative"], meta["type"])
        record = authority_records.get(identifier)
        authority_state = record["state"] if record is not None else ("unregistered" if authority is not None else "markdown_only")
        status_val = meta["status"] if len(items) == 1 else "conflicted"
        if authority is not None and record is None and meta["status"] in {"reviewed", "verified"}:
            findings.append(
                dict(
                    kind="unregistered_formal_asset",
                    severity="low",
                    node_id=identifier,
                    target_id=identifier,
                    message="正式目录存在未纳入批准台账的文档",
                    details=dict(relative_path=chosen["relative"]),
                )
            )
        nodes[identifier] = dict(
            id=identifier,
            node_kind=node_kind,
            asset_type=meta["type"],
            version_or_rev=str(meta["revision"]),
            revision_int=meta["revision"],
            content_sha256=chosen["sha256"],
            status=status_val,
            authority_state=authority_state,
            relative_path=chosen["relative"],
            review_after=meta.get("review_after"),
            exists=True,
            duplicate=len(items) > 1,
            sources=list(meta["sources"]),
            related=list(meta["related"]),
            source_refs=list(record["source_refs"]) if record is not None else [],
        )
        if len(items) == 1:
            body_texts[identifier] = chosen["body"]

    for identifier, record in sorted(authority_records.items()):
        state_name = record["state"]
        disk_item = disk_by_id.get(identifier, [None])[0]
        if state_name == "active":
            if disk_item is None or disk_item["relative"] != record["relative"]:
                findings.append(
                    dict(
                        kind="missing_file",
                        severity="critical",
                        node_id=identifier,
                        target_id=identifier,
                        message="已激活知识正文缺失或路径不一致",
                        details=dict(expected_relative=record["relative"]),
                    )
                )
            else:
                disk_meta = disk_item["metadata"]
                if disk_item["sha256"] != record["sha256"] or disk_meta["revision"] != record["revision"]:
                    findings.append(
                        dict(
                            kind="authority_file_mismatch",
                            severity="critical",
                            node_id=identifier,
                            target_id=identifier,
                            message="已激活知识文件与批准快照哈希或版本不一致",
                            details=dict(
                                expected_revision=record["revision"],
                                actual_revision=disk_meta["revision"],
                                expected_sha256=record["sha256"],
                                actual_sha256=disk_item["sha256"],
                            ),
                        )
                    )
                if disk_meta["status"] not in {"reviewed", "verified"}:
                    findings.append(
                        dict(
                            kind="conflict",
                            severity="high",
                            node_id=identifier,
                            target_id=identifier,
                            message="批准台账为 active 但正文 status 状态冲突",
                            details=dict(authority_state=state_name, file_status=disk_meta["status"]),
                        )
                    )
        if identifier not in nodes:
            node_kind = _classify_knowledge_kind(record["relative"], "source" if record["relative"].startswith("sources/") else "concept")
            nodes[identifier] = dict(
                id=identifier,
                node_kind=node_kind,
                asset_type="source" if node_kind == "source" else "concept",
                version_or_rev=str(record["revision"]),
                revision_int=record["revision"],
                content_sha256=record["sha256"],
                status=state_name,
                authority_state=state_name,
                relative_path=record["relative"],
                review_after=None,
                exists=False,
                duplicate=False,
                sources=list(record["sources"]),
                related=list(record["related"]),
                source_refs=list(record["source_refs"]),
            )

    return dict(
        authority=authority,
        start_stamp=start_stamp,
        snapshot_sha256=snapshot_sha,
        nodes=nodes,
        findings=findings,
        body_texts=body_texts,
        authority_records=authority_records,
    )


def _capability_body_path(parent: Path, manifest: dict, files: dict[str, bytes]) -> str | None:
    if manifest["kind"] == "skill":
        candidate = (parent / "SKILL.md").as_posix()
        return candidate if candidate in files else None
    candidates = [
        f"{manifest['kind'].upper()}.md",
        f"{manifest['name']}.md",
        "CAPABILITY.md",
    ]
    for name in candidates:
        candidate = (parent / name).as_posix()
        if candidate in files:
            return candidate
    return None


def _extract_body_and_frontmatter(raw: bytes) -> tuple[dict | None, str]:
    try:
        text = raw.decode("utf-8")
    except UnicodeError:
        raise KCEError("INVALID_ARGUMENT", "能力正文必须为 UTF-8") from None
    lines = text.splitlines()
    if lines and lines[0] == "---" and "---" in lines[1:]:
        end = lines.index("---", 1)
        meta = parse_yaml("\n".join(lines[1:end]))
        return (meta if isinstance(meta, dict) else None), "\n".join(lines[end + 1:])
    return None, text


def _load_capability_snapshot(capability_root: Path) -> dict:
    root, files = _files(capability_root, ignore_root_git=True)
    snapshot_sha = _snapshot(files)
    entries_by_id: dict[str, list[dict]] = defaultdict(list)

    for rel_name, data in sorted(files.items()):
        if Path(rel_name).name != "capability.yaml":
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeError:
            raise KCEError("INVALID_ARGUMENT", "能力清单必须为 UTF-8") from None
        manifest = parse_yaml(text)
        validate_schema(manifest, "capability.schema.json")
        parent = Path(rel_name).parent
        entries_by_id[manifest["id"]].append(
            dict(
                id=manifest["id"],
                rel_name=rel_name,
                parent=parent,
                manifest=manifest,
            )
        )

    nodes: dict[str, dict] = {}
    findings: list[dict] = []
    manifests: dict[str, dict] = {}
    body_texts: dict[str, str] = {}

    for identifier, items in sorted(entries_by_id.items()):
        if len(items) > 1:
            findings.append(
                dict(
                    kind="duplicate_id",
                    severity="high",
                    node_id=identifier,
                    target_id=identifier,
                    message="能力仓库存在重复 ID",
                    details=dict(paths=[item["rel_name"] for item in items]),
                )
            )
        chosen = items[0]
        manifest = chosen["manifest"]
        parent = chosen["parent"]
        body_rel = _capability_body_path(parent, manifest, files)
        body_hash = None
        if body_rel is None:
            findings.append(
                dict(
                    kind="missing_file",
                    severity="critical",
                    node_id=identifier,
                    target_id=identifier,
                    message="能力正文文件缺失",
                    details=dict(manifest=chosen["rel_name"]),
                )
            )
        else:
            body_bytes = files[body_rel]
            body_hash = hashlib.sha256(body_bytes).hexdigest()
            if body_hash != manifest["content_sha256"]:
                findings.append(
                    dict(
                        kind="hash_mismatch",
                        severity="critical",
                        node_id=identifier,
                        target_id=identifier,
                        message="能力正文 content_sha256 与文件不一致",
                        details=dict(expected=manifest["content_sha256"], actual=body_hash),
                    )
                )
            fm, body_text = _extract_body_and_frontmatter(body_bytes)
            if len(items) == 1:
                body_texts[identifier] = body_text
            if fm is not None and (fm.get("name") != parent.name or fm.get("version") != manifest["version"] or manifest["name"] != parent.name):
                findings.append(
                    dict(
                        kind="version_mismatch",
                        severity="high",
                        node_id=identifier,
                        target_id=identifier,
                        message="能力正文 frontmatter 与 manifest 名称或版本不一致",
                        details=dict(manifest_version=manifest["version"], frontmatter_version=fm.get("version")),
                    )
                )

        for res_rel, expected_res_sha in manifest["resources"].items():
            resolved = resolve_within_safe(root, parent, res_rel)
            if resolved not in files:
                findings.append(
                    dict(
                        kind="missing_file",
                        severity="high",
                        node_id=identifier,
                        target_id=identifier,
                        message="能力声明资源缺失",
                        details=dict(resource=res_rel),
                    )
                )
            else:
                actual_res_sha = hashlib.sha256(files[resolved]).hexdigest()
                if actual_res_sha != expected_res_sha:
                    findings.append(
                        dict(
                            kind="hash_mismatch",
                            severity="high",
                            node_id=identifier,
                            target_id=identifier,
                            message="能力声明资源哈希不一致",
                            details=dict(resource=res_rel),
                        )
                    )

        node_kind = "workflow" if manifest["kind"] == "workflow" else "capability"
        nodes[identifier] = dict(
            id=identifier,
            node_kind=node_kind,
            asset_type=manifest["kind"],
            version_or_rev=manifest["version"],
            revision_int=None,
            content_sha256=body_hash or manifest["content_sha256"],
            status=manifest["status"] if len(items) == 1 else "conflicted",
            authority_state=manifest["status"],
            relative_path=chosen["rel_name"],
            review_after=None,
            exists=body_rel is not None,
            duplicate=len(items) > 1,
        )
        manifests[identifier] = manifest

    return dict(
        snapshot_sha256=snapshot_sha,
        nodes=nodes,
        findings=findings,
        manifests=manifests,
        body_texts=body_texts,
    )


def resolve_within_safe(root: Path, parent: Path, relative: str) -> str:
    from ..deployment import resolve_within

    path = resolve_within(root / parent, relative)
    return path.relative_to(root).as_posix()


def _parse_knowledge_ref(reference: str) -> tuple[str, str]:
    if "@" in reference and not reference.startswith("@"):
        target, _, version = reference.rpartition("@")
        if target and version:
            return target, version
    return reference, "*"


def _build_edges(
    nodes: dict[str, dict],
    cap_manifests: dict[str, dict],
    body_texts: dict[str, str],
) -> tuple[list[dict], list[dict]]:
    edges: list[dict] = []
    explicit_targets: dict[str, set[str]] = defaultdict(set)

    for node_id, node in sorted(nodes.items()):
        if node["node_kind"] in {"source", "wiki", "knowledge"}:
            ver = node["version_or_rev"] or "0"
            related_versions = {}
            for rel in node.get("related", []):
                if rel["type"] in {"derived_from", "depends_on", "validated_by"} and "revision" in rel:
                    related_versions[rel["target"]] = rel["revision"]
                edges.append(
                    dict(
                        from_id=node_id,
                        from_ver=ver,
                        edge_type=rel["type"],
                        to_id=rel["target"],
                        to_ver=rel.get("revision", "*"),
                        provenance="frontmatter.related",
                        confidence_kind="explicit",
                    )
                )
                explicit_targets[node_id].add(rel["target"])

            receipt_map = {ref["id"]: ref for ref in node.get("source_refs", [])}
            for src_id in node.get("sources", []):
                if src_id in explicit_targets[node_id] and src_id in related_versions:
                    continue
                ref = receipt_map.get(src_id)
                if ref is not None and ref["state"] == "resolved" and ref["revision"] is not None:
                    to_ver = str(ref["revision"])
                    provenance = "publication_receipt"
                else:
                    to_ver = related_versions.get(src_id, "*")
                    provenance = "frontmatter.sources"
                edges.append(
                    dict(
                        from_id=node_id,
                        from_ver=ver,
                        edge_type="derived_from",
                        to_id=src_id,
                        to_ver=to_ver,
                        provenance=provenance,
                        confidence_kind="explicit",
                    )
                )
                explicit_targets[node_id].add(src_id)

    for cap_id, manifest in sorted(cap_manifests.items()):
        ver = manifest["version"]
        for ref in manifest["knowledge_refs"]:
            target_id, target_ver = _parse_knowledge_ref(ref)
            edges.append(
                dict(
                    from_id=cap_id,
                    from_ver=ver,
                    edge_type="depends_on",
                    to_id=target_id,
                    to_ver=target_ver,
                    provenance="manifest.knowledge_refs",
                    confidence_kind="explicit",
                )
            )
            explicit_targets[cap_id].add(target_id)

        for field in ("required_dependencies", "optional_dependencies"):
            for ref in manifest[field]:
                match = DEPENDENCY.fullmatch(ref)
                if match is None:
                    continue
                dep_id, dep_ver = match.groups()
                edges.append(
                    dict(
                        from_id=cap_id,
                        from_ver=ver,
                        edge_type="depends_on",
                        to_id=dep_id,
                        to_ver=dep_ver,
                        provenance="manifest." + field,
                        confidence_kind="explicit",
                    )
                )
                explicit_targets[cap_id].add(dep_id)

    # Candidate inferred edges (non-causal, explicitly tagged).
    known_ids = sorted(node_id for node_id, node in nodes.items() if node.get("exists", True))
    candidate_edges: list[dict] = []
    patterns = {
        target_id: re.compile(r"(?<![A-Za-z0-9_.-])" + re.escape(target_id) + r"(?![A-Za-z0-9_.-])")
        for target_id in known_ids
    }
    for source_node_id, text in sorted(body_texts.items()):
        ver = nodes[source_node_id]["version_or_rev"] or "0"
        already = explicit_targets[source_node_id]
        for target_id, pattern in patterns.items():
            if target_id == source_node_id or target_id in already:
                continue
            if pattern.search(text):
                edge = dict(
                    from_id=source_node_id,
                    from_ver=ver,
                    edge_type="depends_on",
                    to_id=target_id,
                    to_ver="*",
                    provenance="inferred:body_mention",
                    confidence_kind="candidate",
                    causal_proof=False,
                )
                edges.append({k: v for k, v in edge.items() if k != "causal_proof"})
                candidate_edges.append(edge)

    for cap_id, manifest in sorted(cap_manifests.items()):
        ref = manifest["source_ref"]
        candidate_target = ref.removeprefix("knowledge:")
        if candidate_target in known_ids and candidate_target != cap_id and candidate_target not in explicit_targets[cap_id]:
            edge = dict(
                from_id=cap_id,
                from_ver=manifest["version"],
                edge_type="derived_from",
                to_id=candidate_target,
                to_ver="*",
                provenance="inferred:source_ref_match",
                confidence_kind="candidate",
                causal_proof=False,
            )
            if not any(
                item["from_id"] == cap_id and item["to_id"] == candidate_target and item["confidence_kind"] == "candidate"
                for item in candidate_edges
            ):
                edges.append({k: v for k, v in edge.items() if k != "causal_proof"})
                candidate_edges.append(edge)

    return edges, candidate_edges


def _detect_cycles(explicit_edges: list[dict]) -> list[list[str]]:
    adjacency: dict[str, list[str]] = defaultdict(list)
    for edge in explicit_edges:
        if edge["edge_type"] == "contradicts":
            continue
        adjacency[edge["from_id"]].append(edge["to_id"])
    for key in adjacency:
        adjacency[key] = sorted(set(adjacency[key]))

    state: dict[str, int] = {}
    seen_cycles: set[tuple[str, ...]] = set()
    cycles: list[list[str]] = []

    for start in sorted(adjacency):
        if state.get(start, 0) != 0:
            continue
        stack: list[tuple[str, list[str], int]] = [(start, adjacency.get(start, []), 0)]
        path: list[str] = [start]
        on_stack: dict[str, int] = {start: 0}
        state[start] = 1
        while stack:
            node, neighbors, idx = stack[-1]
            if idx < len(neighbors):
                stack[-1] = (node, neighbors, idx + 1)
                nxt = neighbors[idx]
                nxt_state = state.get(nxt, 0)
                if nxt_state == 0:
                    state[nxt] = 1
                    on_stack[nxt] = len(path)
                    path.append(nxt)
                    stack.append((nxt, adjacency.get(nxt, []), 0))
                elif nxt_state == 1 and nxt in on_stack:
                    cycle = path[on_stack[nxt]:] + [nxt]
                    core = cycle[:-1]
                    min_idx = core.index(min(core))
                    canonical = tuple(core[min_idx:] + core[:min_idx] + [core[min_idx]])
                    if canonical not in seen_cycles:
                        seen_cycles.add(canonical)
                        cycles.append(list(canonical))
            else:
                stack.pop()
                path.pop()
                on_stack.pop(node, None)
                state[node] = 2
    return sorted(cycles)


def _detect_findings(
    nodes: dict[str, dict],
    explicit_edges: list[dict],
    base_findings: list[dict],
    as_of_date: date,
) -> list[dict]:
    findings = list(base_findings)
    in_existing = defaultdict(int)
    out_existing = defaultdict(int)
    as_of_iso = as_of_date.isoformat()

    for edge in explicit_edges:
        src, dst = edge["from_id"], edge["to_id"]
        target_node = nodes.get(dst)
        if edge["edge_type"] == "contradicts":
            findings.append(
                dict(
                    kind="conflict",
                    severity="high",
                    node_id=src,
                    target_id=dst,
                    message="存在显式 contradicts 冲突边，需人工复审",
                    details=dict(from_id=src, to_id=dst, provenance=edge["provenance"]),
                )
            )
            continue

        if target_node is None:
            is_optional = edge["provenance"] == "manifest.optional_dependencies"
            is_external_source = (
                nodes.get(src, {}).get("node_kind") == "source"
                and edge["provenance"] == "frontmatter.sources"
                and not dst.startswith("KB-")
            )
            if is_optional:
                kind = "optional_missing_ref"
                severity = "low"
                message = "可选依赖引用缺失"
            elif is_external_source:
                kind = "unresolved_external_source"
                severity = "low"
                message = "根来源节点外部引用尚未在本域登记（保留 unresolved）"
            else:
                kind = "missing_ref"
                severity = "high"
                message = "依赖或来源引用缺失"
            findings.append(
                dict(
                    kind=kind,
                    severity=severity,
                    node_id=src,
                    target_id=dst,
                    message=message,
                    details=dict(from_id=src, target_id=dst, expected_version=edge["to_ver"], provenance=edge["provenance"]),
                )
            )
            continue

        in_existing[dst] += 1
        out_existing[src] += 1

        if target_node.get("authority_state") in {"revoked", "deleted", "quarantined", "pending_index"}:
            findings.append(
                dict(
                    kind="revoked_dependency",
                    severity="critical",
                    node_id=src,
                    target_id=dst,
                    message="依赖节点已撤权、删除或隔离",
                    details=dict(from_id=src, target_id=dst, target_state=target_node["authority_state"]),
                )
            )
        elif target_node["status"] in {"deprecated", "archived"}:
            findings.append(
                dict(
                    kind="deprecated_dependency",
                    severity="high",
                    node_id=src,
                    target_id=dst,
                    message="依赖节点已弃用或归档",
                    details=dict(from_id=src, target_id=dst, target_status=target_node["status"]),
                )
            )

        if edge["to_ver"] != "*" and not target_node.get("duplicate") and target_node["version_or_rev"] != edge["to_ver"]:
            findings.append(
                dict(
                    kind="version_mismatch",
                    severity="high",
                    node_id=src,
                    target_id=dst,
                    message="引用版本与目标当前版本不一致",
                    details=dict(
                        from_id=src,
                        target_id=dst,
                        expected_version=edge["to_ver"],
                        actual_version=target_node["version_or_rev"],
                        provenance=edge["provenance"],
                    ),
                )
            )

    for node_id, node in sorted(nodes.items()):
        for ref in node.get("source_refs", []):
            target = nodes.get(ref["id"])
            if ref["state"] == "unresolved" and target is not None:
                findings.append(
                    dict(
                        kind="unresolved_source_now_registered",
                        severity="high",
                        node_id=node_id,
                        target_id=ref["id"],
                        message="原未登记引用现已存在，旧批准需重新审核",
                        details=dict(from_id=node_id, target_id=ref["id"]),
                    )
                )
            elif ref["state"] == "resolved" and target is not None and not target.get("duplicate"):
                if str(ref["revision"]) != target["version_or_rev"] or ref["sha256"] != target["content_sha256"]:
                    findings.append(
                        dict(
                            kind="version_mismatch",
                            severity="high",
                            node_id=node_id,
                            target_id=ref["id"],
                            message="已发布来源收据版本或摘要已变化",
                            details=dict(
                                from_id=node_id,
                                target_id=ref["id"],
                                expected_revision=ref["revision"],
                                actual_revision=target["version_or_rev"],
                            ),
                        )
                    )

        if node.get("review_after") and node.get("exists") and node["authority_state"] not in {"revoked", "deleted"} and node["status"] not in {"deprecated", "archived"}:
            if node["review_after"] < as_of_iso:
                findings.append(
                    dict(
                        kind="expired_review_date",
                        severity="medium",
                        node_id=node_id,
                        target_id=node_id,
                        message="知识已超过复核日期 review_after",
                        details=dict(review_after=node["review_after"], as_of=as_of_iso),
                    )
                )

        if (
            node["node_kind"] in {"wiki", "knowledge"}
            and node.get("exists")
            and node["authority_state"] not in {"revoked", "deleted"}
            and node["status"] not in {"deprecated", "archived"}
            and in_existing[node_id] == 0
            and out_existing[node_id] == 0
        ):
            findings.append(
                dict(
                    kind="orphan_knowledge",
                    severity="low",
                    node_id=node_id,
                    target_id=node_id,
                    message="知识节点缺少有效入边或已解析来源关联",
                    details=dict(node_kind=node["node_kind"]),
                )
            )

    for cycle in _detect_cycles(explicit_edges):
        findings.append(
            dict(
                kind="cycle",
                severity="critical",
                node_id=cycle[0],
                target_id=cycle[-1],
                message="检测到依赖关系循环",
                details=dict(cycle=cycle),
            )
        )

    return findings


def _compute_heat(runtime_root: Path, domain_id: str, as_of: datetime, observatory_store) -> tuple[dict[tuple[str, str], float], str]:
    store = observatory_store
    if store is not None:
        if getattr(store, "domain_id", None) != domain_id:
            raise KCEError("FORBIDDEN", "观测事件库不属于当前域")
    else:
        obs_path = checked_lineage_path(runtime_root, "observatory.sqlite3")
        if not obs_path.exists():
            return {}, "missing"
        try:
            store = EventStore(runtime_root, domain_id, create=False)
        except KCEError as error:
            if error.code == "FORBIDDEN":
                raise
            return {}, "unavailable"
    try:
        snapshot = HeatService(store, domain_id).snapshot(as_of)
    except KCEError as error:
        if error.code == "FORBIDDEN":
            raise
        return {}, "unavailable"
    return {key: val.heat for key, val in snapshot.items() if val.known}, "ok"


def _compute_baseline_changes(nodes: dict[str, dict], baseline: dict | None) -> list[dict]:
    if baseline is None:
        return []
    prev_nodes = baseline["nodes"]
    changes = []
    for node_id in sorted(set(prev_nodes) | set(nodes)):
        prev = prev_nodes.get(node_id)
        curr = nodes.get(node_id)
        if prev is None and curr is not None:
            changes.append(dict(id=node_id, node_kind=curr["node_kind"], change_type="added", old_version=None, new_version=curr["version_or_rev"]))
        elif prev is not None and curr is None:
            changes.append(dict(id=node_id, node_kind=prev["node_kind"], change_type="removed", old_version=prev["version_or_rev"], new_version=None))
        elif prev is not None and curr is not None:
            reasons = []
            if prev["version_or_rev"] != curr["version_or_rev"]:
                reasons.append("revision_changed")
            if prev["content_sha256"] != curr["content_sha256"]:
                reasons.append("hash_changed")
            if prev["status"] != curr["status"] or prev["authority_state"] != curr["authority_state"]:
                reasons.append("status_changed")
            if reasons:
                changes.append(
                    dict(
                        id=node_id,
                        node_kind=curr["node_kind"],
                        change_type=reasons[0],
                        change_reasons=reasons,
                        old_version=prev["version_or_rev"],
                        new_version=curr["version_or_rev"],
                    )
                )
    return changes


def _propagate_impacts(
    nodes: dict[str, dict],
    edges: list[dict],
    findings: list[dict],
    baseline_changes: list[dict],
    heat_map: dict[tuple[str, str], float],
) -> tuple[list[dict], list[dict]]:
    rev_explicit: dict[str, list[str]] = defaultdict(list)
    rev_candidate: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        if edge["edge_type"] == "contradicts":
            continue
        if edge["confidence_kind"] == "candidate":
            rev_candidate[edge["to_id"]].append(edge["from_id"])
        else:
            rev_explicit[edge["to_id"]].append(edge["from_id"])
    for mapping in (rev_explicit, rev_candidate):
        for key in mapping:
            mapping[key] = sorted(set(mapping[key]))

    def downstream_breadth(start_id: str) -> int:
        visited = set()
        queue = deque(rev_explicit.get(start_id, []))
        while queue:
            cur = queue.popleft()
            if cur in visited:
                continue
            visited.add(cur)
            queue.extend(rev_explicit.get(cur, []))
        return len(visited)

    seeds: list[tuple[str, str, str, int]] = []  # (seed_id, reason_code, risk_level, start_hop)
    for change in baseline_changes:
        if change["change_type"] != "added":
            seeds.append((change["id"], change["change_type"], "medium", 0))

    anomaly_reason_risk = {
        "revoked_dependency": "critical",
        "cycle": "critical",
        "authority_file_mismatch": "critical",
        "hash_mismatch": "critical",
        "version_mismatch": "high",
        "missing_ref": "high",
        "deprecated_dependency": "high",
        "conflict": "high",
        "duplicate_id": "high",
        "unresolved_source_now_registered": "high",
        "expired_review_date": "medium",
        "orphan_knowledge": "low",
    }
    for finding in findings:
        kind = finding["kind"]
        if kind not in anomaly_reason_risk:
            continue
        risk = anomaly_reason_risk[kind]
        if kind in {"missing_ref", "version_mismatch", "revoked_dependency", "deprecated_dependency", "unresolved_source_now_registered"}:
            seeds.append((finding["node_id"], kind, risk, 1))
        elif kind == "cycle":
            for member in finding["details"].get("cycle", []):
                seeds.append((member, "cycle", "critical", 1))
        elif kind == "conflict" and "to_id" in finding["details"]:
            seeds.append((finding["node_id"], "conflict", risk, 1))
            seeds.append((finding["details"]["to_id"], "conflict", risk, 1))
        else:
            seeds.append((finding["node_id"], kind, risk, 1))

    def record_impact(bucket, node_id, *, basis, causal_proof, hop, risk_level, reason_code, root_id):
        entry = bucket.setdefault(
            node_id,
            dict(
                id=node_id,
                node_kind=nodes[node_id]["node_kind"],
                asset_type=nodes[node_id]["asset_type"],
                version=nodes[node_id]["version_or_rev"],
                impact_basis=basis,
                causal_proof=causal_proof,
                min_hop=hop,
                risk_level=risk_level,
                reasons=set(),
                root_sources=set(),
            ),
        )
        entry["min_hop"] = min(entry["min_hop"], hop)
        if RISK_RANKS[risk_level] > RISK_RANKS[entry["risk_level"]]:
            entry["risk_level"] = risk_level
        entry["reasons"].add(reason_code)
        entry["root_sources"].add(root_id)

    explicit_info: dict[str, dict] = {}
    for seed_id, reason_code, risk_level, start_hop in seeds:
        queue = deque([(child, 1) for child in rev_explicit.get(seed_id, [])]) if start_hop == 0 else deque([(seed_id, 1)])
        visited = set()
        while queue:
            cur, hop = queue.popleft()
            if cur in visited or cur not in nodes:
                continue
            visited.add(cur)
            record_impact(
                explicit_info,
                cur,
                basis="explicit",
                causal_proof=True,
                hop=hop,
                risk_level=risk_level,
                reason_code=reason_code,
                root_id=seed_id,
            )
            for nxt in rev_explicit.get(cur, []):
                if nxt not in visited:
                    queue.append((nxt, hop + 1))

    candidate_starts = [
        (child, 1, reason_code, seed_id)
        for seed_id, reason_code, _, start_hop in seeds
        for child in rev_candidate.get(seed_id, [])
        if start_hop == 0 or seed_id in nodes
    ]
    for exp_id, exp_entry in explicit_info.items():
        for child in rev_candidate.get(exp_id, []):
            for reason in exp_entry["reasons"]:
                for root_id in exp_entry["root_sources"]:
                    candidate_starts.append((child, exp_entry["min_hop"] + 1, reason, root_id))

    candidate_info: dict[str, dict] = {}
    for start_id, start_hop, reason_code, root_id in candidate_starts:
        if start_id in explicit_info or start_id not in nodes:
            continue
        queue = deque([(start_id, start_hop)])
        visited = set()
        while queue:
            cur, hop = queue.popleft()
            if cur in visited or cur in explicit_info or cur not in nodes:
                continue
            visited.add(cur)
            record_impact(
                candidate_info,
                cur,
                basis="candidate",
                causal_proof=False,
                hop=hop,
                risk_level="low",
                reason_code="candidate_" + reason_code,
                root_id=root_id,
            )
            for nxt in rev_explicit.get(cur, []) + rev_candidate.get(cur, []):
                if nxt not in visited and nxt not in explicit_info:
                    queue.append((nxt, hop + 1))

    impacted_assets = []
    for entry in list(explicit_info.values()) + list(candidate_info.values()):
        node = nodes[entry["id"]]
        heat = heat_map.get((entry["id"], str(node["version_or_rev"])))
        breadth = downstream_breadth(entry["id"])
        impacted_assets.append(
            dict(
                id=entry["id"],
                node_kind=entry["node_kind"],
                asset_type=entry["asset_type"],
                version=entry["version"],
                impact_basis=entry["impact_basis"],
                causal_proof=entry["causal_proof"],
                min_hop=entry["min_hop"],
                risk_level=entry["risk_level"],
                heat=heat,
                impact_breadth=breadth,
                reasons=sorted(entry["reasons"]),
                root_sources=sorted(entry["root_sources"]),
            )
        )

    impacted_assets.sort(
        key=lambda item: (
            -RISK_RANKS[item["risk_level"]],
            -(item["heat"] if item["heat"] is not None else -1.0),
            -item["impact_breadth"],
            item["min_hop"],
            item["id"],
        )
    )

    recommendations = []
    action_by_reason = {
        "revoked_dependency": "reverify_or_quarantine_dependent",
        "cycle": "break_dependency_cycle",
        "authority_file_mismatch": "reconcile_authority_and_file",
        "hash_mismatch": "reverify_capability_hash",
        "version_mismatch": "review_and_update_pinned_revision",
        "missing_ref": "resolve_missing_reference",
        "deprecated_dependency": "migrate_deprecated_dependency",
        "conflict": "human_review_conflict",
        "duplicate_id": "deduplicate_asset_ids",
        "unresolved_source_now_registered": "reapprove_against_registered_source",
        "expired_review_date": "renew_review_after_evidence",
        "orphan_knowledge": "link_or_archive_orphan_knowledge",
        "revision_changed": "review_impacted_asset_draft",
        "hash_changed": "review_impacted_asset_draft",
        "status_changed": "review_impacted_asset_status",
    }
    for item in impacted_assets:
        primary_reason = item["reasons"][0]
        base_reason = primary_reason.removeprefix("candidate_")
        source_id = item["root_sources"][0] if item["root_sources"] else None
        source_ver = nodes[source_id]["version_or_rev"] if source_id and source_id in nodes else None
        recommendations.append(
            dict(
                target_id=item["id"],
                target_kind=item["node_kind"],
                target_version=item["version"],
                source_id=source_id,
                source_version=source_ver,
                reason_code=primary_reason,
                risk_level=item["risk_level"],
                impact_basis=item["impact_basis"],
                action=action_by_reason.get(base_reason, "manual_review_required"),
                requires_human_approval=True,
                auto_published=False,
            )
        )
    return impacted_assets, recommendations


def markdown_lineage_report(result: dict) -> str:
    """渲染无正文/无秘密的确定性 Lineage 周报 Markdown。"""
    lines = [
        f"# KCE 血缘与变更影响周报 ({result['schedule_bucket']})",
        "",
        f"- 域：`{result['domain_id']}`",
        f"- Job ID：`{result['job_id']}`",
        f"- 基准日期（UTC）：`{result['as_of']}`",
        f"- 输入指纹：`{result['input_hash']}`",
        f"- Git 模式：`{result['git_mode']}`",
        f"- 知识 Git HEAD：`{result['knowledge_git_head']}`",
        f"- 能力 Git HEAD：`{result['capability_git_head']}`",
        f"- 知识快照 SHA-256：`{result['knowledge_snapshot_sha256']}`",
        f"- 能力快照 SHA-256：`{result['capability_snapshot_sha256']}`",
        f"- 热度来源状态：`{result['heat_status']}`",
        "- 自动发布：`false`（仅产生人工复审建议，不自动修改或发布资产）",
        "",
        "## 来源与版本变化",
    ]
    if not result["changed_sources"]:
        lines.append("- 本周期无相对上一基线的来源版本变化。")
    else:
        for change in result["changed_sources"]:
            lines.append(
                f"- `{change['id']}` ({change['node_kind']}): `{change['change_type']}` "
                f"(`{change['old_version']}` -> `{change['new_version']}`)"
            )

    lines.extend(["", "## 受影响资产（按风险/热度/广度排序）"])
    if not result["impacted_assets"]:
        lines.append("- 无受影响资产。")
    else:
        for item in result["impacted_assets"]:
            heat_text = "未知" if item["heat"] is None else f"{item['heat']:.3f}"
            lines.append(
                f"- `{item['id']}` ({item['node_kind']} v`{item['version']}`) | 风险=`{item['risk_level']}` | "
                f"热度=`{heat_text}` | 广度=`{item['impact_breadth']}` | 依据=`{item['impact_basis']}` | "
                f"原因=`{','.join(item['reasons'])}` | 来源=`{','.join(item['root_sources'])}`"
            )

    lines.extend(["", "## 缺失、冲突与循环异常"])
    if not result["findings"]:
        lines.append("- 未检测到缺失、冲突或循环异常。")
    else:
        for finding in result["findings"]:
            lines.append(
                f"- [{finding['severity']}] `{finding['kind']}` on `{finding['node_id']}` -> `{finding['target_id']}`: "
                f"{finding['message']}"
            )

    lines.extend(["", "## 候选推断边（非因果证明）"])
    if not result["candidate_edges"]:
        lines.append("- 无候选推断边。")
    else:
        for edge in result["candidate_edges"]:
            lines.append(
                f"- `{edge['from_id']}` -> `{edge['to_id']}` (`{edge['edge_type']}`, provenance=`{edge['provenance']}`, "
                "confidence=`candidate`, causal_proof=`false`)"
            )

    lines.extend(["", "## 人工复审建议"])
    if not result["recommendations"]:
        lines.append("- 无待处理建议。")
    else:
        for rec in result["recommendations"]:
            lines.append(
                f"- `{rec['target_id']}` ({rec['target_kind']}): `{rec['action']}` | 原因=`{rec['reason_code']}` | "
                f"依据=`{rec['impact_basis']}` | 来源=`{rec['source_id']}@{rec['source_version']}`"
            )
    return "\n".join(lines) + "\n"


def _write_temp_report(report_path: Path, report_bytes: bytes) -> Path:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = report_path.with_name("." + report_path.name + "." + uuid4().hex + ".tmp")
    with open(temp_path, "wb") as handle:
        handle.write(report_bytes)
        handle.flush()
        os.fsync(handle.fileno())
    return temp_path


def _compute_input_hash(
    domain_id: str,
    schedule_bucket: str,
    as_of_date: date,
    knowledge_head: str | None,
    capability_head: str | None,
    knowledge_snapshot_sha256: str,
    capability_snapshot_sha256: str,
    baseline_job_id: str | None,
) -> str:
    payload = dict(
        domain_id=domain_id,
        schedule_bucket=schedule_bucket,
        as_of=as_of_date.isoformat(),
        knowledge_head=knowledge_head,
        capability_head=capability_head,
        knowledge_snapshot_sha256=knowledge_snapshot_sha256,
        capability_snapshot_sha256=capability_snapshot_sha256,
        baseline_job_id=baseline_job_id,
    )
    raw = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def run_weekly_lineage(
    knowledge_root: Path,
    capability_root: Path,
    runtime_root: Path,
    domain_id: str,
    *,
    schedule_bucket: str | None = None,
    as_of: datetime | None = None,
    require_git: bool = False,
    observatory_store=None,
) -> dict:
    """执行单域固定输入血缘周报与影响分析；同输入幂等，不自动发布。"""
    k_root, c_root, r_root = _validate_roots(knowledge_root, capability_root, runtime_root)
    as_of_dt, bucket = _parse_as_of_and_week(as_of, schedule_bucket)
    as_of_date = as_of_dt.date()

    report_rel = f"reports/lineage/{bucket}.md"
    report_path = checked_lineage_path(r_root, report_rel)
    k_head = _inspect_git_root(k_root, require_git=require_git)
    c_head = _inspect_git_root(c_root, require_git=require_git)

    knowledge_snap = _load_knowledge_snapshot(k_root, domain_id)
    capability_snap = _load_capability_snapshot(c_root)

    if knowledge_snap["authority"] is not None:
        if _authority_stamp(knowledge_snap["authority"]) != knowledge_snap["start_stamp"]:
            raise KCEError("CONFLICT", "血缘读取期间批准状态发生变化")

    store = LineageStore(r_root, domain_id, create=True)
    baseline = store.latest_completed_job("lineage_weekly")

    # 若当前与上一已完成运行完全同快照且同周期，先验证周期内输入哈希以实现零重复工作。
    candidate_baseline_id = None if baseline is None else baseline["job_id"]
    if baseline is not None and baseline["schedule_bucket"] == bucket:
        same_snapshot = (
            baseline["knowledge_snapshot_sha256"] == knowledge_snap["snapshot_sha256"]
            and baseline["capability_snapshot_sha256"] == capability_snap["snapshot_sha256"]
            and baseline["knowledge_head"] == k_head
            and baseline["capability_head"] == c_head
            and baseline["result"].get("as_of") == as_of_date.isoformat()
        )
        if same_snapshot:
            candidate_baseline_id = baseline["result"].get("baseline_job_id")

    input_hash = _compute_input_hash(
        domain_id,
        bucket,
        as_of_date,
        k_head,
        c_head,
        knowledge_snap["snapshot_sha256"],
        capability_snap["snapshot_sha256"],
        candidate_baseline_id,
    )

    existing = store.find_completed_job("lineage_weekly", input_hash, bucket)
    if existing is not None:
        if report_path.exists():
            if hashlib.sha256(report_path.read_bytes()).hexdigest() != existing["output_sha256"]:
                raise KCEError("CONFLICT", "已有血缘周报文件与记录摘要不一致；禁止静默覆盖")
        else:
            temp_path = _write_temp_report(report_path, markdown_lineage_report(existing["result"]).encode("utf-8"))
            os.replace(temp_path, report_path)
        reused = dict(existing["result"])
        reused["idempotent_reused"] = True
        reused["new_recommendations_count"] = 0
        reused["total_recommendations_count"] = existing["total_recommendations_count"]
        return reused

    nodes = dict(knowledge_snap["nodes"])
    base_findings = list(knowledge_snap["findings"]) + list(capability_snap["findings"])
    for cap_id, cap_node in capability_snap["nodes"].items():
        if cap_id in nodes:
            base_findings.append(
                dict(
                    kind="duplicate_id",
                    severity="high",
                    node_id=cap_id,
                    target_id=cap_id,
                    message="知识与能力节点 ID 发生跨层冲突",
                    details=dict(knowledge_path=nodes[cap_id]["relative_path"], capability_path=cap_node["relative_path"]),
                )
            )
        else:
            nodes[cap_id] = cap_node

    body_texts = dict(knowledge_snap["body_texts"]) | dict(capability_snap["body_texts"])
    edges, candidate_edges = _build_edges(nodes, capability_snap["manifests"], body_texts)
    explicit_edges = [edge for edge in edges if edge["confidence_kind"] == "explicit"]
    findings = _detect_findings(nodes, explicit_edges, base_findings, as_of_date)

    heat_map, heat_status = _compute_heat(r_root, domain_id, as_of_dt, observatory_store)
    baseline_changes = _compute_baseline_changes(nodes, baseline)
    git_diff = dict(
        knowledge=_git_diff_entries(k_root, None if baseline is None else baseline["knowledge_head"], k_head),
        capability=_git_diff_entries(c_root, None if baseline is None else baseline["capability_head"], c_head),
    )
    impacted_assets, recommendations = _propagate_impacts(nodes, edges, findings, baseline_changes, heat_map)

    if k_head and c_head:
        git_mode = "git-commit"
    elif k_head or c_head:
        git_mode = "mixed"
    else:
        git_mode = "content-snapshot-not-git-commit"

    job_id = "job-" + uuid4().hex
    started_at = as_of_dt.isoformat()
    result = dict(
        job_id=job_id,
        job_kind="lineage_weekly",
        domain_id=domain_id,
        schedule_bucket=bucket,
        as_of=as_of_date.isoformat(),
        status="completed",
        idempotent_reused=False,
        input_hash=input_hash,
        baseline_job_id=candidate_baseline_id,
        git_mode=git_mode,
        knowledge_git_head=k_head,
        capability_git_head=c_head,
        knowledge_snapshot_sha256=knowledge_snap["snapshot_sha256"],
        capability_snapshot_sha256=capability_snap["snapshot_sha256"],
        git_diff=git_diff,
        changed_sources=baseline_changes,
        impacted_assets=impacted_assets,
        findings=findings,
        candidate_edges=candidate_edges,
        recommendations=recommendations,
        new_recommendations_count=len(recommendations),
        total_recommendations_count=len(recommendations),
        heat_status=heat_status,
        auto_published=False,
        report_path=report_rel,
        report_sha256="",
    )
    report_bytes = markdown_lineage_report(result).encode("utf-8")
    report_sha = hashlib.sha256(report_bytes).hexdigest()
    result["report_sha256"] = report_sha

    # 写盘与提交前最后复核知识批准快照，防止与并发撤权竞争。
    if knowledge_snap["authority"] is not None:
        if _authority_stamp(knowledge_snap["authority"]) != knowledge_snap["start_stamp"]:
            raise KCEError("CONFLICT", "血缘分析期间批准状态发生变化")

    if report_path.exists():
        current_sha = hashlib.sha256(report_path.read_bytes()).hexdigest()
        if current_sha not in store.bucket_output_hashes(bucket):
            raise KCEError("CONFLICT", "已有血缘周报文件非本域受控输出；禁止覆盖")

    temp_path = _write_temp_report(report_path, report_bytes)

    def replace_report():
        os.replace(temp_path, report_path)

    try:
        persisted, reused, new_count, total_count = store.persist_completed_job(
            job_id=job_id,
            job_kind="lineage_weekly",
            schedule_bucket=bucket,
            input_hash=input_hash,
            knowledge_head=k_head,
            capability_head=c_head,
            knowledge_snapshot_sha256=knowledge_snap["snapshot_sha256"],
            capability_snapshot_sha256=capability_snap["snapshot_sha256"],
            started_at=started_at,
            finished_at=datetime.now(timezone.utc).isoformat(),
            output_ref=report_rel,
            output_sha256=report_sha,
            result=result,
            nodes=list(nodes.values()),
            edges=edges,
            recommendations=recommendations,
            before_commit=replace_report,
        )
    except Exception:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)
        raise

    if reused and temp_path.exists():
        temp_path.unlink(missing_ok=True)

    persisted["idempotent_reused"] = reused
    persisted["new_recommendations_count"] = new_count
    persisted["total_recommendations_count"] = total_count
    return persisted
