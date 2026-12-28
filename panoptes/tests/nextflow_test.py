"""Unit tests for Nextflow support (``POST /nextflow/weblog``).

The payloads mirror what Nextflow's ``nf-weblog`` plugin sends: one JSON object per event, carrying ``runName``/``runId``, a ``trace``
for ``process_*`` events and a ``metadata`` block for run-level events.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

RUN_NAME = "happy_euler"
FIXTURES = Path(__file__).parent / "fixtures" / "nextflow"


def _replay(client, name: str):
    """POST a captured event stream (see fixtures/nextflow/README.md)."""
    events = [json.loads(line) for line in (FIXTURES / f"{name}.jsonl").read_text().splitlines()]
    for event in events:
        assert client.post("/nextflow/weblog", json=event).status_code == 200
    return events


def _event(client, event: str, run_id: str, run_name: str = RUN_NAME,
           trace: Optional[Dict[str, Any]] = None,
           metadata: Optional[Dict[str, Any]] = None):
    payload: Dict[str, Any] = {
        "runName": run_name,
        "runId": run_id,
        "event": event,
        "utcTime": "2026-12-19T10:00:00Z",
    }
    if trace is not None:
        payload["trace"] = trace
    if metadata is not None:
        payload["metadata"] = metadata
    response = client.post("/nextflow/weblog", json=payload)
    assert response.status_code == 200
    return response


def _trace(task_id: int, process: str = "FASTQC", tag: str = "sample1",
           status: str = "SUBMITTED", **extra) -> Dict[str, Any]:
    trace = {
        "task_id": task_id,
        "status": status,
        "hash": f"ab/cdef{task_id:02d}",
        "name": f"{process} ({tag})",
        "process": process,
        "tag": tag,
        "attempt": 1,
        "workdir": f"/data/work/ab/cdef{task_id:02d}1234567890",
        "script": f"\n    fastqc {tag}.fq.gz\n    ",
    }
    trace.update(extra)
    return trace


def _run_metadata(success: Optional[bool] = None) -> Dict[str, Any]:
    workflow: Dict[str, Any] = {"runName": RUN_NAME, "scriptName": "main.nf"}
    if success is not None:
        workflow["success"] = success
    return {"workflow": workflow, "parameters": {}}


def _start(client, run_id=None, run_name=RUN_NAME):
    run_id = run_id or str(uuid.uuid4())
    _event(client, "started", run_id, run_name, metadata=_run_metadata())
    return run_id


def _task(client, run_id, task_id, final_status="COMPLETED", **kwargs):
    for event, status in (("process_submitted", "SUBMITTED"),
                          ("process_started", "RUNNING"),
                          ("process_completed", final_status)):
        _event(client, event, run_id, trace=_trace(task_id, status=status, **kwargs))


def _complete(client, run_id, success=True):
    _event(client, "completed", run_id, metadata=_run_metadata(success))


def _only_workflow(client):
    workflows = client.get("/api/workflows").get_json()
    assert workflows["count"] == 1
    return workflows["workflows"][0]


def _card(title: str) -> str:
    return f'<div class="card-header">{title}</div>'


def _jobs(client, wf_id):
    return client.get(f"/api/workflow/{wf_id}/jobs").get_json()["jobs"]


# --------------------------------------------------------------------------- #
# Replays of real Nextflow runs
# --------------------------------------------------------------------------- #


def test_real_run_with_a_retried_task_ends_done(client):
    events = _replay(client, "success")
    wf = _only_workflow(client)
    assert (wf["name"], wf["engine"]) == (events[0]["runName"], "nextflow")
    assert (wf["status"], wf["jobs_done"], wf["jobs_total"]) == ("Done", 4, 4)

    jobs = _jobs(client, wf["id"])
    assert sorted(job["status"] for job in jobs) == ["Done"] * 4 + ["Error"]
    failed = [job for job in jobs if job["status"] == "Error"][0]
    assert (failed["msg"], failed["wildcards"]["attempt"]) == ("FASTQC (s2)", 1)
    assert sorted({job["name"] for job in jobs}) == ["FASTQC", "MULTIQC"]


def test_real_resumed_run_reuses_the_entry_with_cached_tasks(client):
    first = _replay(client, "success")
    resumed = _replay(client, "resumed")
    assert first[0]["runId"] == resumed[0]["runId"]       # what -resume keeps
    assert first[0]["runName"] != resumed[0]["runName"]   # what it doesn't

    wf = _only_workflow(client)
    assert wf["name"] == first[0]["runName"]
    assert (wf["status"], wf["jobs_done"], wf["jobs_total"]) == ("Done", 4, 4)
    assert all(job["status"] == "Done" for job in _jobs(client, wf["id"]))


def test_real_failed_run_ends_error(client):
    # Nextflow sends `completed` (success false) and then a bare `error`.
    _replay(client, "failed")
    wf = _only_workflow(client)
    assert wf["status"] == "Error"
    assert {job["status"] for job in _jobs(client, wf["id"])} == {"Error"}


# --------------------------------------------------------------------------- #
# A run, start to finish
# --------------------------------------------------------------------------- #


def test_started_event_registers_a_nextflow_workflow(client):
    _start(client)
    wf = _only_workflow(client)
    assert wf["name"] == RUN_NAME
    assert wf["engine"] == "nextflow"
    assert wf["status"] == "Running"


def test_successful_run_ends_done_with_its_tasks(client):
    run_id = _start(client)
    _task(client, run_id, 1, tag="sample1")
    _task(client, run_id, 2, tag="sample2")
    _task(client, run_id, 3, process="MULTIQC", tag="all")
    _complete(client, run_id, success=True)

    wf = _only_workflow(client)
    assert wf["status"] == "Done"
    assert wf["completed_at"] is not None
    assert (wf["jobs_done"], wf["jobs_total"]) == (3, 3)

    jobs = {job["jobid"]: job for job in _jobs(client, wf["id"])}
    assert set(jobs) == {1, 2, 3}
    job = jobs[1]
    assert job["status"] == "Done"
    assert job["name"] == "FASTQC"              # grouped by process ...
    assert job["msg"] == "FASTQC (sample1)"     # ... the task name kept too
    assert job["wildcards"] == {"tag": "sample1", "hash": "ab/cdef01", "attempt": 1}
    assert job["log"] == ["/data/work/ab/cdef011234567890/.command.log"]
    assert job["input"] == [] and job["output"] == []
    assert "fastqc sample1.fq.gz" in job["shell_command"]


def test_pages_show_nextflow_runs_and_tasks(client):
    run_id = _start(client)
    _task(client, run_id, 1)
    wf_id = _only_workflow(client)["id"]

    for url in ("/workflows/", f"/workflow/{wf_id}", f"/searchResults?q={RUN_NAME}"):
        page = client.get(url)
        assert page.status_code == 200
        assert b"Nextflow" in page.data and b"Snakemake" not in page.data
    assert b"progress per process" in client.get(f"/workflow/{wf_id}").data

    page = client.get(f"/workflow/{wf_id}/job/1").get_data(as_text=True)
    for text in ("FASTQC (sample1)", "ab/cdef01", "fastqc sample1.fq.gz", ".command.log",
                 _card("task"), _card("log path"), _card("script")):
        assert text in page
    assert _card("input") not in page and _card("output") not in page


def test_job_api_reports_the_engine(client):
    run_id = _start(client)
    _task(client, run_id, 1)
    wf_id = _only_workflow(client)["id"]
    assert client.get(f"/api/workflow/{wf_id}/job/1").get_json()["jobs"]["engine"] == "nextflow"


def test_rule_progress_groups_tasks_by_process(client):
    from panoptes.routes.api import get_rule_progress

    run_id = _start(client)
    _task(client, run_id, 1, tag="s1")
    _task(client, run_id, 2, tag="s2", final_status="FAILED")
    _task(client, run_id, 3, process="MULTIQC", tag="all")
    wf_id = _only_workflow(client)["id"]

    progress = {rule["name"]: rule for rule in get_rule_progress(wf_id)}
    assert set(progress) == {"FASTQC", "MULTIQC"}
    assert (progress["FASTQC"]["total"], progress["FASTQC"]["done"],
            progress["FASTQC"]["error"]) == (2, 1, 1)


def test_counts_follow_the_tasks_while_running(client):
    run_id = _start(client)
    _event(client, "process_submitted", run_id, trace=_trace(1))
    _event(client, "process_submitted", run_id, trace=_trace(2))
    wf = _only_workflow(client)
    assert (wf["jobs_done"], wf["jobs_total"]) == (0, 2)

    _event(client, "process_completed", run_id, trace=_trace(1, status="COMPLETED"))
    wf = _only_workflow(client)
    assert (wf["jobs_done"], wf["jobs_total"]) == (1, 2)


def test_not_done_until_the_completed_event(client):
    # Every task submitted so far has finished, but Nextflow may still submit
    # more (its DAG grows as channels emit): only `completed` ends the run.
    run_id = _start(client)
    _task(client, run_id, 1)
    _task(client, run_id, 2)
    wf = _only_workflow(client)
    assert (wf["jobs_done"], wf["jobs_total"]) == (2, 2)
    assert wf["status"] == "Running"


# --------------------------------------------------------------------------- #
# Failures
# --------------------------------------------------------------------------- #


def test_failed_task_that_is_retried_does_not_fail_the_run(client):
    # errorStrategy 'retry': the failed attempt and the retry are separate
    # tasks with separate task ids, and the run still succeeds.
    run_id = _start(client)
    _task(client, run_id, 1, final_status="FAILED", attempt=1)
    wf = _only_workflow(client)
    assert wf["status"] == "Running"

    _task(client, run_id, 2, attempt=2)
    _complete(client, run_id, success=True)

    wf = _only_workflow(client)
    assert wf["status"] == "Done"
    # The failed attempt stays visible but doesn't hold progress below 100%.
    assert (wf["jobs_done"], wf["jobs_total"]) == (1, 1)
    statuses = {job["jobid"]: job["status"] for job in _jobs(client, wf["id"])}
    assert statuses == {1: "Error", 2: "Done"}


def test_cached_tasks_count_as_done(client):
    # With weblog.includeCached = true, -resume reports skipped tasks.
    run_id = _start(client)
    _event(client, "process_cached", run_id, trace=_trace(1, status="CACHED"))
    _task(client, run_id, 2)
    _complete(client, run_id)
    wf = _only_workflow(client)
    assert (wf["status"], wf["jobs_done"], wf["jobs_total"]) == ("Done", 2, 2)


def test_error_event_fails_the_run(client):
    run_id = _start(client)
    _task(client, run_id, 1, final_status="FAILED")
    _event(client, "error", run_id, metadata=_run_metadata(False))
    assert _only_workflow(client)["status"] == "Error"

    # The `completed` event that follows doesn't change the outcome.
    _complete(client, run_id, success=False)
    assert _only_workflow(client)["status"] == "Error"


def test_unsuccessful_completed_event_fails_the_run(client):
    # e.g. Ctrl+C: Nextflow still reports `completed`, with success false.
    run_id = _start(client)
    _event(client, "process_submitted", run_id, trace=_trace(1))
    _complete(client, run_id, success=False)
    assert _only_workflow(client)["status"] == "Error"


def test_failed_run_can_be_deleted(client):
    run_id = _start(client)
    _complete(client, run_id, success=False)
    wf_id = _only_workflow(client)["id"]
    assert client.delete(f"/api/workflow/{wf_id}").status_code == 204
    assert client.get("/api/workflows").get_json()["count"] == 0


def test_running_run_is_protected_from_delete_until_cancelled(client):
    run_id = _start(client)
    wf_id = _only_workflow(client)["id"]
    assert client.delete(f"/api/workflow/{wf_id}").status_code == 403

    assert client.post(f"/api/workflow/{wf_id}/cancel").status_code == 200
    # A late event neither revives nor fails the cancelled run.
    _complete(client, run_id, success=True)
    assert _only_workflow(client)["status"] == "Cancelled"
    assert client.delete(f"/api/workflow/{wf_id}").status_code == 204


# --------------------------------------------------------------------------- #
# Run identity: resume, rename, missed events
# --------------------------------------------------------------------------- #


def test_resume_of_a_finished_run_reuses_its_entry(client):
    # Nextflow keeps the runId across -resume (the run name changes).
    run_id = _start(client)
    _task(client, run_id, 1, final_status="FAILED")
    _complete(client, run_id, success=False)
    first = _only_workflow(client)

    _start(client, run_id, run_name="jolly_curie")
    wf = _only_workflow(client)
    assert wf["id"] == first["id"]
    assert wf["name"] == first["name"]
    assert wf["status"] == "Running"
    assert _jobs(client, wf["id"]) == []      # previous attempt's rows cleared


def test_resume_does_not_wipe_a_run_that_still_looks_running(client):
    run_id = _start(client)
    _task(client, run_id, 1)

    _start(client, run_id, run_name="jolly_curie")
    workflows = client.get("/api/workflows").get_json()["workflows"]
    assert len(workflows) == 2
    old, new = sorted(workflows, key=lambda wf: wf["id"])
    assert len(_jobs(client, old["id"])) == 1
    assert new["name"] == "jolly_curie"

    # Later events go to the newer entry.
    _task(client, run_id, 2)
    assert [job["jobid"] for job in _jobs(client, new["id"])] == [2]
    assert len(_jobs(client, old["id"])) == 1


def test_resume_reuses_an_entry_that_went_silent(client):
    # The previous run was killed (kill -9) and never reported back; nobody
    # has looked at it since, so it was never flipped to Stale by a read.
    from datetime import datetime, timedelta

    from panoptes.database import db_session
    from panoptes.models import Workflows

    run_id = _start(client)
    _task(client, run_id, 1)
    wf = db_session.query(Workflows).first()
    wf.updated_at = datetime.now() - timedelta(hours=100)
    db_session.commit()

    _start(client, run_id, run_name="jolly_curie")
    wf = _only_workflow(client)
    assert wf["status"] == "Running"
    assert _jobs(client, wf["id"]) == []


def test_renaming_a_run_does_not_detach_its_events(client):
    run_id = _start(client)
    wf_id = _only_workflow(client)["id"]
    assert client.put(f"/api/workflow/{wf_id}", json={"name": "my analysis"}).status_code == 200

    _task(client, run_id, 1)
    _complete(client, run_id)
    wf = _only_workflow(client)
    assert (wf["id"], wf["name"], wf["status"]) == (wf_id, "my analysis", "Done")


def test_events_without_a_started_event_still_create_the_run(client):
    # e.g. panoptes was (re)started while the run was already going.
    run_id = str(uuid.uuid4())
    _event(client, "process_completed", run_id, trace=_trace(7, status="COMPLETED"))
    wf = _only_workflow(client)
    assert (wf["name"], wf["engine"], wf["status"]) == (RUN_NAME, "nextflow", "Running")
    assert [job["status"] for job in _jobs(client, wf["id"])] == ["Done"]


def test_duplicate_run_names_get_a_suffix(client):
    _start(client)
    _start(client)            # another run, same name, different runId
    names = sorted(wf["name"] for wf in client.get("/api/workflows").get_json()["workflows"])
    assert names[0] == RUN_NAME
    assert names[1].startswith(f"{RUN_NAME}-") and len(names[1]) == len(RUN_NAME) + 9


def test_stale_run_revives_on_the_next_event(client):
    from datetime import datetime, timedelta

    from panoptes.database import db_session
    from panoptes.models import Workflows

    run_id = _start(client)
    wf = db_session.query(Workflows).first()
    wf.updated_at = datetime.now() - timedelta(hours=100)
    db_session.commit()
    assert _only_workflow(client)["status"] == "Stale"

    _task(client, run_id, 1)
    assert _only_workflow(client)["status"] == "Running"


# --------------------------------------------------------------------------- #
# Robustness: nothing an event carries may break a run
# --------------------------------------------------------------------------- #


def test_unknown_events_are_accepted_and_dropped(client):
    run_id = str(uuid.uuid4())
    _event(client, "process_teleported", run_id)
    assert client.get("/api/workflows").get_json()["count"] == 0


def test_events_without_a_run_id_are_dropped(client):
    response = client.post("/nextflow/weblog", json={"event": "started", "runName": "x"})
    assert response.status_code == 200
    assert client.get("/api/workflows").get_json()["count"] == 0


def test_task_without_a_usable_task_id_is_ignored(client):
    run_id = _start(client)
    _event(client, "process_submitted", run_id, trace={"name": "X", "task_id": None})
    _event(client, "process_submitted", run_id, trace={"name": "X", "task_id": "abc"})
    _event(client, "process_submitted", run_id)             # no trace at all
    assert _jobs(client, _only_workflow(client)["id"]) == []


def test_non_json_body_is_rejected(client):
    assert client.post("/nextflow/weblog", data="not json",
                       content_type="text/plain").status_code == 400
    assert client.post("/nextflow/weblog", json=["a", "list"]).status_code == 400


def test_long_names_and_scripts_are_stored_in_full(client):
    # PostgreSQL enforces VARCHAR lengths; these exceed the pre-2.0 columns.
    process = "NFCORE_RNASEQ:RNASEQ:FASTQ_QC_TRIM_FILTER_SETSTRANDEDNESS:FASTQC"
    script = "fastqc " + " ".join(f"reads_{i}.fq.gz" for i in range(100))
    run_id = _start(client, run_name="x" * 80)
    _task(client, run_id, 1, process=process, tag="t" * 200, script=script)

    wf = _only_workflow(client)
    assert len(wf["name"]) == 50              # workflows.name is VARCHAR(50)
    job = _jobs(client, wf["id"])[0]
    assert job["name"] == process
    assert job["shell_command"] == script
    assert job["wildcards"]["tag"] == "t" * 200


# --------------------------------------------------------------------------- #
# Coexistence with Snakemake
# --------------------------------------------------------------------------- #


def test_snakemake_pages_are_unchanged_but_for_the_engine_label(client):
    wf_id = client.get("/create_workflow?workflow_id=rnaseq").get_json()["id"]
    client.post("/update_workflow_status", data={
        "msg": '{"level": "job_info", "jobid": 1, "name": "bwa_map", "input": ["a.fq"], '
               '"output": ["a.bam"], "log": ["a.log"], "wildcards": {"sample": "a"}, '
               '"is_checkpoint": false}',
        "timestamp": "now", "id": wf_id})

    for url in ("/workflows/", f"/workflow/{wf_id}"):
        page = client.get(url).data
        assert b"Snakemake" in page and b"Nextflow" not in page
    assert b"progress per rule" in client.get(f"/workflow/{wf_id}").data

    page = client.get(f"/workflow/{wf_id}/job/1").get_data(as_text=True)
    for text in (_card("input"), "a.fq", _card("output"), "a.bam", _card("log path"), "a.log"):
        assert text in page
    assert _card("task") not in page and _card("script") not in page
    assert client.get(f"/api/workflow/{wf_id}/job/1").get_json()["jobs"]["engine"] == "snakemake"


def test_snakemake_workflows_report_the_snakemake_engine(client):
    wf = client.get("/create_workflow?workflow_id=rnaseq").get_json()
    assert wf["engine"] == "snakemake"
    assert client.get(f"/api/workflow/{wf['id']}").get_json()["workflow"]["engine"] == "snakemake"


def test_snakemake_registration_never_reuses_a_nextflow_run(client):
    run_id = _start(client, run_name="shared")
    _task(client, run_id, 1)
    _complete(client, run_id)          # finished: Snakemake would reuse its own

    snake = client.get("/create_workflow?workflow_id=shared").get_json()
    assert snake["name"].startswith("shared-")
    assert snake["engine"] == "snakemake"

    nextflow = [wf for wf in client.get("/api/workflows").get_json()["workflows"]
                if wf["engine"] == "nextflow"][0]
    assert (nextflow["name"], nextflow["status"]) == ("shared", "Done")
    assert len(_jobs(client, nextflow["id"])) == 1


def test_snakemake_events_cannot_reach_a_nextflow_run_by_name(client):
    # And a Nextflow event never lands on a Snakemake workflow of that name.
    snake = client.get("/create_workflow?workflow_id=happy_euler").get_json()
    run_id = _start(client)               # runName happy_euler too
    _task(client, run_id, 1)

    assert _jobs(client, snake["id"]) == []
    workflows = client.get("/api/workflows").get_json()["workflows"]
    assert {wf["engine"] for wf in workflows} == {"snakemake", "nextflow"}
