# KCE-012 独立只读评审记录

日期：2026-12-01。review-code：Codex 子agent，显式请求 gpt-6.1-sol / medium。主agent：Codex当前继承会话，底层模型ID未独立核验，不冒用请求模型名。评审者未编辑文件、联网、安装或执行Git写操作。

基准：KCE-011已交付代码/内容快照；评审本轮harness.py、harness_mcp.py、kce-mcp.py、BM stdin create、网关测试、实际客户端/AWR证据及相关规范。依次查正确性、安全权限、任务范围、验收、维护性。真实资料/生产、Claude及DeepSeek模型不在本机已验范围。

## 初次发现与主 agent 修复

必须修：`harness.py` 原119–126行先比较整份网关策略，随后Composer末尾回调仅取capability_policy；回调此时撤销allowed_tools或增加网关epoch仍返回候选。评审者实际复现：第6次策略读取起撤cap_discover并epoch+1，第7次读取后仍ok=true。主agent新增真实Composer集成负测，保留KCE-012-late-policy-red.txt，先失败后补最后整份策略和源快照检查；修后CONFLICT，问题关闭。

主agent另发现原始capture允许标记另一所有权scope；新增可信capture_scope和负测。初次新增策略字段导致其余测试契约失败的记录保留；KCE-012-capture-scope-contract-red.txt才是实际错误落盘的有效复现。修后跨scope拒绝且不落错误草稿。评审者复核关闭。

## 独立验证

- 初次只读运行10项Harness及29项Composer，均通过，同时独立重现末尾撤权缺陷；通过测试不视为充分覆盖。
- 修后独立运行`python -m unittest test_harness test_composer -q`（项目tests目录，已审解释器与PYTHONPATH），43项通过，exit0。
- 亲查完整CI收据183项、exit0、无skip、input_unchanged，并逐项核当前input_files SHA无差异。
- 亲查最终live/Codex/DSH/AWR原始收据，分别19/9/9/7项，failed0；版本/边界不混同模型或生产认证。
- 最后补查反向cross6项：真实仅一次kce.kb_read，实际ID/revision/sources/checksum等于批准，模型最终JSON等于structured_content；DSH标记未进prompt。当前47份源码SHA与delivery-verification收据全部一致，未为此重复跑已通过测试。

两项建议修文档已采纳：docs/11首表区分“公开SDK跨读已测”与“模型/live未测”；docs/15历史内部API措辞标明任务交付时点，并指向当前KCE-012白名单子集。

最终结论：未关闭必须修0、未关闭上述建议0。最终KCE-012.md与原始证据一致，明确合成审批由agent受信夹具完成，未冒充真人审核。保留Claude/DeepSeek模型、完整A03/A13/A14、真实OS/云出口、A06全量性能失败、A12/G1/G2门禁，不宣称完整产品通过。评审者不决定AWR完成；主agent亲验、保存本记录并按原生流程收尾。
