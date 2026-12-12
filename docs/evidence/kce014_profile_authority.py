"""定位真实批准回调成本；只记录调用栈汇总，不记录查询或正文。"""
import cProfile
import hashlib
import io
import json
from pathlib import Path
import pstats
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.publication.authority import PublicationAuthority


def main():
    base = Path(sys.argv[1]).absolute()
    assert base.parent == ROOT / "runtime/kce014" and base.name.startswith("authority-eval-")
    phase = sys.argv[2] if len(sys.argv) == 3 else "before"
    assert phase.replace("-", "").isalnum()
    output = ROOT / f"docs/evidence/KCE-014-authority-profile-{phase}-20261202.json"
    assert not output.exists()
    identifier = json.loads((base / "publication-01.json").read_bytes())["approved"]["id"]
    authority = PublicationAuthority(base / "vault", "kce014-authority-eval")
    profile = cProfile.Profile()
    elapsed = []
    profile.enable()
    for _ in range(10):
        start = time.perf_counter()
        assert authority.lookup(identifier) is not None
        elapsed.append((time.perf_counter()-start)*1000)
    profile.disable()
    stream = io.StringIO()
    pstats.Stats(profile, stream=stream).sort_stats("cumulative").print_stats(20)
    output.write_text(json.dumps(dict(fixture=str(base), lookup_ms=elapsed, profile=stream.getvalue(),
        state_sha256=hashlib.sha256((base / "vault/.knowledge/publications.json").read_bytes()).hexdigest(),
        authority_source_sha256=hashlib.sha256((ROOT / "packages/kce_core/publication/authority.py").read_bytes()).hexdigest(),
        scope="33条实际批准记录的受信只读回调诊断；不是整个检索p95或模型效率结论"), ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(dict(lookup_ms=elapsed, profile=stream.getvalue())), flush=True)


if __name__ == "__main__":
    main()
