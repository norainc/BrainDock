# G0 Obsidian / Basic Memory / Git 真实闭环续验

日期：2026-11-29，Asia/Shanghai。任务范围 KCE-001/002，V02/V03；A02/A17 的前置证据。环境沿用 G0 固定版：Obsidian 1.15.1、BM 1.0.0、Git 2.55.0.windows.1。

## 结论

**限定合成闭环 Pass，10/10 复测通过；G0 整体尚未放行。** 实际通过 Obsidian 界面编辑 Markdown，BM 读回，再经本地 Git remote 的全新副本及独立 BM config/DB 读回同一 ID、revision、来源、正文与关系。仅两个合成笔记，不代表真实第二设备、企业隔离、人审发布或完整 A02/A17 验收。

证据：[真实 UI 观测](Obsidian-ui-observation.json)、[复测结果](G0-obsidian-canonical-replay.json)。初轮失败保留在 [G0-obsidian-loop.json](G0-obsidian-loop.json) 和 [第一次 pull 的原始输出](obsidian-b-pull-ui.json)，未覆盖成通过。

## 实际过程

1. 使用项目独立 APPDATA/LOCALAPPDATA 和 Electron user-data-dir 启动 Obsidian；通过本地文件夹对话框打开 `runtime/g0/obsidian-loop/vault-a`。没有访问真实 Vault，也未启用第三方插件。
2. 在 Obsidian 的源码模式编辑合成笔记：revision 1→2、加入 `G0_OBSIDIAN_UI_EDIT_20261129` 和 `derived_from [[Source Demo]]`，保留 KCE ID、sources、scope、status=draft。输入只经界面完成；磁盘脚本负责验证，不代写该次编辑。
3. BM A 重索引后 read 返回新版内容。A 提交并推送本地 bare remote，B 拉取时被未提交变更阻止；检查证实是 BM 初次索引添加 permalink、YAML 重排及结尾换行。
4. 对比 B 的本地/HEAD 元数据与正文，除 BM permalink 和格式差异外未丢作者内容；将 B 两份合成变更保存为 stash，未清除。A 显式纳入合成 Source 的 BM 规范化变更后重新提交/推送，B 快进拉取成功。
5. A/B 的 Git HEAD、ID/revision/source、正文一致，但 raw SHA 不同；实际 `core.autocrlf=true` 来自 Git 系统配置，B 有 39 个 CRLF，A 使用 LF。仅将 CRLF→LF 后的 hash 相同，原始字节一致性检查保留 Fail。
6. 在合成仓库加入 `.gitattributes`：`*.md text eol=lf`。从规范化后的已提交快照新建 C clone；其原始 Markdown 字节与 A 一致。C 的 BM 重索引不再改写文件，工作区保持干净；read 返回同 ID/revision/source 与 UI 标记，context 返回 Source Demo 关系。
7. C 独立配置中执行公开 `bm reset --reindex`，确认提示仅重置派生索引后输入 y；没有 --force，没有直接修改内部 DB。重建后读回标记，原 Markdown hash 不变、Git 干净。重建及读回约 12.17 秒。

## 固定输入与复现命令

```text
合成 ID: KB-G0-OBSIDIAN-001
revision: 2
source_refs: [SRC-DEMO-001]
最终合成 Git SHA: 93229a68eba13f65ab669d844a46e13706061fd1
最终笔记 SHA256: 0d2ed41ba826187f6a869ebef6a5d3dfa3f0055d3bdb81f38b6d88b0dd7771ca
B 保留的 stash SHA: bbe997fbfa00d1f0e62c20a0bd2454d925cbadeb
```

真实执行入口（通过 rtk proxy）：

- `runtime/g0/venv/Scripts/python.exe -X utf8 docs/evidence/g0_obsidian_loop.py prepare`：初始 Git/BM 合成夹具；实际 UI 编辑在此后进行。
- `... g0_obsidian_loop.py verify`：保留第一次关系缺失和随后 pull 拒绝；关系缺失来自验证输入未匹配 CRLF，已在 UI 补写链接，不修改 BM 代码。
- `... g0_obsidian_loop.py recover`：保留 B 变更、快进同步；字节一致性仍 Fail，见原始结果。
- `... g0_obsidian_replay.py`：加入 LF 契约、全新 C clone、BM 重放、公开索引重置/重建，10/10 Pass。

每个实际子命令的路径、stdout/stderr、退出码及耗时保存在 `obsidian-*.json`。脚本以新建夹具为前提，重跑前需检查目标目录；不能直接清空已有测试目录，更不能指向真实 Vault。

## 设计影响与剩余限制

ADR-020/021 明确：BM 索引不是无副作用读；首次规范化须在候选区、审核和 Git 提交之前完成。`ensure_frontmatter_on_sync=false` 不能据名称推断为禁止写入，固定版源码明确 canonical permalink 仍会补写。正式区的 hash/revision 不得被索引器在审核后静默更改。

跨设备分开记录 raw-file SHA、Git blob/commit 与 canonical UTF-8/LF 文本 hash。优先用仓库 `.gitattributes` 固定 Markdown LF；遇到旧设备 CRLF 时识别原因并保留证据，不将 canonical 相等伪称 raw 相等，不改全局 Git 配置。

本次 reset/reindex 验证模拟派生索引丢失后的重建，未覆盖随机损坏的所有形态；12.17 秒不作为 1,000 笔记或完整灾备 RTO。未同步事件 DB，未配置真实 private remote，未执行人工审批、撤权并发、原生 lazy、模型质量或跨 OS ACL 测试。

先前用户按 Escape 停止界面操作时立即停止了 Computer Use；非界面重放最终完成，检查点已保存。用户随后明确“继续”，本轮整理证据和设计，不伪造中断期间的界面操作。
