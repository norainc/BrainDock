# KCE-014：实际跨进程知识失效竞态

2026-12-07，当前产品72文件快照仍为 `18365dd34047807e99c3b88b3d8560d674ef16b75049e28f7123d302a2350996`。Windows/Python3.13.14、BM1.0.0、MCP2.3.0；无模型调用。每项新建合成现场，实际官方BM读取正文后由测试屏障暂停；另一进程的受信管理员撤权或删除，再释放返回。产品代码没有修改，旧失败不覆盖。

## 撤权

命令：`python docs/evidence/kce014_concurrent_revoke.py --source-report KCE-014-live-concurrency-20261207.json`。

[原始报告](KCE-014-concurrent-revoke-live-20261207T114252.json) 保留 `17 checks / failed=1`，SHA `84f235e4977a74802b5becf3f744570ace60c9ef6bc708dcef64710d35460459`。失败原因是测试判定器只接受 `HarnessGateway._call` 的固定错误文案，未接受 `call` 读取作用域终检的固定文案。实际返回 `CONFLICT / 受信读取检查失败`，没有返回旧正文；不修改产品去迎合错误断言。

主agent另运行 `python docs/evidence/kce014_concurrent_verify.py`：[13项独立复核](KCE-014-concurrent-verified-20261207.json) 全通过。复核原始两份输出、正文屏障SHA、不同PID、四章节拒绝与搜索空结果；全部六份撤权后响应无旧正文、marker、ID及checksum。独立只读评审另核40个来源SHA及现场 arm→ready→撤权→release 时间顺序，确认判定器误判。原报告保持Fail，不能把复核报告冒称原命令exit0。

实际执行源与原始setup报告归档 [original source ZIP](KCE-014-concurrent-original-source-20261207.zip)，SHA `3f11ea38106742902e07274538bf2cfca625334e4725409b70bbb13acf76a1fd`。该归档含合成setup响应片段，不含整个vault/runtime、密钥或真实资料。

## 删除

命令：`python docs/evidence/kce014_concurrent_delete.py --source-report KCE-014-live-concurrency-delete-20261207.json`。新判定器仅在竞态错误处接受两条既有固定文案，后续四章节仍严格要求标准FORBIDDEN，字段与正文泄漏检查保持。

[原始报告](KCE-014-concurrent-delete-live-20261207T114935.json) 19项全通过，SHA `63dad99c1e8f3d3df8a9ff23eb00bfe9db9a619ed4aed618c98dd4b6fa144bba`。真实deleted墓碑生效、原路径消失；历史区恰新增一文件，SHA等于旧批准正文，原有历史未变。正文保留在受控历史区，没有删除旧现场。

主agent另运行 `python docs/evidence/kce014_concurrent_followup_verify.py --kind delete --report KCE-014-concurrent-delete-live-20261207T114935.json`：[9项独立复核](KCE-014-concurrent-delete-verified-20261207.json) 全通过。[执行源ZIP](KCE-014-concurrent-delete-source-20261207.zip) SHA `ab72ca85f2c357fdf5c3b55cc85af9626d30eb4e12cd12147031ed0144e234ac`。

删除实际独立评审未发现必须修，另核原历史集合、当前墓碑及所有双输出。

## 版本发布

命令：`python docs/evidence/kce014_concurrent_version.py --source-report KCE-014-live-concurrency-version-20261207.json`。

新现场先用正式prepare生成revision2候选，CAS绑定原id/revision1/checksum。真实BM读回旧正文暂停后，由管理员调用approve完成正式index/read并激活新版，再释放在途请求。[原始报告](KCE-014-concurrent-version-live-20261207T115143.json) 20项全通过，SHA `e8474cfd34a8ae414223d3d2a40be984ae25dd7be510ccb2601d256cf0358749`。在途旧读取及显式旧revision1均CONFLICT；四章节返回revision2和新checksum，quick/full与搜索含新marker，全部后续输出无旧marker/正文/checksum。合法资产ID保持相同，不把ID连续性误作正文泄漏。

主agent运行followup verifier的`--kind version`：[10项独立核验](KCE-014-concurrent-version-verified-20261207.json) 全通过。[执行源ZIP](KCE-014-concurrent-version-source-20261207.zip) SHA `7964a46067227bcb42f713de73ede9d7c4ccb7b14dcb66e7882b3d0a0b2b9384`。实际独立评审核当前active2/epoch7、四章节与当前正文、搜索唯一V2、ready→控制更新→release顺序及40来源/ZIP摘要，无必须修。

周任务组合尚未验。以上仅同用户跨进程受控竞态，不是OS身份隔离、第二硬件、模型认证或完整A11/G2通过。A12真实知识+工具Token、人工质量及其他外部验收缺口保持。
