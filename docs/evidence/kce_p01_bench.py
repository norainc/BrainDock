"""KCE-P01 1,000 篇合成笔记 A/B 对照基准：旧词项覆盖 vs 派生 SQLite FTS5。"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "tests"))

from test_basic_memory import FileBackend, document  # noqa: E402
from test_foundation import note  # noqa: E402
from kce_core.derived_fts import DerivedFTSIndex  # noqa: E402
from kce_core.knowledge import KnowledgeAdapter, ReadGrant  # noqa: E402
from kce_core.router import KnowledgeRouter  # noqa: E402
from kce_core.wiki import WikiService  # noqa: E402


ANSWERABLE = [
    ("KB-P01-001", "数据库迁移规范", "数据库迁移必须使用独立 SQLite 迁移脚本并在 WAL 模式下校验版本。", "请问我之前定的数据库迁移规范是什么"),
    ("KB-P01-002", "加密备份原则", "所有离线备份必须使用独立密钥 AEAD 加密并执行恢复演练。", "离线备份加密要求怎么规定的"),
    ("KB-P01-003", "定时任务日志", "定时任务必须落盘独立日志文件，禁止静默失败或吞掉异常。", "定时任务失败日志怎么处理的"),
    ("KB-P01-004", "剪藏原文不动", "剪藏文件夹里的原始摘录永远不要直接移动或改写，保持只读存档。", "剪藏原文能不能直接移动到归档目录"),
    ("KB-P01-005", "依赖版本锁定", "第三方能力包必须通过 APM 锁定精确版本与 SHA256 哈希后才可分发。", "第三方包分发前版本锁定怎么做"),
    ("KB-P01-006", "撤权即时失效", "知识撤回或删除后必须同步递增 access_epoch，确保在途缓存立即失效。", "知识撤回之后缓存怎么保证即时失效"),
    ("KB-P01-007", "草稿审核边界", "Agent 只能写入 inbox 草稿，绝不允许直接覆写已批准的正式规则页。", "Agent 能不能直接修改正式规则页"),
    ("KB-P01-008", "日志脱敏红线", "观测日志严禁记录完整查询原文、正文内容、密钥或业务代码片段。", "观测日志里能不能打印查询原文"),
    ("KB-P01-009", "冷知识探索槽", "排序结果必须保留至少一个纯相关性探索槽，防止热门笔记挤压冷知识。", "怎么防止热门笔记把冷知识挤出排序"),
    ("KB-P01-010", "语义模型门禁", "默认采用纯本地确定性检索，未获域策略授权禁止静默调用云端模型。", "默认检索会不会悄悄调用云端模型"),
    ("KB-P01-011", "缓存雪崩降级", "缓存雪崩时优先返回已审静态降级视图并开启限流保护，禁止穿透打挂主库。", "遇到缓存雪崩应该怎么降级处理"),
    ("KB-P01-012", "发布回滚锚点", "每次能力发布前必须记录已验锁文件锚点，失败时自动恢复到上一个基线。", "能力发布失败怎么回滚到上一个版本"),
    ("KB-P01-013", "双语分词策略", "中文检索使用连续双字 bigram 搭配词性像词度过滤，避免引入重型分词库。", "中文检索不用外部分词库怎么做切分"),
    ("KB-P01-014", "端口冲突排查", "本地调试服务若报端口占用，先查监听进程再换高位端口，不强制杀系统进程。", "本地服务遇到端口占用怎么排查"),
    ("KB-P01-015", "周报幂等补跑", "周治理脚本必须按周期与输入哈希幂等运行，重复补跑不得产生重复建议。", "周报脚本重复补跑会不会产生重复建议"),
    ("KB-P01-016", "过期核证机制", "超过 review_after 日期的旧知识默认不直接注入，须提示调用方显式核证证据。", "超过复核日期的旧知识会怎么处理"),
    ("KB-P01-017", "符号链接拒绝", "知识根目录内所有路径解析必须拒绝符号链接与目录穿越，防止越界读取。", "知识目录里放符号链接允许读取吗"),
    ("KB-P01-018", "冲突保留双方", "多设备 Git 同步出现文本冲突时必须保留双方引用，禁止自动覆盖丢弃改动。", "多设备同步冲突时怎么避免丢数据"),
    ("KB-P01-019", "只读钩子原则", "会话提示钩子只能走受控只读网关注入极短摘要，严禁赋予任何文件写权限。", "会话提示钩子可以带写权限吗"),
    ("KB-P01-020", "工作状态边界", "进行中的任务状态由外部 AWR 管理，KCE 仅保存不敏感引用，不复制任务引擎。", "任务进度状态应该存在 KCE 里还是 AWR"),
]

UNANSWERABLE = [
    "咖啡机定时除垢怎么操作",
    "kubernetes 定时日志采集配置",
    "特斯拉充电桩安装规范是什么",
    "docker compose 网络桥接怎么配",
    "房贷利率重定价日怎么选",
    "graphql 联邦网关缓存策略",
    "微波炉解冻牛肉需要几分钟",
    "terraform 状态锁冲突怎么解决",
    "羽毛球拍拉线磅数建议多少",
    "prometheus 告警静默规则怎么写",
]


class SyntheticAuthority:
    """轻量合成批准权威（用于 1k 笔记离线性能与排序对照，不修改真实部署）。"""

    def __init__(self, root: Path, domain_id: str = "personal"):
        self.root = root.resolve()
        self.domain_id = domain_id
        self._records: dict[str, dict] = {}
        self._grants: dict[str, ReadGrant] = {}
        self._epoch = 1

    def register(self, asset_id: str, relative: str, raw: bytes) -> None:
        sha = hashlib.sha256(raw).hexdigest()
        self._records[asset_id] = dict(id=asset_id, relative=relative, revision=1,
                                       checksum=sha, state="active", access_epoch=self._epoch)
        self._grants[asset_id] = ReadGrant(
            domain_id=self.domain_id, id=asset_id, relative=relative,
            revision=1, sha256=sha, access_epoch=self._epoch, reviewer_id="os-synthetic",
        )

    def lookup(self, identifier: str) -> ReadGrant:
        return self._grants[identifier]

    def _state(self) -> dict:
        return dict(domain_id=self.domain_id, access_epoch=self._epoch, records=self._records)

    def commit_stamp(self):
        return (str(self.root), "policy-synthetic", f"state-{len(self._records)}-{self._epoch}")


async def run_benchmark() -> dict:
    with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as tmp:
        root = Path(tmp)
        (root / "wiki").mkdir()
        authority = SyntheticAuthority(root, "personal")
        backend = FileBackend(root)
        all_paths: list[str] = []

        # 1. 写入 20 篇目标规则页
        for asset_id, title, quick, _q in ANSWERABLE:
            rel = f"wiki/{asset_id.lower()}.md"
            body = f"## Quick Knowledge\n{quick}\n\n## Detailed Wiki\n{title}详细说明与执行检查项。\n"
            raw = document(note() | {"id": asset_id, "domain": "personal", "title": title, "status": "reviewed",
                                     "confidence": "validated", "review_after": "2027-12-31", "embed": False}, body).encode("utf-8")
            (root / rel).write_bytes(raw)
            authority.register(asset_id, rel, raw)
            all_paths.append(rel)

        # 2. 写入 980 篇合成背景/干扰笔记（含零散单字干扰，总计 1,000 篇）
        topics = ["巡检", "日报", "归档", "清单", "笔记", "模板", "复盘", "草图", "周会", "杂项"]
        for i in range(980):
            asset_id = f"KB-BG-{i + 1:04d}"
            rel = f"wiki/bg_{i + 1:04d}.md"
            topic = topics[i % len(topics)]
            body = (f"## Quick Knowledge\n第 {i + 1} 号{topic}记录：统计数量并据实整理常规事项，保持目录整洁。\n"
                    f"## Detailed Wiki\n常规背景材料编号 {i + 1}，用于测试大规模索引检索性能与抗干扰能力。\n")
            raw = document(note() | {"id": asset_id, "domain": "personal", "title": f"背景{topic}{i + 1}", "status": "reviewed",
                                     "confidence": "supported", "review_after": "2027-12-31", "embed": False}, body).encode("utf-8")
            (root / rel).write_bytes(raw)
            authority.register(asset_id, rel, raw)
            all_paths.append(rel)

        # 旧基线模拟：BM Top 30 固定窗口（取前 30 个包含任一查询字符的文档，模拟受限窗口）
        docs_text = {rel: (root / rel).read_text(encoding="utf-8") for rel in all_paths}

        async def baseline_search(query: str):
            chars = [c for c in query if not c.isspace()]
            matched = [rel for rel, txt in docs_text.items() if any(c in txt for c in chars)]
            return dict(paths=matched[:30], has_more=len(matched) > 30)

        backend.search = baseline_search
        adapter = KnowledgeAdapter(root, "personal", backend, authority.lookup)
        wiki = WikiService(adapter)
        clock = lambda: datetime(2026, 12, 19, tzinfo=timezone.utc)

        old_router = KnowledgeRouter(wiki, clock=clock)
        db_dir = Path(tmp) / "_fts_cache"
        fts = DerivedFTSIndex(db_dir / "bench_fts.sqlite3", "personal", auto_sync=True)
        t_sync0 = time.perf_counter()
        sync_info = fts.sync(authority)
        sync_ms = round((time.perf_counter() - t_sync0) * 1000, 2)
        new_router = KnowledgeRouter(wiki, clock=clock, derived_fts=fts, authority=authority)

        async def eval_router(router: KnowledgeRouter):
            top1 = recall5 = 0
            refused = false_cite = 0
            latencies_ms: list[float] = []
            for target_id, _t, _qtext, query in ANSWERABLE:
                t0 = time.perf_counter()
                res = await router.search(query, top_k=5)
                latencies_ms.append((time.perf_counter() - t0) * 1000)
                ids = [h["id"] for h in res["hits"]]
                if ids and ids[0] == target_id:
                    top1 += 1
                if target_id in ids:
                    recall5 += 1
            for query in UNANSWERABLE:
                t0 = time.perf_counter()
                res = await router.search(query, top_k=5)
                latencies_ms.append((time.perf_counter() - t0) * 1000)
                if not res["hits"]:
                    refused += 1
                else:
                    false_cite += 1
            latencies_ms.sort()
            p50 = round(statistics.median(latencies_ms), 2)
            p95 = round(latencies_ms[int(len(latencies_ms) * 0.95) - 1], 2)
            return dict(
                answerable_total=len(ANSWERABLE),
                top1=top1,
                recall5=recall5,
                unanswerable_total=len(UNANSWERABLE),
                honest_refusal=refused,
                false_citation=false_cite,
                p50_ms=p50,
                p95_ms=p95,
            )

        baseline_res = await eval_router(old_router)
        derived_res = await eval_router(new_router)
        return dict(
            notes_total=len(all_paths),
            fts_initial_sync_ms=sync_ms,
            sync_info=sync_info,
            baseline_lexical_window30=baseline_res,
            derived_fts5=derived_res,
        )


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run_benchmark()), ensure_ascii=False, indent=2))
