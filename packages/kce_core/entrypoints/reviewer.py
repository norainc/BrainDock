"""隔离 reviewer 模块入口（python -I -m kce_core.entrypoints.reviewer）。"""
from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    if not sys.flags.isolated:
        print('{"ok":false,"error":{"code":"FORBIDDEN","message":"reviewer requires python -I"}}')
        return 3
    from ..cli import main as cli_main

    args = sys.argv[1:] if argv is None else argv
    return cli_main(["review", *args])


if __name__ == "__main__":
    raise SystemExit(main())
