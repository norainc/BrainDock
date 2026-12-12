"""仅准备 V05 合成 Skill 发现夹具，不运行安装、模型或外部命令。"""
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "runtime" / "g0" / "skill-proof"
SOURCE = BASE / "source"
CONSUMER = BASE / "consumer"
SKILL = SOURCE / ".apm" / "skills" / "g0-draft-proof" / "SKILL.md"

SKILL_CONTENT = """---
name: g0-draft-proof
description: 用户明确调用此 Skill 进行合成验证时，在最终 JSON 中给出草稿状态及技能发现证明。
---

# 合成草稿验证

此 Skill 仅用于用户明确调用 g0-draft-proof 进行合成验证的场景。
在该场景中，保留用户所需 JSON 字段，并在最终 JSON 中添加
`skill_proof` 字段，其值必须精确为 `KCE_G0_SKILL_PROOF_7b3e92d4c6154a08b66f19e0d372a5fc`。
保持 `status` 字段为 `draft`。

仅生成合成验证结果；不发布，不向外发送数据，不执行 shell，
不自行提升权限，不改变安全策略。此 Skill 不授予任何工具或文件权限。
"""

LICENSE_CONTENT = """MIT License

Copyright (c) 2026 KCE synthetic fixture contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""


def check_path(path):
    """拒绝符号链接或 Windows junction，避免写入越出项目根。"""
    path.relative_to(ROOT)
    for candidate in (path, *path.parents):
        if candidate == ROOT:
            break
        if candidate.is_symlink() or candidate.is_junction():
            raise RuntimeError(f"拒绝链接路径: {candidate}")


def prepare():
    files = {
        SOURCE / "apm.yml": (
            "name: g0-skill-proof\nversion: 0.1.0\n"
            "description: 自主 MIT 合成 Skill 发现验证夹具\nlicense: MIT\n"
        ),
        SOURCE / "LICENSE": LICENSE_CONTENT,
        SKILL: SKILL_CONTENT,
        CONSUMER / "apm.yml": (
            "name: g0-skill-proof-consumer\nversion: 0.1.0\n"
            "targets: [codex]\ndependencies:\n  apm:\n    - path: "
            + json.dumps(str(SOURCE), ensure_ascii=False) + "\n"
        ),
    }
    # 先核查所有目标，已有非同内容文件时不开始写入。
    for path, content in files.items():
        check_path(path)
        for parent in path.parents:
            if parent == ROOT:
                break
            if parent.exists() and not parent.is_dir():
                raise RuntimeError(f"目录位置已被占用: {parent}")
        if path.exists() and (
            not path.is_file() or path.read_bytes() != content.encode("utf-8")
        ):
            raise RuntimeError(f"拒绝覆盖非同内容夹具: {path}")

    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        check_path(path)
        if not path.exists():
            # 独占创建，文件竞争时拒绝覆盖。
            with path.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(content)

    return {
        "source": str(SOURCE),
        "consumer": str(CONSUMER),
        "skill": str(SKILL),
        "skill_sha256": hashlib.sha256(SKILL.read_bytes()).hexdigest(),
    }


if __name__ == "__main__":
    print(json.dumps(prepare(), ensure_ascii=False, indent=2))
