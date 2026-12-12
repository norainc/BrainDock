# KCE-014 有限秘密形状实扫

[设计与范围](../superpowers/plans/2026-12-08-kce014-synthetic-scan.md)固定只读恢复样本中的2200合成Markdown/YAML，排除controls/DB/Git/key/credentials。未安装依赖，不增加模型工具或产品发布门禁。

空扫描器实际红测失败保留runtime/kce014-secret-shape-red-20261208.txt；最小实现8类规则，9个无效canary、正常文本、UTF8和8MiB预算通过。执行前独评发现原输入路径和异常traceback风险，两Must已修并以reporting checks验证固定错误/非零/无原路径，独评关闭。

命令`python docs/evidence/kce014_secret_shape_run.py`首次实扫：2200文件/1378286字节/0规则匹配，7检查0fail，19.4627018秒；[raw](KCE-014-secret-shapes-20261208.json)。主agent另核所有输入SHA、脱敏集合、源码和归档[8检查通过](KCE-014-secret-shapes-verified-20261208.json)，独立只读评审确认，无重扫。source ZIP SHA `7e526535e48931363cb61f5b3e286ae6793aa26de193a9a273f0b81524ada6cc`。

没有匹配不表示无秘密：规则不覆盖全部格式/熵/DLP、Git历史、运行凭据或真实云出口，不构成全面secret scan、A10或G2通过。不自动清理、轮换或上传任何数据。
