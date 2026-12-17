"""本地部署策略校验；不代替 OS 隔离、授权或打开文件时的竞态保护。"""
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from .errors import KCEError
from .validation import parse_yaml, read_text, validate_schema


_WINDOWS_DEVICE_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
    *(f"{prefix}{digit}" for prefix in ("COM", "LPT") for digit in "123456789¹²³"),
})


def normalized_relative_path(relative: str) -> str:
    if not isinstance(relative, str) or not relative.strip():
        raise KCEError("FORBIDDEN", "路径不属于授权根目录")
    normalized = relative.replace("\\", "/")
    windows = PureWindowsPath(relative)
    components = normalized.split("/")
    ambiguous = any(part not in ("", ".") and
                    (part.endswith((" ", "."))
                     or part.partition(".")[0].rstrip(" ").upper() in _WINDOWS_DEVICE_NAMES
                     or any(ord(character) < 32 or character in '<>"|?*' for character in part))
                    for part in components)
    if ("\x00" in relative or ":" in relative or windows.drive or windows.root
            or normalized.startswith("/") or ".." in components or ambiguous):
        raise KCEError("FORBIDDEN", "路径不属于授权根目录")
    return normalized


def resolve_within(root: Path, relative: str) -> Path:
    normalized = normalized_relative_path(relative)
    try:
        base = Path(root).resolve()
        result = (base / normalized).resolve()
        if not result.is_relative_to(base):
            raise KCEError("FORBIDDEN", "路径不属于授权根目录")
        return result
    except (OSError, ValueError, RuntimeError):
        raise KCEError("FORBIDDEN", "无法确认路径归属") from None


def _overlap(first: Path, second: Path) -> bool:
    return first.is_relative_to(second) or second.is_relative_to(first)


@dataclass(frozen=True)
class Deployment:
    domain_id: str
    base: Path
    knowledge_root: Path
    capability_root: Path
    runtime_root: Path
    allowed_model_providers: tuple[str, ...]
    composer_mode: str

    def assert_provider_allowed(self, provider: str) -> None:
        if provider not in self.allowed_model_providers:
            raise KCEError("FORBIDDEN", "模型出口未准入")


def load_deployment(path: Path) -> Deployment:
    path = Path(path)
    data = parse_yaml(read_text(path))
    validate_schema(data, "deployment.schema.json")
    base = path.resolve().parent
    roots = [resolve_within(base, data[key]) for key in ("knowledge_root", "capability_root", "runtime_root")]
    if any(part.exists() and not part.is_dir()
           for root in roots for part in (root, *root.parents)):
        raise KCEError("INVALID_ARGUMENT", "部署根必须为目录")
    if any(_overlap(a, b) for i, a in enumerate(roots) for b in roots[i + 1:]):
        raise KCEError("INVALID_ARGUMENT", "部署根目录必须独立且不嵌套")
    return Deployment(data["domain_id"], base, *roots,
                      tuple(data["network"].get("allowed_model_providers", [])), data["composer"]["mode"])


def validate_isolation(deployments) -> None:
    checked = []
    for deployment in deployments:
        if any(deployment.domain_id == other.domain_id or _overlap(deployment.base, other.base)
               for other in checked):
            raise KCEError("FORBIDDEN", "域标识或目录重叠")
        checked.append(deployment)
