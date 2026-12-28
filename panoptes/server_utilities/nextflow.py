"""Ingestion of Nextflow weblog events.

Nextflow's ``nf-weblog`` plugin reports a run to the HTTP endpoint set as
``weblog.url`` in ``nextflow.config`` (``-with-weblog <url>`` on Nextflow
versions that still have that flag) by POSTing one JSON object per event::

    {"runName": "happy_euler", "runId": "<uuid>", "event": "process_completed",
     "utcTime": "...", "trace": {...}, "metadata": {...}}

``trace`` is present on ``process_*`` events and describes one task;
``metadata`` is present on ``started`` and ``completed`` and describes the
whole run. ``process_cached`` is only sent with ``weblog.includeCached = true``.

This module maps those events onto the same models the Snakemake ingestion
(:func:`panoptes.server_utilities.db_queries.maintain_jobs`) uses, but keeps its
own dispatcher because the engines differ in two important ways:

* A failed task does not fail the run: with ``errorStrategy 'retry'`` or
  ``'ignore'`` Nextflow carries on, and a retry is a new task with a new
  ``task_id``. A failed task therefore only marks its own job as ``Error``; the
  workflow becomes ``Error`` on the ``error`` event or an unsuccessful
  ``completed`` event.
* There is no fixed total: the task graph grows as channels emit, so the
  workflow is only ``Done`` on a successful ``completed`` event, never because
  every task submitted so far has finished.

Like ``maintain_jobs``, ingestion never raises on an event it does not
understand: it is dropped and the run carries on.
"""

import uuid

from panoptes.database import db_session
from panoptes.models import Workflows, WorkflowJobs
from panoptes.server_utilities.db_queries import reconcile_stale_workflows, reset_db_workflow

ENGINE = 'nextflow'

# Events that may create a workflow when its `started` event was missed, e.g.
# because panoptes was (re)started while the run was already going.
_RUN_EVENTS = {
    'started',
    'process_submitted',
    'process_started',
    'process_completed',
    'process_cached',
    'error',
    'completed',
}

# Nextflow task status -> panoptes job status. Anything not listed (SUBMITTED,
# RUNNING, ...) leaves the job Running.
_TASK_STATUS = {
    'COMPLETED': 'Done',
    'CACHED': 'Done',
    'FAILED': 'Error',
    'ABORTED': 'Error',
}

_NAME_LENGTH = Workflows.__table__.c.name.type.length


def ingest_weblog_event(payload):
    """Apply one weblog event to the database.

    Returns ``True`` if the event was understood and ``False`` if it was
    dropped (unknown event, or no ``runId`` to attribute it to).
    """
    if not isinstance(payload, dict):
        return False
    event = payload.get('event')
    run_id = payload.get('runId')
    if not run_id or event not in _RUN_EVENTS:
        return False
    run_id = str(run_id)
    run_name = payload.get('runName')

    if event == 'started':
        # Like /create_workflow: let a long-silent Running entry become Stale
        # first, so resuming a run that was killed can still reuse its entry.
        reconcile_stale_workflows()
    wf = _find_run(run_id)
    if event == 'started':
        wf = _start_run(wf, run_id, run_name)
    elif wf is None:
        wf = _create_run(run_id, run_name)

    # Every event is a sign of life (see Workflows.touch).
    wf.touch()

    if event.startswith('process_'):
        _handle_task(wf, event, payload.get('trace') or {})
    elif event == 'error':
        if wf.status == 'Running':
            wf.set_error()
    elif event == 'completed':
        _handle_completed(wf, payload.get('metadata') or {})

    db_session.commit()
    return True


def _find_run(run_id):
    # Several rows can share a runId when a run was resumed while its previous
    # entry still looked Running (see _start_run); events go to the newest.
    return Workflows.query.filter(Workflows.engine == ENGINE)\
        .filter(Workflows.external_id == run_id)\
        .order_by(Workflows.id.desc()).first()


def _start_run(wf, run_id, run_name):
    # Nextflow keeps the runId across `-resume`, so a resumed run finds the
    # entry of the run it resumes. Mirror the Snakemake re-registration rules:
    # reuse a finished (or Stale) entry from a clean state, but never wipe one
    # that still looks Running; that run gets an entry of its own instead.
    if wf is None or wf.status == 'Running':
        return _create_run(run_id, run_name)
    reset_db_workflow(wf.id)
    return wf


def _create_run(run_id, run_name):
    wf = Workflows(_unique_name(run_name), 'Running',
                   engine=ENGINE, external_id=run_id)
    db_session.add(wf)
    db_session.flush()
    return wf


def _unique_name(run_name):
    base = (str(run_name) if run_name else str(uuid.uuid4()))[:_NAME_LENGTH]
    name = base
    while Workflows.query.filter(Workflows.name == name).first() is not None:
        name = f"{base[:_NAME_LENGTH - 9]}-{uuid.uuid4().hex[:8]}"
    return name


def _handle_task(wf, event, trace):
    try:
        task_id = int(trace.get('task_id'))
    except (TypeError, ValueError):
        return

    job = WorkflowJobs.query.filter(WorkflowJobs.wf_id == wf.id)\
        .filter(WorkflowJobs.jobid == task_id).first()
    fields = _job_fields(trace)
    if job is None:
        # process_started / process_completed can arrive without a recorded
        # process_submitted (missed events, cached tasks): create the job then.
        job = WorkflowJobs(task_id, wf.id, *fields)
        db_session.add(job)
    elif event == 'process_submitted':
        job.restart(*fields)

    if event == 'process_cached':
        # A task skipped by -resume because its result was already there.
        job.job_done()
    elif event == 'process_completed':
        status = _TASK_STATUS.get(str(trace.get('status', '')).upper())
        if status == 'Done':
            job.job_done()
        elif status == 'Error':
            job.job_error()

    db_session.flush()
    wf.set_counts(*_job_counts(wf.id))


def _job_fields(trace):
    """WorkflowJobs fields from a task trace, in WorkflowJobs.restart order.

    Nextflow has no input/output file lists or wildcards in its trace; the
    task's tag, hash and attempt take the wildcards' place, and the task's
    work directory log the log's. Stored with repr() like the Snakemake path,
    since WorkflowJobs.get_job_json() reads them back with eval().
    """
    wildcards = {key: trace[key] for key in ('tag', 'hash', 'attempt')
                 if trace.get(key) not in (None, '', '-')}
    workdir = trace.get('workdir')
    log = [f"{workdir.rstrip('/')}/.command.log"] if workdir else []
    return (
        trace.get('name'),                 # msg: the task name, e.g. "FASTQC (s1)"
        trace.get('process') or trace.get('name') or '',  # name: the process
        repr([]),                          # input
        repr([]),                          # output
        repr(log),                         # log
        repr(wildcards),                   # wildcards
        False,                             # is_checkpoint
        trace.get('script'),               # shell_command
    )


def _job_counts(wf_id):
    jobs = WorkflowJobs.query.filter(WorkflowJobs.wf_id == wf_id)
    return jobs.filter(WorkflowJobs.status == 'Done').count(), jobs.count()


def _handle_completed(wf, metadata):
    success = (metadata.get('workflow') or {}).get('success')
    if wf.status != 'Running' or success is None:
        # Already terminal (an `error` event came first, or the user cancelled
        # it), or an outcome we can't read: leave the workflow as it is.
        return
    if success:
        # Failed attempts of a run that succeeded were retried or ignored
        # (errorStrategy): they stay listed as Error jobs but don't count
        # towards the run's progress, which would otherwise end below 100%.
        done, total = _job_counts(wf.id)
        failed = WorkflowJobs.query.filter(WorkflowJobs.wf_id == wf.id)\
            .filter(WorkflowJobs.status == 'Error').count()
        wf.mark_finished(done, total - failed)
    else:
        wf.set_error()
