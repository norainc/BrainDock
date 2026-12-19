"""受信 reviewer 的固定 BM 1.0.0 CLI；不接受可执行文件或脚本参数。"""
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import subprocess
import sys

from ..errors import KCEError
from .search import search_paths, validate_query
from .._compat import is_junction


class BasicMemoryCLI:
    def __init__(self, vault: Path, runtime: Path, *, index_timeout_seconds=90):
        if type(index_timeout_seconds) is not int or not 1 <= index_timeout_seconds <= 900:
            raise KCEError("INVALID_ARGUMENT", "受信索引超时必须为1至900秒整数")
        self.vault, self.runtime = Path(vault), Path(runtime)
        self.index_timeout_seconds = index_timeout_seconds

    def _command(self):
        profile = self.runtime.absolute() / "profile-v1"
        home = profile / "home"
        for component in (home, *home.parents):
            if component.is_symlink() or is_junction(component):
                raise KCEError("FORBIDDEN", "BM 独立配置路径不允许链接")
        try:
            home.mkdir(parents=True, exist_ok=True)
        except OSError:
            raise KCEError("UNAVAILABLE", "BM 独立配置目录不可用") from None
        environment = {key: value for key, value in os.environ.items() if key.upper() in {
            "PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA"}}
        environment.update(BASIC_MEMORY_HOME=str(self.vault), BASIC_MEMORY_CONFIG_DIR=str(profile),
            BASIC_MEMORY_AUTO_UPDATE="false", BASIC_MEMORY_DEFAULT_SEARCH_TYPE="text",
            BASIC_MEMORY_LOGFIRE_ENABLED="false", BASIC_MEMORY_LOGFIRE_SEND_TO_LOGFIRE="false",
            FASTMCP_SHOW_SERVER_BANNER="false", FASTMCP_CHECK_FOR_UPDATES="off", PYTHONUTF8="1",
            PYTHONDONTWRITEBYTECODE="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", DO_NOT_TRACK="1",
            HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "appdata"), LOCALAPPDATA=str(home / "localappdata"),
            XDG_CACHE_HOME=str(profile / "cache"), NO_COLOR="1")
        launcher = ("import importlib.metadata as metadata,runpy,sys\n"
                "try: installed=metadata.version('basic-memory')\n"
                "except metadata.PackageNotFoundError: sys.exit(78)\n"
                "if installed!='1.0.0': sys.exit(79)\n"
                "import os\nfrom pathlib import Path\n"
                "from basic_memory.ignore_utils import DEFAULT_IGNORE_PATTERNS\n"
                "policy=Path(os.environ['BASIC_MEMORY_CONFIG_DIR'])/'.bmignore'\n"
                "expected=('\\n'.join(sorted(DEFAULT_IGNORE_PATTERNS|{'.knowledge/','inbox/'}))+'\\n').encode('utf-8')\n"
                "if policy.is_symlink() or (policy.exists() and policy.read_bytes()!=expected): sys.exit(80)\n"
                "if not policy.exists(): policy.write_bytes(expected)\n"
                "runpy.run_module('basic_memory.cli.main',run_name='__main__')")
        return [sys.executable, "-I", "-X", "utf8", "-c", launcher], environment, home

    def _run(self, *arguments, input_text=None, timeout_seconds=90):
        command, environment, home = self._command()
        try:
            result = subprocess.run([*command, *arguments],
                env=environment, cwd=home, input=input_text,
                stdin=subprocess.DEVNULL if input_text is None else None, capture_output=True, encoding="utf-8", timeout=timeout_seconds)
            if result.returncode == 79:
                raise KCEError("UNSUPPORTED", "隔离环境只允许已验证 BM 1.0.0")
            if result.returncode == 78:
                raise KCEError("UNAVAILABLE", "隔离解释器未安装已验证 Basic Memory")
            if result.returncode == 80:
                raise KCEError("UNSUPPORTED", "BM reviewer 忽略策略漂移，禁止自动覆盖")
            if result.returncode:
                raise KCEError("UNAVAILABLE", "BM 公开命令失败；未确认操作完成")
            return result.stdout
        except (OSError, UnicodeError, subprocess.TimeoutExpired):
            raise KCEError("UNAVAILABLE", "BM 公开命令不可用；不自动重试写入") from None

    @asynccontextmanager
    async def connect(self):
        """受信单域stdio会话；复用启动约束，退出关闭，不重试未知写入。"""
        import logging
        from importlib.metadata import version
        if version("mcp") != "2.3.0":
            raise KCEError("UNSUPPORTED", "仅认证固定 MCP SDK 2.3.0")
        from mcp import Client, StdioServerParameters, stdio_client
        from mcp.client.stdio import DEFAULT_INHERITED_ENV_VARS
        from .basic_memory import BasicMemoryMCP
        command, environment, home = self._command()
        # SDK会合并默认宿主变量；显式空值覆盖未获准项，不能继承宿主身份/目录。
        environment = {key: "" for key in DEFAULT_INHERITED_ENV_VARS} | environment
        logging.getLogger("mcp").setLevel(logging.CRITICAL)
        try:
            parameters = StdioServerParameters(command=command[0], args=[*command[1:], "mcp", "--project", "main"],
                env=environment, cwd=str(home))
            # 第三方stderr可能含正文/路径；不继承外层协议日志，不缓存模型可见结果。
            with open(os.devnull, "w", encoding="utf-8") as diagnostics:
                async with Client(stdio_client(parameters, errlog=diagnostics), mode="legacy",
                                  read_timeout_seconds=90, cache=None) as session:
                    yield BasicMemoryMCP(session, project="main", timeout=90)
        except KCEError:
            raise
        except Exception:
            raise KCEError("UNAVAILABLE", "BM 会话不可用；不自动重试写入") from None

    def normalize(self, candidate_vault: Path):
        BasicMemoryCLI(candidate_vault, self.runtime / "candidate-state" / candidate_vault.parent.name)._run(
            "project", "index", "main", timeout_seconds=self.index_timeout_seconds)

    async def index(self):
        await asyncio.to_thread(self._run, "project", "index", "main", timeout_seconds=self.index_timeout_seconds)

    async def read(self, relative: str) -> dict:
        output = await asyncio.to_thread(self._run, "tool", "read", relative, "--json", "--local")
        try:
            value = json.loads(output)
            if not isinstance(value, dict) or not isinstance(value.get("content"), str) or not isinstance(value.get("checksum"), str):
                raise ValueError()
            return {"content": value["content"], "checksum": value["checksum"]}
        except (ValueError, TypeError):
            raise KCEError("UNAVAILABLE", "BM 公开读取响应不完整") from None

    async def create(self, relative: str, content: str) -> None:
        # 官方 stdin 接口避免正文进入进程参数；不传 overwrite，不自动重试。
        await asyncio.to_thread(self._run, "tool", "write", "--identifier", relative,
            "--project", "main", "--json", "--local", input_text=content)

    async def search(self, query: str) -> dict:
        validate_query(query)
        output = await asyncio.to_thread(self._run, "tool", "search", query, "--mode", "text", "--items", "note",
            "--compact", "--page-size", "30", "--project", "main", "--json", "--local")
        try:
            return search_paths(json.loads(output))
        except (ValueError, TypeError):
            raise KCEError("UNAVAILABLE", "BM 公开搜索响应无效") from None
