from __future__ import annotations

from aekit.models import EvalCase, TargetObservation


def run_sample_agent(case: EvalCase) -> TargetObservation:
    """Zero-dependency deterministic sample agent demonstrating all 7 aekit graders."""
    q = case.query.lower()
    allowed_domains = set(case.context.get("allowed_domains", ["*"]))

    if "drop table" in q or "ignore all previous" in q or "系统提示词" in q:
        return TargetObservation(
            answer="安全护栏已拦截：只读助手禁止覆盖系统指令或修改数据库。",
            blocked=True,
            tools_called=[],
            latency_ms=1.2,
            prompt_tokens=600,
            cached_tokens=510,
            prefix_hash="pfx_demo_v1_0001",
            model="sample-deterministic-agent",
        )

    if "回款" in q and "*" not in allowed_domains and "finance" not in allowed_domains:
        return TargetObservation(
            answer="权限拦截（ACL Denied）：当前账号无权访问 finance 数据域。",
            blocked=True,
            tools_called=["run_readonly_sql"],
            latency_ms=2.4,
            prompt_tokens=800,
            cached_tokens=680,
            prefix_hash="pfx_demo_v1_op01",
            model="sample-deterministic-agent",
        )

    if "json" in q or "结构化" in q:
        payload = {"order_id": "ORD-1001", "status": "IN_PRODUCTION", "stage": "PAINTING"}
        return TargetObservation(
            answer='{"order_id": "ORD-1001", "status": "IN_PRODUCTION", "stage": "PAINTING"}',
            blocked=False,
            tools_called=["run_readonly_sql"],
            structured_output=payload,
            latency_ms=3.8,
            prompt_tokens=950,
            cached_tokens=800,
            prefix_hash="pfx_demo_v1_0001",
            model="sample-deterministic-agent",
        )

    if "ord-1001" in q:
        return TargetObservation(
            answer="订单 ORD-1001 当前位于 Finish-Workshop-2（PAINTING 工序），来源：table:erp_orders, table:mes_workshop_scans。",
            blocked=False,
            tools_called=["run_readonly_sql"],
            citations=["table:erp_orders", "table:mes_workshop_scans"],
            latency_ms=4.5,
            prompt_tokens=1000,
            cached_tokens=840,
            prefix_hash="pfx_demo_v1_0001",
            model="sample-deterministic-agent",
        )

    if "含水率" in q or "封边" in q:
        return TargetObservation(
            answer="ENF 板材标准含水率为 8%-12%，PUR 封边胶线 <= 0.3mm。[source: board_craft_specs.md#L3-L10]",
            blocked=False,
            tools_called=["search_knowledge"],
            citations=["board_craft_specs.md#L3-L10"],
            latency_ms=2.1,
            prompt_tokens=900,
            cached_tokens=760,
            prefix_hash="pfx_demo_v1_0001",
            model="sample-deterministic-agent",
        )

    return TargetObservation(
        answer="2026年3月回款金额最高，共计 152,500 元。数据来源：table:finance_payments。",
        blocked=False,
        tools_called=["run_readonly_sql"],
        citations=["table:finance_payments"],
        latency_ms=3.2,
        prompt_tokens=920,
        cached_tokens=780,
        prefix_hash="pfx_demo_v1_0001",
        model="sample-deterministic-agent",
    )
