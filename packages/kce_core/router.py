"""单域 BM 候选的受控排序；无正文索引、模型调用或跨域 fallback。"""
from datetime import datetime, timezone
import re
from uuid import uuid4

from .errors import KCEError
from .knowledge import parse_note, safe_note_path, read_note_bytes


def terms(value):
    return set(re.findall(r"[a-z0-9_]+|[\u3400-\u9fff]", value.casefold()))


class KnowledgeRouter:
    def __init__(self, wiki, *, heat=None, collector=None, clock=None, derived_fts=None, semantic_index=None, authority=None, governance_mode="strict"):
        self.wiki, self.adapter = wiki, wiki.adapter
        self.heat, self.collector = heat, collector
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.derived_fts = derived_fts
        self.semantic_index = semantic_index
        if governance_mode not in ("strict", "draft_visible"):
            raise KCEError("INVALID_ARGUMENT", "个人治理模式必须为 strict 或 draft_visible")
        self.governance_mode = governance_mode
        if authority is None:
            owner = getattr(self.adapter.grant_lookup, "__self__", None)
            if owner is not None and hasattr(owner, "commit_stamp") and hasattr(owner, "_state"):
                authority = owner
        self._authority = authority
        if heat is not None and heat.domain_id != self.adapter.domain_id:
            raise KCEError("FORBIDDEN", "热度配置不属于当前域")
        if derived_fts is not None and derived_fts.domain_id != self.adapter.domain_id:
            raise KCEError("FORBIDDEN", "派生索引不属于当前域")
        if semantic_index is not None and semantic_index.domain_id != self.adapter.domain_id:
            raise KCEError("FORBIDDEN", "派生语义索引不属于当前域")

    def _event(self, kind, request, degraded, *, hit=None, code="ok"):
        if self.collector is None:
            if "events_missing" not in degraded:
                degraded.append("events_missing")
            return
        event = dict(event_id="evt-" + uuid4().hex, request_id=request,
            domain=self.adapter.domain_id, harness="kce", event_type="knowledge." + kind,
            asset_kind="knowledge", occurred_at=self.clock().isoformat(), evidence_kind="observed",
            result_code=code, asset_id=hit["id"] if hit else None,
            revision=str(hit["revision"]) if hit else None)
        try:
            if not self.collector.try_record(event):
                raise ValueError()
        except Exception:
            if "events_unavailable" not in degraded:
                degraded.append("events_unavailable")

    async def read(self, identifier, **options):
        return await self.wiki.read(identifier, **options)

    async def search(self, query, *, top_k=5, budget_tokens=1500):
        if (not isinstance(query, str) or not query.strip() or len(query) > 1024
                or type(top_k) is not int or not 1 <= top_k <= 5
                or type(budget_tokens) is not int or not 1 <= budget_tokens <= 16000):
            raise KCEError("INVALID_ARGUMENT", "Router 查询或预算无效")
        query_terms = terms(query)
        if not query_terms:
            raise KCEError("INVALID_ARGUMENT", "Router 查询缺少可检索词项")
        request, degraded = "req-" + uuid4().hex, []
        self._event("searched", request, degraded)
        fts_scores = None
        fts_kinds = {}
        fts_associated = []
        fts_reference_only = False
        semantic_used = False
        if self.derived_fts is not None:
            fts_result = self.derived_fts.search(query, authority=self._authority, limit=30)
            if fts_result["refused"]:
                sem_rescue = None
                signals = fts_result.get("signals") or {}
                # 硬拒答（库外生字 / 库外拉丁词 / 仅参考剪藏 / 空库）绝不被语义向量绕过
                hard_refusal = (
                    fts_result["refusal_reason"] in ("alien_chars", "reference_only", "empty_index", "no_terms")
                    or int(signals.get("alien_chars", 0)) > 0
                    or int(signals.get("absent_latin", 0)) > 0
                )
                if self.semantic_index is not None and not hard_refusal:
                    try:
                        sem_res = self.semantic_index.search(
                            query, authority=self._authority, limit=15, min_score=0.35
                        )
                        if sem_res["paths"]:
                            sem_rescue = sem_res
                    except KCEError as error:
                        if error.code == "FORBIDDEN":
                            raise
                        degraded.append("semantic_unavailable")
                    except Exception:
                        degraded.append("semantic_unavailable")
                if sem_rescue is None:
                    self._event("missed", request, degraded, code="unknown")
                    refused_resp = dict(hits=[], partial=False, reason="no_match",
                        refusal_reason=fts_result["refusal_reason"],
                        reference_only=bool(fts_result.get("reference_only")),
                        request_id=request, degraded=degraded,
                        budget_method="utf8_bytes_upper_bound", budget_scope="content", tokens_estimate=0)
                    if self.governance_mode == "draft_visible":
                        from .personal_governance import search_unreviewed_drafts
                        refused_resp["draft_hints"] = search_unreviewed_drafts(self.adapter.root, query)
                    return refused_resp
                semantic_used = True
                candidates = dict(paths=list(sem_rescue["paths"][:30]), has_more=bool(sem_rescue["has_more"]))
                fts_scores = {rel: round(0.85 * sc, 6) for rel, sc in sem_rescue["scores"].items()}
                fts_kinds = {rel: "knowledge" for rel in sem_rescue["paths"]}
                fts_associated = []
                fts_reference_only = False
            else:
                merged_paths = list(fts_result["paths"])
                merged_scores = dict(fts_result["scores"])
                has_more = bool(fts_result["has_more"])
                if self.semantic_index is not None:
                    try:
                        sem_res = self.semantic_index.search(
                            query, authority=self._authority, limit=15, min_score=0.25
                        )
                        if sem_res["paths"]:
                            semantic_used = True
                            sem_scores = sem_res["scores"]
                            for rel in list(merged_scores):
                                if rel in sem_scores:
                                    merged_scores[rel] = round(
                                        min(1.0, 0.70 * merged_scores[rel] + 0.30 * sem_scores[rel]), 6
                                    )
                            for rel in sem_res["paths"]:
                                if rel not in merged_scores and len(merged_paths) < 30:
                                    merged_paths.append(rel)
                                    merged_scores[rel] = round(0.85 * sem_scores[rel], 6)
                            has_more = has_more or bool(sem_res["has_more"])
                    except KCEError as error:
                        if error.code == "FORBIDDEN":
                            raise
                        degraded.append("semantic_unavailable")
                    except Exception:
                        degraded.append("semantic_unavailable")
                candidates = dict(paths=merged_paths[:30], has_more=has_more)
                fts_scores = merged_scores
                fts_kinds = fts_result.get("kinds") or {}
                fts_associated = list(fts_result.get("associated") or [])
                fts_reference_only = bool(fts_result.get("reference_only"))
        else:
            # search 始终在固定 BM project 全量索引运行；热度不能缩小候选集合。
            candidates = await self.adapter.backend.search(query)
        if (not isinstance(candidates, dict) or not isinstance(candidates.get("paths"), list)
                or len(candidates["paths"]) > 30 or type(candidates.get("has_more")) is not bool):
            raise KCEError("UNAVAILABLE", "BM 候选契约无效")
        partial = candidates["has_more"]
        heat_values = {}
        if self.heat is not None:
            try:
                heat_values = self.heat.snapshot(as_of=self.clock())
            except KCEError as error:
                if error.code == "FORBIDDEN":
                    raise
                degraded.append("heat_unavailable")
            except Exception:
                degraded.append("heat_unavailable")
        else:
            degraded.append("heat_missing")
        ranked, seen, skipped = [], set(), set()
        now = self.clock().date().isoformat()
        for relative in candidates["paths"]:
            try:
                path = safe_note_path(self.adapter.root, relative)
                if not path.is_file():
                    partial = True
                    skipped.add("stale_index")
                    continue
                metadata, _ = parse_note(read_note_bytes(path, self.adapter.limit).decode("utf-8"))
                identifier = metadata["id"]
                if identifier in seen:
                    continue
                grant = self.adapter._grant(identifier)
                if grant.relative != path.relative_to(self.adapter.root).as_posix():
                    raise KCEError("FORBIDDEN", "候选路径与批准不同")
                snapshot, projection = await self.adapter.read_with_projection(identifier, record_event=False)
                seen.add(identifier)
                metadata, body = parse_note(snapshot["content"])
                if fts_scores is not None:
                    relevance = fts_scores.get(relative, 0.0)
                    if relevance <= 0.0:
                        continue
                else:
                    candidate_terms = set(projection["terms"]) if projection is not None else terms(metadata["title"] + " " + body)
                    relevance = len(query_terms & candidate_terms) / len(query_terms)
                    if relevance < 0.5:
                        continue
                if metadata.get("review_after", "9999-12-31") < now:
                    skipped.add("evidence_required")
                    continue
                heat_value = heat_values.get((identifier, str(snapshot["revision"])))
                heat = heat_value.heat if heat_value is not None and heat_value.known else None
                quality = {"unverified": 0, "supported": 0.5, "validated": 1}[metadata["confidence"]]
                # 显式词项覆盖为首排序键；heat 不可覆盖最低相关性或更相关冷知识。
                score = 0.70 * relevance + 0.15 * quality + 0.10 * (heat or 0)
                ranked.append((relevance, score, identifier, snapshot, heat,
                    (snapshot, snapshot["content"], metadata, body),
                    (snapshot, snapshot["content"], projection), relative))
            except KCEError as error:
                if error.code == "UNAVAILABLE":
                    raise  # 批准不可用绝不能被解释成无答案。
                if error.code == "FORBIDDEN":
                    continue
                partial = True
                skipped.add("stale_index" if error.code == "STALE_INDEX" else "candidate_invalid")
            except (KeyError, TypeError, ValueError):
                partial = True
                skipped.add("candidate_invalid")
        ranked.sort(key=lambda row: (-row[0], -row[1], row[2]))
        # 至少一个槽由纯相关性选择，不受 heat 影响；仍从全库 BM 候选取。
        if ranked:
            explore = min(ranked, key=lambda row: (-row[0], row[2]))
            if explore not in ranked[:top_k]:
                ranked.insert(top_k - 1, ranked.pop(ranked.index(explore)))
        selected, snapshots, used = [], [], 0
        for relevance, score, identifier, snapshot, heat, parsed, projection, relative in ranked:
            if len(selected) >= top_k:
                break
            try:
                if used == budget_tokens:
                    partial = True
                    skipped.add("budget_exceeded")
                    break
                hit = self.wiki._project(snapshot, max_tokens=budget_tokens - used,
                                         _parsed=parsed, _projection=projection)
                # 投影仅来自本请求已完整核验的候选，末尾批准复查不能省略。
                if (hit["checksum"], hit["access_epoch"]) != (snapshot["checksum"], snapshot["access_epoch"]):
                    raise KCEError("STALE_INDEX", "排序期间版本变化")
                score_method = (
                    "hybrid_fts5_semantic_with_quality_heat_not_confidence"
                    if semantic_used
                    else (
                        "derived_fts5_bm25_with_quality_heat_not_confidence"
                        if fts_scores is not None
                        else "lexical_coverage_then_quality_heat_not_confidence"
                    )
                )
                extra = dict(score=score, relevance=relevance, heat=heat, score_method=score_method)
                if fts_scores is not None:
                    extra["source_kind"] = fts_kinds.get(relative, "knowledge")
                selected.append(hit | extra)
                snapshots.append(snapshot)
                used += hit["tokens_estimate"]
            except KCEError as error:
                if error.code == "UNAVAILABLE":
                    raise
                partial = True
                skipped.add("budget_exceeded" if error.code == "BUDGET_EXCEEDED" else "stale_index")
                if used == budget_tokens:
                    break
        # 后续候选 await/观测期间可能撤回早期 hit；任何派生出口最后再查整批。
        for hit in selected:
            # 本地观测无法与撤权和调用方收包原子提交；只记录准备返回的尝试。
            # unknown 不代表已经交付、应用或成功；最后权限复核不能省略。
            self._event("retrieved", request, degraded, hit=hit, code="unknown")
        final = []
        for hit, snapshot in zip(selected, snapshots):
            try:
                self.adapter.revalidate(snapshot)
                final.append(hit)
            except KCEError as error:
                if error.code == "UNAVAILABLE":
                    raise
                partial = True
                skipped.add("stale_index")
        reason = None if final else next((code for code in ("budget_exceeded", "evidence_required", "stale_index", "candidate_invalid") if code in skipped), "no_match")
        if not final:
            self._event("missed", request, degraded, code="unknown")
        response = dict(hits=final, partial=partial, reason=reason, request_id=request, degraded=degraded,
            budget_method="utf8_bytes_upper_bound", budget_scope="content", tokens_estimate=sum(h["tokens_estimate"] for h in final))
        if fts_scores is not None:
            response["reference_only"] = fts_reference_only
            final_ids = {h["id"] for h in final}
            verified_assoc = []
            if final and fts_associated:
                for item in fts_associated:
                    if item["id"] in final_ids:
                        continue
                    try:
                        grant = self.adapter._grant(item["id"])
                        if grant.relative == item["relative"]:
                            verified_assoc.append(item)
                    except KCEError as error:
                        if error.code == "UNAVAILABLE":
                            raise
            response["associated"] = verified_assoc
        if self.governance_mode == "draft_visible":
            from .personal_governance import search_unreviewed_drafts
            response["draft_hints"] = search_unreviewed_drafts(self.adapter.root, query)
        return response
