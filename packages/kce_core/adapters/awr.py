"""KCE-017：可选只读 AWR 公开 CLI 适配；仅读取 opaque work_ref，不复制任务状态，不可用时安全降级。"""
import json
from pathlib import Path
import re
import subprocess

from ..errors import KCEError

WORK_REF_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")


class AWRAdapter:
    """只读 AWR 适配：仅通过已验证公开 CLI 获取 opaque work_ref，禁止读取 AWR 内部库或复制任务状态。"""

    def __init__(self, *, domain_id: str, workspace_root: Path | None = None, cli_runner=None, timeout_seconds: int = 5):
        if not isinstance(domain_id, str) or not domain_id.strip():
            raise KCEError("INVALID_ARGUMENT", "domain_id 无效")
        self.domain_id = domain_id
        self.workspace_root = Path(workspace_root) if workspace_root is not None else None
        self._cli_runner = cli_runner
        self._timeout = max(1, min(int(timeout_seconds), 30))

    def _default_run(self, args: list[str]) -> str:
        res = subprocess.run(
            ["awr", *args],
            cwd=str(self.workspace_root) if self.workspace_root is not None else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=self._timeout,
            stdin=subprocess.DEVNULL,
        )
        if res.returncode != 0:
            raise OSError(f"awr exit {res.returncode}")
        return res.stdout

    def read_opaque_work_ref(self) -> dict:
        runner = self._cli_runner or self._default_run
        try:
            raw = runner(["status", "--json"])
            payload = json.loads(raw)
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            return dict(awr_status="unavailable", work_ref=None, work_state="not_managed_by_kce")

        if not isinstance(payload, dict):
            return dict(awr_status="unavailable", work_ref=None, work_state="not_managed_by_kce")

        reported_domain = payload.get("domain_id")
        if reported_domain is not None and reported_domain != self.domain_id:
            raise KCEError("FORBIDDEN", "AWR work_ref 属于不同所有权域，拒绝关联")

        work_ref = payload.get("active_work_id") or payload.get("work_ref")
        if work_ref is None:
            return dict(awr_status="available", work_ref=None, work_state="not_managed_by_kce")
        if not isinstance(work_ref, str) or not WORK_REF_PATTERN.fullmatch(work_ref):
            raise KCEError("INVALID_ARGUMENT", "AWR work_ref 格式无效")
        return dict(awr_status="available", work_ref=work_ref, work_state="not_managed_by_kce")
