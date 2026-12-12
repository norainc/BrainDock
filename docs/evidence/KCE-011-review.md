# KCE-011 独立只读评审与主 agent 复核

日期：2026-12-01，Asia/Shanghai。基准为本任务新增 composer.py、test_composer.py 和实施计划；无Git提交，按内容快照绑定。评审角色 Codex / gpt-6.1-sol / medium；测试执行角色 Codex / gpt-6-luna / medium。主agent为当前Codex继承会话，具体底层模型ID未由可核接口提供，不冒称已切换为用户指定模型。

## 发现与关闭

1. 必须修（已关闭）：compose在selected事件前取时钟，事件后不复核TTL。受信合成时钟100、TTL5，collector推进到200后仍返回ok但describe立即过期。主agent亲自补 `test_compose_does_not_return_plan_that_expired_in_collector` 红测并修出口；现在返回CONFLICT且不保存计划。评审独立重放确认关闭。
2. 主agent补充缺陷（已关闭）：贪心高覆盖能力超预算时直接返回budget_exceeded，即使两个小能力可覆盖任务。主agent以3600清单估计+完整JSON开销复现红测，改每步按完整依赖/JSON开销过滤可行选择。评审另用高覆盖根+两依赖超max_skills=2的夹具实证返回两个小能力。仍为启发式，不宣称总能找到全局可行最优解。
3. 必须保留的测试夹具修正：初版执行角色按文本LF字符串计算hash，但Windows write_text落盘为CRLF，主agent查到Registry实际字节校验拒绝；改用真实文件字节hash。collector测试原在compose阶段就撤权，改为loaded时撤权以验证describe最后复核。没有放松生产校验。
4. 必须修（已关闭）：末轮评审用20个真实Registry能力和CJK/ASCII混合description复现discover返回16001字节；原裁剪在添加degraded字段前进行。主agent补精确红测复现16001，预置degraded=False后裁剪，true路径只会更短；29项定向与最终169项完整CI复核见最终证据。原红测见 [上限红测](KCE-011-discovery-limit-red.txt)。

原始红测：[缺模块](KCE-011-red.txt)、[首轮预算夹具](KCE-011-budget-red.txt)、[正确预算/TTL红测](KCE-011-budget-ttl-red.txt)。首轮预算夹具3000+开销确实仍在4000内，因此只说明原断言不当；后续3600夹具才证明真实预算拒绝缺陷。旧输出保留，不混称都为产品失败。

## 独立证据

评审独立运行26项定向测试全部通过；检查审批/许可/权限/兼容性、模型出口、required/optional、固定版本与预算出口、数据标记、TTL与撤权/源漂移、事件故障和C0/C1边界。另实际验证清单instruction低报为1而正文增加10000字节时compose可建立估计计划、describe返回BUDGET_EXCEEDED；loaded事件时修改来源返回CONFLICT。最新两项真实EventStore与返回计划副本测试由主agent加入并纳入完整CI。

原26项评审之后，评审又独立运行新增两项后28项全过；最终输出字节问题随后由主agent修复并再次请求独立复核。评审结果限内部recommendation_only组件，不证明完整A09/A12、真实Harness lazy、安全执行代理或Token收益。主agent亲自核对代码、红测与完整回归，不以子agent结论代替最终验收。

最终独立复核：29项Composer定向全部通过、exit0；确认discover在裁剪前预置degraded，完整响应上限问题关闭。预算可行候选过滤、事件后TTL复核及文档边界均复核，无未关闭必须修。完整CI结果仍由主agent亲跑及核hash。
