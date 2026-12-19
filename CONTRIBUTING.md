# Contributing to BrainDock

Thanks for your interest in contributing to **BrainDock**!

## Development Setup

BrainDock targets **Python 3.10 – 3.13** with zero external database or daemon dependencies.

```bash
git clone https://github.com/norainc/BrainDock.git
cd BrainDock
python -m venv .venv
# Linux / macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -e ".[bm,backup]"
```

## Running the Offline CI Suite

All contributions must pass the deterministic offline CI check before opening a PR:

```bash
python ci/check.py
```

This runs:
1. AST syntax check across `packages/kce_core` and `tests`
2. Full offline `unittest` suite (360+ deterministic tests including negative security tests)
3. `doctor` config validation and `kb validate` schema checks

## Core Engineering & Security Guardrails

Please keep these invariants intact:
- **Zero-dependency core**: Do not introduce mandatory external servers, vector DBs, or silent cloud API calls.
- **L1 vs. L2 write boundary**: Agents may write L1 clues (`inbox/notes/`) with secret-shape blocking, but L2 formal rules remain `draft-only` until human approval.
- **Fail-closed on security**: Reject symlink/junction escapes, secret shapes, SHA-256 drift, and revoked `access_epoch` reads.
- **Negative tests first**: Every new feature or bug fix should include deterministic negative tests using synthetic fixtures (never real private/company data).
- **Keep bundled resources synced**: If you edit `specs/*.json`, `migrations/*.sql`, or `examples/skills/braindock-*.md`, update the matching copy in `packages/kce_core/_data/` (enforced by `tests/test_packaging_bundle.py`).
