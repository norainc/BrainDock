"""从只读 Infrastructure 源码启动 reviewer；调用时必须使用 python -I。"""
import sys

if not sys.flags.isolated:
    print('{"ok":false,"error":{"code":"FORBIDDEN","message":"reviewer requires python -I"}}')
    raise SystemExit(3)

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))
from kce_core.cli import main

raise SystemExit(main(["review", *sys.argv[1:]]))
