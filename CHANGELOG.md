# Changelog

All notable changes to **BrainDock** are documented in this file.

## [0.2.0] - 2026-12-20

### Added
- **Interactive `batch-review --interactive` TUI (`KCE-P07`)**: Terminal ANSI-colored unified diff review (`y/n/s/q`, `--no-color`, line truncation), fail-closed non-TTY guard, secret-blocked approval refusal, and pre-approval SHA-256 TOCTOU check.
- **Optional Semantic Embedding Plugin Slot (`KCE-P08`)**: Pluggable `EmbeddingProvider` protocol, zero-dependency `LocalCharNgramEmbeddingProvider`, and derived SQLite `SemanticVectorIndex` (`semantic_vectors.sqlite3`, default OFF, `is_cloud=True` forbidden without explicit opt-in, hard refusal never bypassed, automatic fallback to FTS5 on provider/DB errors).
- **Safe Harness Config Check & Installer (`KCE-P09`)**: `braindock harness check` and `braindock harness install` (dry-run by default, requires `--apply` to write, preserves existing `mcpServers`, creates `.bak` backup, and writes atomically).
- **Zero-Clone Entrypoints & Local Hub**: `python -I -m kce_core.entrypoints.{mcp,hook,reviewer}`, `braindock status`, and `braindock overview` static HTML hub.

## [0.1.0] - 2026-12-20

### Highlights
- **Zero-Dependency Derived SQLite FTS5** (`kce_core.derived_fts`): Rebuilt strictly from approved Markdown snapshots with NFKC normalization, CJK bigram indexing, `fts5vocab` `wordness` filtering, weighted BM25 (`title=4, tags=3, body=1`), honest local refusal (`alien_chars` / `outside_words` / `reference_only`), and one-hop lightweight edges (`wikilink`, `supersedes`, desensitized `cocite`).
- **Two-Tier Personal Governance (`strict` | `draft_visible`)** (`kce_core.personal_governance`): Frictionless L1 session clues (`kb_clue`) with secret-shape blocking alongside `draft-only` L2 rules and diff-based `batch-review`.
- **Dual-Source Portable Skills** (`kce_core.skill_incubator`, `kce_core.external_skills`):
  - Homegrown SOP incubator with a mandatory **4-Question Filter** (`>=3/4` criteria) to keep fluff out of skills.
  - External GitHub skill registry supporting `reference` links and `archived` local SHA-256 vendoring (`capabilities/vendor/`), with executable scripts flagged and disabled by default.
- **10-Second Offline Device Switch** (`braindock init`, `braindock restore`): Initializes an isolated personal workspace outside the source repo and restores FTS5 + SHA-256 verified skills + MCP/Hook snippets completely offline.
- **Read-Only Prompt Hook** (`scripts/braindock-hook.py`, `python -I`): High-confidence `UserPromptSubmit` rule wake-up with zero write capability and fail-safe `{}` fallback.
- **Cross-Platform & Python 3.10–3.13 Verified**: Deterministic offline CI passing across `ubuntu-latest` and `windows-latest` on Python `3.10`, `3.11`, `3.12`, and `3.13`.
