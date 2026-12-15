"""本地模型替身与运行记录，复用编排器分配的 run_id。"""
from copy import deepcopy
from time import perf_counter

from backend.core.db import now
from backend.planning.agents.plan.run import proposal_for
from backend.planning.contracts import AgentRun
from .deepseek import DeepSeek, InvalidOutput


def stub(stage, payload):
    if stage != "DYNAMIC_PLANNING":
        return None
    venue = next(v for v in payload["snapshot"]["venues"] if v["venue_id"] == payload["selected_venue_id"])
    return {"rationale": f"建议换至{venue['name']}，可容纳{venue['capacity']}人，原活动时段无冲突。"}


def invoke(stage, payload, job_id, run_id, provider=None):
    started, timer = now(), perf_counter()
    model = provider or stub
    if isinstance(model, DeepSeek) and stage not in ("DYNAMIC_PLANNING", "IMPACT_ANALYSIS"):
        model = stub
    provider_name = "stub" if model is stub else "custom"
    model_name = getattr(model, "__name__", type(model).__name__)
    tokens_in = tokens_out = None
    status, code, value = "OK", None, None
    try:
        if isinstance(model, DeepSeek):
            provider_name, model_name = "deepseek", model.model
            if stage == "IMPACT_ANALYSIS":
                from backend.planning.agents.impact.run import impact_request, validate_impact
                prompt, facts = impact_request(payload)
                value, tokens_in, tokens_out = model.chat(prompt, facts, 1200)
                value, error = validate_impact(value, facts)
                if error:
                    status = code = error
            else:
                value, tokens_in, tokens_out = model.generate(payload)
        else:
            value = model(stage, deepcopy(payload))
    except InvalidOutput:
        status = code = "INVALID_OUTPUT"
    except TimeoutError:
        status = code = "TIMEOUT"
    except Exception:
        status = code = "PROVIDER_ERROR"
    else:
        if value is not None and not isinstance(value, dict):
            status = code = "INVALID_OUTPUT"
        elif stage == "DYNAMIC_PLANNING":
            reason = value.get("rationale") if value else None
            if value and "proposal" in value and value["proposal"] != proposal_for(payload):
                status, code = "RULES_MISMATCH", "PROPOSAL_MISMATCH"
            elif not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
                status = code = "INVALID_OUTPUT"
    record: AgentRun = dict(run_id=run_id, job_id=job_id, stage=stage,
                            provider=provider_name, model=model_name,
                            prompt_version="v1", status=status, error_code=code,
                            latency_ms=round((perf_counter() - timer) * 1000),
                            tokens_in=tokens_in, tokens_out=tokens_out, started_at=started, finished_at=now())
    return (value if status == "OK" else None), record
