"""复核已有真实客户端成本证据及A12缺口；不启动模型、不重写旧结果。"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
output = EVIDENCE / "KCE-011-cost-observations.json"
if output.exists():
    raise RuntimeError("已有证据，禁止覆盖")
observations = []
for name in ("G0-codex-live-full-readonly.json", "G0-codex-live-proxy-readonly.json"):
    data = (EVIDENCE / name).read_bytes()
    value = json.loads(data)
    assert value["exit_code"] == 0
    turns = [event for event in value["events"] if event["type"] == "turn.completed"]
    calls = [event["item"] for event in value["events"] if event["type"] == "item.completed"
        and event["item"]["type"] == "mcp_tool_call"]
    assert len(turns) == 1 and all(item["status"] == "completed" for item in calls)
    observations.append(dict(source=name, sha256=hashlib.sha256(data).hexdigest(),
        tools=[item["tool"] for item in calls], usage=turns[0]["usage"], elapsed_seconds=value["elapsed_seconds"]))
assert observations[0]["tools"] == ["dummy_00"]
assert observations[1]["tools"] == ["discover", "describe", "execute"]
assert [item["usage"]["input_tokens"] for item in observations] == [44110, 89446]
result = dict(kind="historical-real-client-usage-recheck-not-new-model-run", observations=observations,
    current_composer_mode="recommendation_only", native_lazy_certified=False, proxy_lazy_certified=False,
    A12_status="Not tested", reason="单任务smoke、最终模型ID未核，累计usage非独立知识+schema Token，代理输入更高；不能作30+固定同模型对照",
    measurement_path=["冻结至少30条分层任务、答案/风险与评分标准，不改A09/A12门槛",
        "固定模型ID、Harness/版本、初始上下文、供应商许可、同知识/能力版本及缓存条件",
        "先对实际native_lazy验证每轮模型可见schema；不支持才独立审核typed代理、隔离与审批",
        "逐任务保存真实知识+工具上下文Token/原始usage，计discover/compose/describe/执行/失败/重试全部轮次、调用数、端到端耗时与overhead",
        "至少三轮配对对照、质量规则和人工核查；Token中位数下降≥30%、质量下降≤5pp，估计或cached扣减不代替真实可见量",
        "未有认证lazy时保留建议模式功能预览，G2效率门禁不放行"],
    limitations=["本轮无新增模型调用或Harness配置", "既有工具发现12/3及协议字节不等于Token收益", "Claude模型按ADR-019后置另一设备，DSH模型未验"])
output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(dict(cases=len(observations), input_tokens=[item["usage"]["input_tokens"] for item in observations], A12=result["A12_status"])))
