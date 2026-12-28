"""Unit tests for the panoptes Flask server.

These exercise the API and the ``/update_workflow_status`` ingestion path with
the exact payload shapes produced by ``snakemake-logger-plugin-panoptes`` (the
Snakemake 9 replacement for the legacy ``--wms-monitor`` flow).
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict


def _post_event(client, workflow_id: int, message: Dict[str, Any]):
    """Mirror what the logger plugin sends to /update_workflow_status."""
    return client.post(
        "/update_workflow_status",
        data={
            "msg": json.dumps(message),
            "timestamp": time.asctime(),
            "id": workflow_id,
        },
    )


# --------------------------------------------------------------------------- #
# Read-only API
# --------------------------------------------------------------------------- #


def test_service_info_reports_running(client):
    resp = client.get("/api/service-info")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "running"}


def test_about_page_shows_version(client):
    import panoptes

    resp = client.get("/about")
    assert resp.status_code == 200
    assert panoptes.__version__ in resp.get_data(as_text=True)


def test_workflows_is_empty_on_a_fresh_db(client):
    resp = client.get("/api/workflows")
    assert resp.status_code == 200
    assert resp.get_json() == {"count": 0, "workflows": []}


def test_unknown_workflow_is_404(client):
    assert client.get("/api/workflow/999").status_code == 404
    assert client.get("/api/workflow/999/jobs").status_code == 404
    assert client.get("/api/workflow/999/job/1").status_code == 404


# --------------------------------------------------------------------------- #
# Workflow registration (plugin -> /create_workflow)
# --------------------------------------------------------------------------- #


def test_create_workflow_returns_id_and_uuid_name(client):
    resp = client.get("/create_workflow")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert isinstance(payload["id"], int)
    assert isinstance(payload["name"], str) and len(payload["name"]) == 36
    assert payload["status"] == "Running"
    assert payload["jobs_done"] == 0
    assert payload["jobs_total"] == 1


def test_create_workflow_with_workflow_id_uses_it(client):
    payload = client.get("/create_workflow?workflow_id=my-run").get_json()
    assert payload["name"] == "my-run"
    assert payload["status"] == "Running"


def test_create_workflow_same_workflow_id_reuses_a_finished_workflow(client):
    first = client.get("/create_workflow?workflow_id=nightly").get_json()
    _post_event(client, first["id"], {"level": "progress", "done": 3, "total": 3})
    second = client.get("/create_workflow?workflow_id=nightly").get_json()
    assert first["id"] == second["id"]
    # Only one workflow row should exist for that id.
    assert client.get("/api/workflows").get_json()["count"] == 1


def test_create_workflow_workflow_id_reuse_resets_previous_failed_run(client):
    # The restart-after-failure flow (#153/#100): a run fails, the user fixes
    # the problem and re-runs under the same id -> same entry, started fresh.
    wf_id = client.get("/create_workflow?workflow_id=cohort").get_json()["id"]
    _post_event(client, wf_id, {
        "level": "job_info", "jobid": 1, "name": "step",
        "input": [], "output": [],
    })
    _post_event(client, wf_id, {"level": "error"})
    assert client.get(f"/api/workflow/{wf_id}/jobs").get_json()["count"] == 1
    assert client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]["status"] == "Error"

    # Re-running with the same workflow_id reuses the id but clears the prior run.
    reused = client.get("/create_workflow?workflow_id=cohort").get_json()
    assert reused["id"] == wf_id
    assert reused["status"] == "Running"
    assert reused["jobs_done"] == 0
    assert client.get(f"/api/workflow/{wf_id}/jobs").get_json()["count"] == 0


def test_create_workflow_does_not_wipe_a_running_workflow(client):
    # Restart protection (#153): reusing the id of a workflow that still looks
    # live must not reset it -- the new run gets its own suffixed entry, and
    # the (possibly live) original keeps its history.
    original = client.get("/create_workflow?workflow_id=live-run").get_json()
    _post_event(client, original["id"], {
        "level": "job_info", "jobid": 1, "name": "step",
        "input": [], "output": [],
    })

    second = client.get("/create_workflow?workflow_id=live-run").get_json()
    assert second["id"] != original["id"]
    assert second["name"].startswith("live-run-")

    kept = client.get(f"/api/workflow/{original['id']}").get_json()["workflow"]
    assert kept["status"] == "Running"
    assert client.get(f"/api/workflow/{original['id']}/jobs").get_json()["count"] == 1
    assert client.get("/api/workflows").get_json()["count"] == 2


def test_create_workflow_reuses_a_stale_workflow(client):
    # A crashed run sits "Running" until the staleness check flips it; a
    # restart after that reuses the entry instead of piling up suffixed ones.
    wf_id = client.get("/create_workflow?workflow_id=crashed").get_json()["id"]
    _post_event(client, wf_id, {
        "level": "job_info", "jobid": 1, "name": "step",
        "input": [], "output": [],
    })
    _age_workflow(wf_id, hours=72)  # default threshold is 48h

    reused = client.get("/create_workflow?workflow_id=crashed").get_json()
    assert reused["id"] == wf_id
    assert reused["status"] == "Running"
    assert client.get(f"/api/workflow/{wf_id}/jobs").get_json()["count"] == 0
    assert client.get("/api/workflows").get_json()["count"] == 1


def test_create_workflow_reuses_a_cancelled_workflow(client):
    # Cancel-then-restart is the documented way to restart a run that still
    # shows Running (e.g. one interrupted with Ctrl+C).
    wf_id = client.get("/create_workflow?workflow_id=stopped").get_json()["id"]
    client.post(f"/api/workflow/{wf_id}/cancel")

    reused = client.get("/create_workflow?workflow_id=stopped").get_json()
    assert reused["id"] == wf_id
    assert reused["status"] == "Running"
    assert client.get("/api/workflows").get_json()["count"] == 1


def test_create_workflow_legacy_name_param_is_still_accepted(client):
    # Plugins <= 0.2.1 send ?name=; it must map to the same workflow as ?workflow_id=.
    first = client.get("/create_workflow?name=legacy").get_json()
    _post_event(client, first["id"], {"level": "progress", "done": 1, "total": 1})
    second = client.get("/create_workflow?workflow_id=legacy").get_json()
    assert first["name"] == "legacy"
    assert first["id"] == second["id"]
    assert client.get("/api/workflows").get_json()["count"] == 1


# --------------------------------------------------------------------------- #
# Ingestion: same payloads the Snakemake 9 plugin emits
# --------------------------------------------------------------------------- #


def test_job_info_then_job_finished_marks_job_done(client):
    wf = client.get("/create_workflow").get_json()
    wf_id = wf["id"]

    job_info = {
        "level": "job_info",
        "jobid": 1,
        "name": "bwa_map",
        "msg": None,
        "input": ["samples/a.fq"],
        "output": ["a.bam"],
        "log": ["a.log"],
        "wildcards": {"sample": "a"},
        "is_checkpoint": False,
        "shellcmd": "bwa mem ...",
    }
    assert _post_event(client, wf_id, job_info).status_code == 200
    assert _post_event(client, wf_id, {"level": "job_started", "jobs": [1]}).status_code == 200
    assert _post_event(client, wf_id, {"level": "job_finished", "jobid": 1}).status_code == 200

    jobs = client.get(f"/api/workflow/{wf_id}/jobs").get_json()
    assert jobs["count"] == 1
    job = jobs["jobs"][0]
    assert job["name"] == "bwa_map"
    assert job["status"] == "Done"
    assert job["input"] == ["samples/a.fq"]
    assert job["wildcards"] == {"sample": "a"}
    assert job["shell_command"] == "bwa mem ..."


def test_long_rule_names_and_shell_commands_are_stored_in_full(client):
    # These exceed the pre-2.0 VARCHAR columns, which PostgreSQL enforces.
    wf_id = client.get("/create_workflow").get_json()["id"]
    shellcmd = "bwa mem ref.fa " + " ".join(f"sample_{i}.fq" for i in range(60))
    _post_event(client, wf_id, {
        "level": "job_info", "jobid": 1, "name": "align_reads_with_bwa_mem_and_sort",
        "input": [f"samples/sample_{i}.fq" for i in range(60)], "output": ["a.bam"],
        "log": [f"logs/{'x' * 120}.log"], "wildcards": {"sample": "y" * 120},
        "is_checkpoint": False, "shellcmd": shellcmd,
    })
    job = client.get(f"/api/workflow/{wf_id}/jobs").get_json()["jobs"][0]
    assert job["name"] == "align_reads_with_bwa_mem_and_sort"
    assert job["shell_command"] == shellcmd
    assert len(job["input"]) == 60
    assert job["wildcards"] == {"sample": "y" * 120}


def test_progress_event_updates_workflow_counts(client):
    wf_id = client.get("/create_workflow").get_json()["id"]
    assert _post_event(client, wf_id, {"level": "progress", "done": 3, "total": 10}).status_code == 200

    workflow = client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]
    assert workflow["jobs_done"] == 3
    assert workflow["jobs_total"] == 10
    assert workflow["status"] == "Running"


def test_progress_completion_flips_status_to_done(client):
    wf_id = client.get("/create_workflow").get_json()["id"]
    _post_event(client, wf_id, {"level": "progress", "done": 2, "total": 2})

    workflow = client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]
    assert workflow["status"] == "Done"
    assert workflow["completed_at"] is not None


def _post_job(client, wf_id, jobid, name="step"):
    _post_event(client, wf_id, {
        "level": "job_info", "jobid": jobid, "name": name,
        "input": [], "output": [], "log": [], "wildcards": {},
        "is_checkpoint": False,
    })
    _post_event(client, wf_id, {"level": "job_finished", "jobid": jobid})


def test_workflow_success_completes_until_run(client):
    # `snakemake --until` reports the full DAG total (say 14) but only runs a
    # subset, so done never reaches total and the workflow stays Running. The
    # plugin's end-of-run workflow_success event reconciles it to Done using the
    # jobs actually recorded. See issue #154.
    wf_id = client.get("/create_workflow").get_json()["id"]
    _post_job(client, wf_id, 1)
    _post_job(client, wf_id, 2)
    # Snakemake's progress carries the full-DAG total -> stuck Running.
    _post_event(client, wf_id, {"level": "progress", "done": 2, "total": 14})
    assert client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]["status"] == "Running"

    assert _post_event(client, wf_id, {"level": "workflow_success"}).status_code == 200

    workflow = client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]
    assert workflow["status"] == "Done"
    assert workflow["completed_at"] is not None
    # total reflects the jobs that actually ran, not the full DAG.
    assert workflow["jobs_done"] == 2
    assert workflow["jobs_total"] == 2


def test_workflow_success_does_not_override_error(client):
    wf_id = client.get("/create_workflow").get_json()["id"]
    _post_event(client, wf_id, {
        "level": "job_info", "jobid": 1, "name": "step",
        "input": [], "output": [], "log": [], "wildcards": {}, "is_checkpoint": False,
    })
    _post_event(client, wf_id, {"level": "job_error", "jobid": 1})
    assert client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]["status"] == "Error"

    # A late success event must not resurrect a failed workflow to Done.
    _post_event(client, wf_id, {"level": "workflow_success"})
    assert client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]["status"] == "Error"


def test_job_error_flips_workflow_to_error(client):
    wf_id = client.get("/create_workflow").get_json()["id"]
    _post_event(
        client,
        wf_id,
        {
            "level": "job_info",
            "jobid": 2,
            "name": "samtools_sort",
            "input": ["a.bam"],
            "output": ["a.sorted.bam"],
            "log": ["sort.log"],
            "wildcards": {"sample": "a"},
            "is_checkpoint": False,
        },
    )
    _post_event(client, wf_id, {"level": "job_error", "jobid": 2})

    workflow = client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]
    assert workflow["status"] == "Error"
    jobs = client.get(f"/api/workflow/{wf_id}/jobs").get_json()
    assert jobs["jobs"][0]["status"] == "Error"


def test_retried_job_is_not_duplicated(client):
    # Snakemake re-submits a failed job (e.g. --retries 1) by re-emitting a
    # job_info event with the same jobid. The job must be updated in place, not
    # duplicated. See https://github.com/panoptes-organization/panoptes/issues/188
    wf_id = client.get("/create_workflow").get_json()["id"]

    job_info = {
        "level": "job_info",
        "jobid": 7,
        "name": "flaky_rule",
        "input": ["a.in"],
        "output": ["a.out"],
        "log": ["a.log"],
        "wildcards": {"sample": "a"},
        "is_checkpoint": False,
    }

    # First attempt fails.
    assert _post_event(client, wf_id, job_info).status_code == 200
    assert _post_event(client, wf_id, {"level": "job_error", "jobid": 7}).status_code == 200

    # Retry: same jobid is re-submitted and succeeds.
    assert _post_event(client, wf_id, job_info).status_code == 200
    assert _post_event(client, wf_id, {"level": "job_finished", "jobid": 7}).status_code == 200

    jobs = client.get(f"/api/workflow/{wf_id}/jobs").get_json()
    assert jobs["count"] == 1
    job = jobs["jobs"][0]
    assert job["jobid"] == 7
    assert job["status"] == "Done"


def test_shellcmd_message_is_stored_without_crashing(client):
    wf_id = client.get("/create_workflow").get_json()["id"]
    resp = _post_event(
        client,
        wf_id,
        {"level": "shellcmd", "jobid": 1, "msg": "bash -c 'echo hi'"},
    )
    assert resp.status_code == 200


def test_unknown_event_level_is_accepted_silently(client):
    wf_id = client.get("/create_workflow").get_json()["id"]
    # RULEGRAPH / RUN_INFO / DEBUG_DAG etc. — anything we don't map should be a
    # no-op rather than a 5xx.
    resp = _post_event(client, wf_id, {"level": "rulegraph", "rulegraph": {}})
    assert resp.status_code == 200


def test_malformed_msg_returns_400(client):
    # Missing required `msg` field — schema validation should reject it cleanly.
    resp = client.post(
        "/update_workflow_status",
        data={"timestamp": time.asctime(), "id": 1},
    )
    assert resp.status_code == 400
    body = resp.get_json()
    assert "errors" in body


def test_update_status_also_accepts_json_body(client):
    wf_id = client.get("/create_workflow").get_json()["id"]
    resp = client.post(
        "/update_workflow_status",
        json={
            "msg": json.dumps({"level": "progress", "done": 1, "total": 4}),
            "timestamp": time.asctime(),
            "id": wf_id,
        },
    )
    assert resp.status_code == 200
    workflow = client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]
    assert workflow["jobs_done"] == 1
    assert workflow["jobs_total"] == 4


# --------------------------------------------------------------------------- #
# Mutations
# --------------------------------------------------------------------------- #


def test_rename_and_delete_workflow(client):
    wf_id = client.get("/create_workflow").get_json()["id"]
    # Force the workflow out of the "Running" state so delete is permitted.
    _post_event(client, wf_id, {"level": "progress", "done": 1, "total": 1})

    rename = client.put(f"/api/workflow/{wf_id}", json={"name": "my-renamed-wf"})
    assert rename.status_code == 200

    deleted = client.delete(f"/api/workflow/{wf_id}")
    assert deleted.status_code == 204
    assert client.get(f"/api/workflow/{wf_id}").status_code == 404


def test_cannot_delete_running_workflow(client):
    wf_id = client.get("/create_workflow").get_json()["id"]
    resp = client.delete(f"/api/workflow/{wf_id}")
    assert resp.status_code == 403


def test_cancel_then_delete_running_workflow(client):
    # A stuck "Running" workflow (e.g. a dry run or a killed process) can't be
    # deleted directly, but can be cancelled and then deleted. See issue #177.
    wf_id = client.get("/create_workflow").get_json()["id"]

    assert client.delete(f"/api/workflow/{wf_id}").status_code == 403

    cancelled = client.post(f"/api/workflow/{wf_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.get_json()["workflow"]["status"] == "Cancelled"

    assert client.delete(f"/api/workflow/{wf_id}").status_code == 204
    assert client.get(f"/api/workflow/{wf_id}").status_code == 404


def test_cancel_unknown_workflow_is_404(client):
    assert client.post("/api/workflow/999/cancel").status_code == 404


def test_rule_progress_breakdown(client):
    # Per-rule progress powering the workflow-page swimlanes (issue #178).
    from panoptes.routes.api import get_rule_progress

    wf = client.get("/create_workflow").get_json()
    wf_id = wf["id"]

    def job(jobid, name):
        _post_event(client, wf_id, {
            "level": "job_info", "jobid": jobid, "name": name,
            "input": [], "output": [], "log": [], "wildcards": {}, "is_checkpoint": False,
        })

    # rule "map": 3 jobs -> 2 done, 1 error; rule "sort": 1 job still running
    for jid in (1, 2, 3):
        job(jid, "map")
    job(4, "sort")
    _post_event(client, wf_id, {"level": "job_finished", "jobid": 1})
    _post_event(client, wf_id, {"level": "job_finished", "jobid": 2})
    _post_event(client, wf_id, {"level": "job_error", "jobid": 3})

    from panoptes.database import db_session  # queries run in the app context
    with client.application.app_context():
        rules = {r["name"]: r for r in get_rule_progress(wf_id)}

    assert [r for r in rules] == ["map", "sort"]  # sorted by name
    assert rules["map"]["total"] == 3
    assert rules["map"]["done"] == 2
    assert rules["map"]["error"] == 1
    assert rules["map"]["running"] == 0
    assert rules["map"]["done_pct"] == round(200.0 / 3, 2)
    assert rules["sort"]["running"] == 1
    assert rules["sort"]["running_pct"] == 100.0


def test_cli_help_lists_api_endpoints():
    from panoptes._version import __version__
    from panoptes.panoptes import build_parser

    help_text = build_parser().format_help()
    for endpoint in (
        "/api/workflows",
        "/api/workflow/<id>/cancel",
        "/create_workflow",
        "/update_workflow_status",
        "/nextflow/weblog",
        "PANOPTES_STALE_HOURS",
    ):
        assert endpoint in help_text


# --------------------------------------------------------------------------- #
# Stale detection (issue #99: kill -9'd runs stuck as Running)
# --------------------------------------------------------------------------- #


def _age_workflow(wf_id, hours):
    """Backdate a workflow's last-seen timestamp, as if it went silent."""
    from datetime import datetime, timedelta

    from panoptes.database import db_session
    from panoptes.models import Workflows

    wf = db_session.query(Workflows).filter(Workflows.id == wf_id).first()
    wf.updated_at = datetime.now() - timedelta(hours=hours)
    db_session.commit()


def test_silent_running_workflow_is_marked_stale(client):
    wf_id = client.get("/create_workflow").get_json()["id"]
    _age_workflow(wf_id, hours=72)  # default threshold is 48h

    workflow = client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]
    assert workflow["status"] == "Stale"
    # Stale (unlike Running) workflows can be deleted directly.
    assert client.delete(f"/api/workflow/{wf_id}").status_code == 204


def test_recently_active_workflow_is_not_marked_stale(client):
    wf_id = client.get("/create_workflow").get_json()["id"]
    _age_workflow(wf_id, hours=1)

    workflow = client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]
    assert workflow["status"] == "Running"


def test_done_workflow_is_never_marked_stale(client):
    wf_id = client.get("/create_workflow").get_json()["id"]
    _post_event(client, wf_id, {"level": "progress", "done": 1, "total": 1})
    _age_workflow(wf_id, hours=72)

    workflow = client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]
    assert workflow["status"] == "Done"


def test_stale_workflow_revives_on_new_event(client):
    wf_id = client.get("/create_workflow").get_json()["id"]
    _age_workflow(wf_id, hours=72)
    assert client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]["status"] == "Stale"

    # The run was alive after all: any event flips it back to Running...
    _post_event(client, wf_id, {"level": "progress", "done": 1, "total": 5})
    workflow = client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]
    assert workflow["status"] == "Running"
    # ...and it can still complete normally.
    _post_event(client, wf_id, {"level": "progress", "done": 5, "total": 5})
    assert client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]["status"] == "Done"


def test_stale_check_can_be_disabled(client, monkeypatch):
    monkeypatch.setenv("PANOPTES_STALE_HOURS", "0")
    wf_id = client.get("/create_workflow").get_json()["id"]
    _age_workflow(wf_id, hours=1000)

    workflow = client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]
    assert workflow["status"] == "Running"


def test_stale_threshold_is_configurable(client, monkeypatch):
    monkeypatch.setenv("PANOPTES_STALE_HOURS", "2")
    wf_id = client.get("/create_workflow").get_json()["id"]
    _age_workflow(wf_id, hours=3)

    workflow = client.get(f"/api/workflow/{wf_id}").get_json()["workflow"]
    assert workflow["status"] == "Stale"


def test_migration_adds_updated_at_to_legacy_db(tmp_path):
    # Databases created before 1.2.0 lack workflows.updated_at; init_db's
    # migration must add it (and stay idempotent) so upgrades don't crash.
    from sqlalchemy import create_engine, inspect, text

    from panoptes.database import _migrate

    legacy = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with legacy.begin() as conn:
        conn.execute(text(
            "CREATE TABLE workflows (id INTEGER PRIMARY KEY, name VARCHAR(50), "
            "status VARCHAR(30), done INTEGER, total INTEGER, "
            "started_at DATETIME, completed_at DATETIME)"
        ))

    _migrate(legacy)
    columns = {c["name"] for c in inspect(legacy).get_columns("workflows")}
    assert "updated_at" in columns

    _migrate(legacy)  # running it again must be a no-op, not an error


def test_migration_adds_engine_columns_to_pre_2_0_db(tmp_path):
    # 2.0.0 added workflows.engine/external_id (Nextflow support). Existing
    # Snakemake rows keep NULL there and still read back as Snakemake runs.
    from sqlalchemy import create_engine, inspect, text

    from panoptes.database import _migrate

    legacy = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with legacy.begin() as conn:
        conn.execute(text(
            "CREATE TABLE workflows (id INTEGER PRIMARY KEY, name VARCHAR(50), "
            "status VARCHAR(30), done INTEGER, total INTEGER, "
            "started_at DATETIME, completed_at DATETIME, updated_at DATETIME)"
        ))
        conn.execute(text("INSERT INTO workflows (name, status) VALUES ('old', 'Done')"))

    _migrate(legacy)
    columns = {c["name"] for c in inspect(legacy).get_columns("workflows")}
    assert {"engine", "external_id"} <= columns
    _migrate(legacy)

    from panoptes.models import Workflows
    with legacy.connect() as conn:
        row = conn.execute(text("SELECT engine FROM workflows")).one()
    assert row.engine is None
    assert Workflows(name="old").get_workflow()["engine"] == "snakemake"


def test_migration_widens_varchar_job_columns_on_postgresql():
    # Pre-2.0 PostgreSQL databases have VARCHAR job columns that reject long
    # shell commands; _migrate() turns them into TEXT. Only meaningful (and
    # only run) when the suite runs against PostgreSQL (PANOPTES_TEST_DB_URL).
    import pytest
    from sqlalchemy import inspect, text

    from panoptes.database import _migrate, engine

    if engine.dialect.name != "postgresql":
        pytest.skip("VARCHAR lengths are only enforced on PostgreSQL")

    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE workflow_jobs ALTER COLUMN shell_command TYPE VARCHAR(100)"))
    _migrate()
    column = {c["name"]: c for c in inspect(engine).get_columns("workflow_jobs")}["shell_command"]
    assert getattr(column["type"], "length", None) is None


def test_init_db_survives_losing_the_create_all_race(client, monkeypatch):
    # Two gunicorn workers booting on a fresh DB race in create_all(); the
    # loser gets "table ... already exists" but must boot anyway, because the
    # tables it wanted are there - a sibling worker created them (#201).
    from sqlalchemy.exc import OperationalError

    from panoptes import database

    def losing_create_all(bind=None):
        raise OperationalError(
            "CREATE TABLE users (...)", {}, Exception("table users already exists"))

    monkeypatch.setattr(database.Base.metadata, "create_all", losing_create_all)
    database.init_db()  # tables exist (created by conftest): must not raise


def test_init_db_reraises_when_tables_are_truly_missing(monkeypatch):
    # The race recovery must not swallow real failures (locked file, bad
    # permissions): if the tables are genuinely absent, the error is fatal.
    import pytest
    from sqlalchemy import create_engine
    from sqlalchemy.exc import OperationalError

    from panoptes import database

    monkeypatch.setattr(database, "engine", create_engine("sqlite://"))

    def failing_create_all(bind=None):
        raise OperationalError("CREATE TABLE users (...)", {}, Exception("disk I/O error"))

    monkeypatch.setattr(database.Base.metadata, "create_all", failing_create_all)
    with pytest.raises(OperationalError):
        database.init_db()


def test_clean_up_whole_db(client):
    wf_id = client.get("/create_workflow").get_json()["id"]
    _post_event(client, wf_id, {"level": "progress", "done": 1, "total": 1})

    resp = client.delete("/api/workflows/all")
    assert resp.status_code == 200
    assert resp.get_json()["msg"] == "Database clean up is complete"
    assert client.get("/api/workflows").get_json() == {"count": 0, "workflows": []}


def test_requests_release_their_db_connection(client):
    # The threaded dev server runs each request on its own thread, and
    # db_session is thread-local: unless the session is removed at the end of
    # the request, the finished thread's session keeps its pooled connection
    # checked out until the pool is exhausted (#209). It is only returned
    # once the cyclic garbage collector happens to reclaim the session, so
    # keep GC off to make the leak deterministic.
    import gc
    import threading

    from panoptes.app import app as flask_app
    from panoptes.database import engine

    wf_id = client.get("/create_workflow").get_json()["id"]
    baseline = engine.pool.checkedout()

    def request_on_own_thread():
        # A fresh (non-context-preserving) client, so teardown runs as it
        # would for a real request.
        thread_client = flask_app.test_client()
        # Read-only, like the dashboard's polling: nothing commits, so
        # nothing would release the connection by accident.
        thread_client.get(f"/api/workflow/{wf_id}")

    gc_was_enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(5):
            t = threading.Thread(target=request_on_own_thread)
            t.start()
            t.join()
        assert engine.pool.checkedout() == baseline
    finally:
        if gc_was_enabled:
            gc.enable()


def test_suite_uses_its_isolated_db():
    # conftest.py points PANOPTES_DB_URL at a throwaway DB, but that only works
    # if nothing bound the engine before conftest ran. When `import panoptes`
    # eagerly imported the app, the suite silently ran against (and wiped)
    # ./.panoptes.db, and the PostgreSQL CI job actually tested SQLite.
    import os

    from panoptes.database import engine

    assert engine.url.render_as_string(hide_password=False) == os.environ["PANOPTES_DB_URL"]
