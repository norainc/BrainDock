# BrainDock

[![CI](https://github.com/norainc/BrainDock/actions/workflows/ci.yml/badge.svg)](https://github.com/norainc/BrainDock/actions/workflows/ci.yml) [![Python 3.10 – 3.13](https://img.shields.io/badge/Python-3.10%20%E2%80%93%203.13-3776AB.svg)](pyproject.toml) [![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey.svg)](pyproject.toml) [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Your portable, guarded AI brain dock — move to a new machine and revive your knowledge & skills in 10 seconds.**

[中文文档](README.zh.md) · [Product Philosophy](docs/PRODUCT-PHILOSOPHY-BRAINDOCK.md) · [Roadmap](docs/16-DEVELOPMENT-ROADMAP.md) · [Status & Evidence](docs/STATUS.md)

`Local-First` · `Plain Markdown + Git` · `Zero Model Tokens to Write` · `SQLite FTS5` · `MCP + Read-Only Hook` · `366 Deterministic Tests`

---

BrainDock is a local-first, cross-harness **knowledge and capability workbench** for AI coding agents (**Codex**, **Claude Code**, **Cursor**, **DeepSeek Harness**, and any MCP client).

It solves two problems heavy AI developers hit every week:
1. **Switching machines or losing an upstream GitHub repo** — your personal notes, homegrown SOPs, and favorite GitHub skills live in your own Git-backed workspace with optional SHA-256 vendored archives. Clone your personal repo on a new laptop, run one `braindock restore`, and everything is back offline in seconds.
2. **Friction vs. prompt injection** — you shouldn't have to manually approve every single note, nor should an agent be allowed to silently overwrite your settled rules after reading an untrusted web clipping.

---

## Two Real Scenarios

**1. No review on every note — yet zero silent rule tampering**
- Mid-session, your agent jots down a quick L1 clue (`kb_clue`) into `inbox/notes/YYYY-MM-DD.md` (zero approval needed, secret-checked automatically).
- With `draft_visible` mode enabled, your very next session immediately sees that clue under `draft_hints` (explicitly labeled `trust: "unreviewed_draft"`), while your approved rules stay protected in `hits`.
- Whenever you have a minute, run `batch-review` to inspect diffs and approve/reject drafts in one pass.

**2. Upstream GitHub skill deleted? New laptop? Revive offline in 10 seconds**
- Register any external GitHub skill in `archived` mode: BrainDock locks every file by SHA-256 inside your personal `capabilities/vendor/<id>/` (scripts flagged and never auto-executed).
- Even if the original GitHub repo disappears or you are completely offline, `braindock restore` rebuilds your FTS5 index, verifies every archived file hash, restores active skills, and prints ready-to-paste MCP & Hook configs.

---

## 30-Second Quickstart

Requires **Python 3.10 – 3.13** (no external database, no vector server, no API key required; optional Basic Memory integration requires Python 3.12+).

```bash
# 1. Initialize an isolated personal workspace (outside the BrainDock source repo)
PYTHONPATH=packages python -m kce_core init --dir ~/MyBrainDock --harness codex --governance-mode draft_visible

# 2. Paste the printed MCP & Hook snippets into Codex / Claude Code, e.g.:
#    python -I scripts/kce-mcp.py --config ~/MyBrainDock/personal.yaml --derived-fts --governance-mode draft_visible
#    python -I scripts/braindock-hook.py --config ~/MyBrainDock/personal.yaml --harness codex

# 3. Sync your personal workspace via YOUR OWN private Git repo (never push secrets!)
cd ~/MyBrainDock
git init -b main && git add . && git commit -m "init personal braindock"
git remote add origin https://github.com/<you>/my-braindock.git   # create as a Private repo
git push -u origin main
# Note: `braindock init` auto-generates `.gitignore` so derived `runtime/` FTS5 files are never committed.

# 4. On a new machine, clone your private repo & revive everything offline in 10s:
git clone https://github.com/<you>/my-braindock.git ~/MyBrainDock
PYTHONPATH=packages python -m kce_core restore --config ~/MyBrainDock/personal.yaml --harness codex
# Review pending drafts in batch anytime:
python -I scripts/kce-reviewer.py batch-review --config ~/MyBrainDock/personal.yaml --dry-run
```

<details>
<summary>Example output from <code>braindock restore</code> (10-second offline revive)</summary>

```json
{
  "ok": true,
  "data": {
    "domain_id": "personal",
    "fts_synced_notes": 12,
    "external_skills_restored": 3,
    "hash_verified": true,
    "mcp_snippet": { "mcpServers": { "braindock": { "command": "python", "args": ["-I", ".../scripts/kce-mcp.py", "--derived-fts", "--governance-mode", "draft_visible"] } } }
  }
}
```

</details>

---

## Architecture at a Glance

```mermaid
flowchart LR
    Human["You (Obsidian / VS Code)"] <-->|"Browse & edit plain Markdown"| Vault["Personal Git Workspace\nknowledge/ + capabilities/"]
    Vault -->|"Approved snapshots only"| FTS["Derived SQLite FTS5\nCJK bigram + wordness + BM25"]
    Vault -->|"SHA-256 verified vendor lock"| Skills["Dual-Source Skills\nPersonal SOPs + Archived GitHub Skills"]
    FTS --> Gate["BrainDock Guardrails\nL1 Clues / L2 Draft-Only / Secret Blocking / Honest Refusal"]
    Skills --> Gate
    Gate -->|"MCP (7 atomic tools) + Read-Only Hook"| Agents["AI Coding Agents\nCodex · Claude Code · Cursor"]
```

---

## Lifecycle at a Glance

```mermaid
flowchart LR
    A["1. Initialize<br/>braindock init"] --> B["2. Capture<br/>kb_clue / kb_capture<br/>draft_visible recall"]
    B --> C["3. Batch Review<br/>batch-review<br/>FTS5 + Read-Only Hook"]
    C --> D["4. Grow Personal Skills<br/>skill candidates / propose<br/>(4-Question Filter ≥ 3/4)"]
    C --> E["5. Vendor GitHub Skills<br/>skill register<br/>(reference / archived)"]
    D --> F["6. Revive Anywhere<br/>git clone + braindock restore"]
    E --> F
```

---

## Core Capabilities

- **Zero-Dependency Derived SQLite FTS5**: Rebuilt strictly from approved Markdown snapshots (never touches Basic Memory's internal DB). Uses NFKC + CJK bigram + `fts5vocab` `wordness` filtering + weighted BM25 (`title=4, tags=3, body=1`) + one-hop lightweight edges (`wikilink`, `supersedes`, desensitized `cocite`, hub-filtered). On 1,000 synthetic notes: **Top-1/Recall@5 `20/20`, adversarial refusal `10/10` (0 false citations), p50 `30.8ms`** ([KCE-P01](docs/evidence/KCE-P01.md)).
- **Honest Refusal & Strict Budgeting**: Detects alien CJK characters, out-of-vault Latin terms, and external reference clippings (`reference_only`); slices Wiki pages (`quick / detail / evidence / full`) under hard UTF-8 byte budgets; revocations invalidate immediately via `access_epoch` + `BoundedCommitStream`.
- **Two-Tier Personal Governance (`strict` | `draft_visible`)**: L1 clues (`kb_clue`) land without friction (secret-shape blocked); L2 rules stay `draft-only` with diff-based `batch-review`.
- **Dual-Source Skill System**:
  - **Homegrown Personal SOPs**: `skill candidates` spots recurring patterns (≥3×); `skill propose` enforces the **4-Question Filter** (≥3/4 of *repeated ≥3×*, *strong personal preference*, *cross-project reuse*, *verifiable DoD*) so fluff stays in notes instead of bloating skills.
  - **External GitHub Skills**: `skill register` supports `reference` links or `archived` local SHA-256 snapshots (`capabilities/vendor/`), plus 3 thin declarative seed skills ([examples/skills/](examples/skills/)).
- **Read-Only Prompt Hook**: `scripts/braindock-hook.py` (`python -I`) wakes up high-confidence personal rules on `UserPromptSubmit` with zero write capability, noise/code filtering, and fail-safe `{}` fallback.

---

## How BrainDock Works Alongside Obsidian

> **Obsidian is where *you* see and edit your Markdown; BrainDock is how your *AI agents* safely recall it, respect your rules, and carry your skills across machines.**

They are complements, not competitors — both share the exact same plain-Markdown `knowledge/` folder:
- **For humans (Obsidian / VS Code / Vim)**: visual reading, graph view, manual editing, and seeing the big picture.
- **For AI agents (BrainDock)**: layered `quick / detail / evidence` slicing under hard byte budgets, honest CJK/Latin refusal (no guessing on weak matches), prompt-injection guardrails (`L1` clues vs `L2` `draft-only` + secret blocking + instant revocation), read-only prompt hooks, and portable SHA-256 vendored skills across Codex, Claude Code, and Cursor.

---

## How BrainDock Compares

| Dimension | Cloud / Heavy Memory Layers (Mem0, Hindsight, Graphiti, OpenViking) | Local Lightweight Memory (KRouter, QMD, Basic Memory) | **BrainDock** |
|---|---|---|---|
| **Write-time LLM cost** | High (LLM extraction per session) | 0 or low | **0 model tokens**, Python stdlib core |
| **Storage & inspectability** | Hosted DB / graph DB / server | Local Markdown | **Plain Markdown + Git + disposable SQLite FTS5** |
| **CJK retrieval & refusal** | Often English-centric or LLM-gated | Strong lexical (KRouter) or heavy local models (QMD) | **CJK bigram + `wordness` + BM25 + local honest refusal** |
| **Knowledge + Skills together** | Only OpenViking (server-centric) | Minimal or none | **Wiki budgets + personal SOP incubator + GitHub skill vendoring** |
| **Guardrails & portability** | Server-side auth | Permissive direct writes or no restore lock | **L1/L2 split + secret blocking + CAS + `access_epoch` + offline `restore`** |

---

## What BrainDock Does NOT Do

- **No silent cloud calls**: Out of the box, lookups, hooks, and writes send nothing to external APIs.
- **No automatic execution of external scripts**: Vendored GitHub skills containing `.py`/`.sh`/`.ps1` scripts are flagged (`contains_scripts: true`) and disabled by default.
- **No duplicate generic coding skills**: BrainDock does not compete with your harness's built-in coding/refactoring skills.
- **No unverified token-saving claims**: Per [ADR-057](docs/19-ADR.md#adr-057--accepted-design2026-12-18v01-固定-recommendation_only-且不放宽-a12-门槛), `CapabilityComposer` stays `recommendation_only` until native harness lazy-loading passes real paired benchmarks.
- **No enterprise multi-tenancy in v0.x**: Per [ADR-058](docs/19-ADR.md#adr-058--accepted-design2026-12-19个人单域优先基线personal-first企业模块冻结与分层治理), enterprise modules (`enterprise/`) are frozen so v0.x stays laser-focused on personal workflows.

---

## Verify Locally

```bash
python ci/check.py
```

Runs syntax checks, **367 deterministic tests** (security negative tests, derived FTS5, tiered governance, read-only hook subprocess, workspace init, 4-question skill incubator, offline device restore, and wheel bundle integrity), `doctor`, and `kb validate`.

## Documentation

- [Product Philosophy & Architecture Manifesto](docs/PRODUCT-PHILOSOPHY-BRAINDOCK.md)
- [Development Status & Historical Gate Records](docs/STATUS.md)
- [Changelog](CHANGELOG.md) · [Contributing Guide](CONTRIBUTING.md)
- [Roadmap](docs/16-DEVELOPMENT-ROADMAP.md) · [ADRs](docs/19-ADR.md) · [Traceability Matrix](docs/21-TRACEABILITY.md)
- [3 Declarative Seed Skills](examples/skills/)
