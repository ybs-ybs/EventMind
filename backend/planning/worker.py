import logging
from copy import deepcopy
from importlib import import_module
from threading import Event, Thread

from sqlalchemy import select

from backend.core.db import Candidate, IncidentRow, PlanningJob, StageRun, now, transaction, uid
from backend.core.services import read_planning_snapshot, validate_venue
from .agents.schedule.run import run as schedule

log = logging.getLogger(__name__)


def available_agents():
    agents = {"schedule": schedule}
    for name in ("event", "impact", "plan"):
        path = f"backend.planning.agents.{name}.run"
        try:
            agents[name] = import_module(path).run
        except ModuleNotFoundError as error:
            if not (path == error.name or path.startswith(error.name + ".")):
                raise
    return agents


def calculate(snapshot, incident, job_id, agents):
    plan = snapshot["plan"]
    stages = []

    def stage(name, payload, fallback, accepts):
        stage_id = {"event": "EVENT_ANALYSIS", "impact": "IMPACT_ANALYSIS",
                    "schedule": "RESOURCE_SCHEDULING", "plan": "DYNAMIC_PLANNING"}[name]
        result = dict(run_id=uid("run"), job_id=job_id, stage=stage_id, started_at=now(),
                      status="DEGRADED", error_code="AGENT_UNAVAILABLE")
        output = fallback
        if name in agents:
            try:
                value = agents[name](deepcopy(payload), dict(job_id=job_id, model_output=None))
                if accepts(value):
                    output = value
                    result.update(status="OK", error_code=None)
                else:
                    result["error_code"] = "RULES_MISMATCH"
            except TimeoutError:
                result["error_code"] = "TIMEOUT"
            except Exception:
                log.exception("Stage %s failed for %s", name, job_id)
                result["error_code"] = "INVALID_OUTPUT"
        stages.append(dict(**result, finished_at=now()))
        return output

    event_input = {k: incident[k] for k in ("incident_id", "venue_id", "description", "occurred_at")}
    event = stage("event", dict(incident=event_input, plan=plan),
                  dict(severity="UNKNOWN", risk_tags=[]),
                  lambda obj: obj["severity"] in ("UNKNOWN", "HIGH", "MEDIUM", "LOW")
                  and isinstance(obj["risk_tags"], list)
                  and all(isinstance(tag, str) for tag in obj["risk_tags"]))
    impact = stage("impact", dict(incident=event_input, snapshot=snapshot),
                   dict(affected_activities=[], notification_targets=[]),
                   lambda obj: isinstance(obj["affected_activities"], list)
                   and isinstance(obj["notification_targets"], list))
    stages[-1]["impact"] = impact

    valid, excluded = [], []
    for venue in snapshot["venues"]:
        key = venue["venue_id"]
        if key == plan["venue_id"]:
            continue
        proposal = dict(to_venue_id=key, start_at=plan["start_at"], end_at=plan["end_at"])
        check = validate_venue(snapshot, proposal)
        if check["passed"]:
            valid.append(venue)
        else:
            reason = check["violations"][0]
            excluded.append(dict(venue_id=key, reason=reason["rule_id"], message=reason["reason"]))

    truth = {v["venue_id"]: True for v in valid} | {v["venue_id"]: False for v in excluded}
    stage("schedule", dict(snapshot=snapshot, exclude_venue_id=plan["venue_id"]), None,
          lambda obj: {v["venue_id"]: v["feasible"] for v in obj["candidates"]} == truth
          and obj["no_solution"] == (not valid))
    candidate = None
    if valid:
        best = min(valid, key=lambda v: v["venue_id"])
        proposal = dict(to_venue_id=best["venue_id"], start_at=plan["start_at"], end_at=plan["end_at"])
        explanation = stage("plan", dict(snapshot=snapshot, selected_venue_id=best["venue_id"],
                                         exclusions=excluded),
                            dict(rationale="场地可用、容量足够且时段无冲突"),
                            lambda obj: obj["proposal"] == proposal and isinstance(obj["rationale"], str)
                            and 0 < len(obj["rationale"]) <= 500)
        candidate = dict(candidate_id=uid("cand"), activity_id=plan["activity_id"], job_id=job_id,
                         base_plan_version_id=plan["plan_version_id"],
                         resource_snapshot_id=snapshot["resource_snapshot_id"],
                         rule_version_id=snapshot["rule_version_id"], status="PENDING_REVIEW",
                         from_venue_id=plan["venue_id"], **proposal, to_venue_name=best["name"],
                         expected_attendees=plan["expected_attendees"], venue_capacity=best["capacity"],
                         reason=explanation["rationale"], agent_run_ids=[s["run_id"] for s in stages])
    return event, stages, excluded, candidate


def process(engine, job_id, agents):
    with transaction(engine, True) as tx:
        row = tx.get(PlanningJob, job_id, with_for_update=True)
        if row.data["status"] not in ("QUEUED", "RUNNING"):
            return
        row.data = {**row.data, "status": "RUNNING"}
        snapshot, aid = row.snapshot, row.activity_id
        incident_id = row.data["incident_id"]
        incident = tx.get(IncidentRow, incident_id).data

    event, stages, excluded, candidate = calculate(snapshot, incident, job_id, agents)
    with transaction(engine, True) as tx:
        job = tx.get(PlanningJob, job_id, with_for_update=True)
        if job.data["status"] != "RUNNING":
            return
        for stage in stages:
            tx.add(StageRun(activity_id=aid, data=stage))
        if snapshot != read_planning_snapshot(tx, aid):
            job.data = {**job.data, "status": "FAILED", "failure_code": "STALE_BASELINE"}
            return
        row = tx.get(IncidentRow, incident_id)
        row.data = dict(incident, risk_severity=event["severity"], risk_tags=event["risk_tags"])
        result = dict(job.data, excluded_venues=excluded, status="NO_FEASIBLE_SOLUTION")
        if candidate:
            tx.add(Candidate(data=candidate))
            result.update(status="SUCCEEDED", candidate_ids=[candidate["candidate_id"]])
        job.data = result


class Worker:
    """One local worker. Resume unfinished durable jobs on application startup."""

    def __init__(self, engine, agents):
        self.engine = engine
        self.agents = agents
        self.wake = Event()
        self.stopping = Event()
        self.thread = Thread(target=self.loop, daemon=True)

    def loop(self):
        while not self.stopping.is_set():
            self.wake.clear()
            try:
                with transaction(self.engine) as tx:
                    jobs = list(tx.scalars(select(PlanningJob.id).where(
                        PlanningJob.status.in_(["QUEUED", "RUNNING"]))))
                for key in jobs:
                    if self.stopping.is_set():
                        break
                    try:
                        process(self.engine, key, self.agents)
                    except Exception:
                        log.exception("Planning failed for %s", key)
                        with transaction(self.engine, True) as tx:
                            job = tx.get(PlanningJob, key, with_for_update=True)
                            job.data = dict(job.data, status="FAILED", failure_code="PLANNING_FAILED")
            except Exception:
                log.exception("Unable to read planning queue")
            self.wake.wait(2)

    def close(self):
        self.stopping.set()
        self.wake.set()
        self.thread.join()
