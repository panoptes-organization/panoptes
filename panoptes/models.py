from sqlalchemy import Column, Integer, String, Text, ForeignKey, DateTime, Boolean
from panoptes.database import Base
from sqlalchemy.orm import relationship
from datetime import datetime


class User(Base):
    __tablename__ = 'users'
    id = Column(Integer, primary_key=True)
    name = Column(String(50), unique=True)
    email = Column(String(120), unique=True)

    def __init__(self, name=None, email=None):
        self.name = name
        self.email = email

    def __repr__(self):
        return '<User %r>' % self.name


class Workflows(Base):
    __tablename__ = 'workflows'
    id = Column(Integer, primary_key=True)
    name = Column(String(50), unique=True)
    status = Column(String(30), unique=False)
    done = Column(Integer, unique=False)
    total = Column(Integer, unique=False)
    started_at = Column(DateTime)
    completed_at = Column(DateTime)
    updated_at = Column(DateTime)
    # Which workflow engine reports this run: 'snakemake' or 'nextflow'. Rows
    # created before 2.0.0 have NULL here and are Snakemake runs.
    engine = Column(String(20))
    # The engine's own stable run identifier, used to route incoming events to
    # this row independently of its (user-renamable) name. Nextflow: runId.
    # Unused for Snakemake, whose plugin addresses workflows by numeric id.
    external_id = Column(String(100), index=True)

    def __init__(self, name=None, status=None, engine='snakemake', external_id=None):
        self.name = name
        self.status = status
        self.engine = engine
        self.external_id = external_id
        self.done = 0
        self.total = 1
        self.started_at = datetime.now()
        self.updated_at = self.started_at

    def __repr__(self):
        return self

    def get_workflow(self):
        return {"id": self.id,
                "name": self.name,
                "jobs_done": self.done,
                "jobs_total": self.total,
                "status": self.status,
                "started_at": self.started_at,
                "completed_at": self.completed_at,
                "updated_at": self.updated_at,
                "engine": self.engine or 'snakemake',
                }

    def edit_workflow(self, done, total):
        self.done = done
        self.total = total
        if done == total:
            self.status = 'Done'
            self.completed_at = datetime.now()

    def set_counts(self, done, total):
        # Update the job counts without deciding completion. Nextflow grows its
        # DAG as it runs, so "every task submitted so far has finished" does not
        # mean the run is over; Nextflow workflows only become Done on their
        # `completed` event. `total` is kept >= 1 so the progress bar can't
        # divide by zero.
        self.done = done
        self.total = max(total, 1)

    def set_error(self):
        self.status = 'Error'

    def mark_finished(self, done, total):
        # Force a workflow to the Done state, reconciling the job counts. Used
        # when a run finished successfully but never reached done == total, e.g.
        # `snakemake --until` (which reports the full DAG total while only a
        # subset runs). `total` of 0 is ignored so the progress bar can't divide
        # by zero.
        self.status = 'Done'
        self.completed_at = datetime.now()
        if total > 0:
            self.done = done
            self.total = total

    def set_cancelled(self):
        self.status = 'Cancelled'
        self.completed_at = datetime.now()

    def set_stale(self):
        # A Running workflow that has not sent any event for a long time, e.g.
        # because the snakemake process was killed (kill -9) and could not say
        # goodbye. Unlike Cancelled this is not a user action, and it is
        # reversible: a new event flips the workflow back to Running.
        self.status = 'Stale'

    def touch(self):
        self.updated_at = datetime.now()
        if self.status == 'Stale':
            # The run turned out to be alive after all.
            self.status = 'Running'

    def set_not_executed(self):
        self.done = 1
        self.status = 'No Execution'

    def reset(self):
        self.status = 'Running'
        self.done = 0
        self.total = 1
        self.started_at = datetime.now()
        self.completed_at = None
        self.updated_at = self.started_at


class WorkflowMessages(Base):
    __tablename__ = 'workflow_messages'
    # msg holds whole JSON-encoded events, so it is TEXT (see WorkflowJobs).
    id = Column(Integer, primary_key=True)
    wf_id = Column(Integer, ForeignKey('workflows.id'))
    msg = Column(Text, unique=False)
    status = Column(String(30), unique=False)

    wf = relationship("Workflows", foreign_keys=[wf_id])

    def __init__(self, msg=None, status=None, wf_id=1):
        self.wf_id = wf_id
        self.msg = msg
        self.status = status

    def __repr__(self):
        return self

    def get_workflow_json(self):
        return {"id": self.id,
                "workflow": self.name,
                "date": self.date,
                "status": self.status
                }


class WorkflowJobs(Base):
    __tablename__ = 'workflow_jobs'
    # The free-text columns are TEXT: rule/process names, file lists and shell
    # commands routinely exceed any fixed VARCHAR length, which PostgreSQL
    # (unlike SQLite) enforces. Older databases are widened in _migrate().
    id = Column(Integer, primary_key=True)
    jobid = Column(Integer, unique=False)
    wf_id = Column(Integer, ForeignKey('workflows.id'))
    msg = Column(Text, unique=False)
    name = Column(Text, unique=False)
    input = Column(Text, unique=False)
    output = Column(Text, unique=False)
    log = Column(Text, unique=False)
    wildcards = Column(Text, unique=False)
    is_checkpoint = Column(Boolean, unique=False)
    shell_command = Column(Text, unique=False)
    status = Column(String(30), unique=False)
    started_at = Column(DateTime)
    completed_at = Column(DateTime)

    wf = relationship("Workflows", foreign_keys=[wf_id])

    def __init__(self, jobid, wf_id, msg, name, input, output, log, wildcards, is_checkpoint, shell_command=None,
                 status="Running"):
        self.jobid = jobid
        self.wf_id = wf_id
        self.msg = msg
        self.name = name
        self.input = input
        self.output = output
        self.log = log
        self.wildcards = wildcards
        self.is_checkpoint = is_checkpoint
        self.shell_command = shell_command
        self.status = status
        self.started_at = datetime.now()
        self.completed_at = None

    def __repr__(self):
        return self

    def restart(self, msg, name, input, output, log, wildcards, is_checkpoint, shell_command=None):
        """Reset an existing job back to a fresh Running state. Snakemake
        re-emits a job_info event with the same jobid when a failed job is
        re-submitted (e.g. via --retries), so we update the existing row
        instead of inserting a duplicate."""
        self.msg = msg
        self.name = name
        self.input = input
        self.output = output
        self.log = log
        self.wildcards = wildcards
        self.is_checkpoint = is_checkpoint
        self.shell_command = shell_command
        self.status = "Running"
        self.started_at = datetime.now()
        self.completed_at = None

    def get_job_json(self):
        return {"jobid": self.jobid,
                "workflow_id": self.wf_id,
                "msg": self.msg,
                "name": self.name,
                "input": eval(self.input),
                "output": eval(self.output),
                "log": eval(self.log),
                "wildcards": eval(self.wildcards),
                "is_checkpoint": self.is_checkpoint,
                "shell_command": self.shell_command,
                "status": self.status,
                "started_at": self.started_at,
                "completed_at": self.completed_at,
                "engine": (self.wf.engine if self.wf is not None else None) or 'snakemake',
                }

    def job_done(self):
        self.status = "Done"
        self.completed_at = datetime.now()

    def job_error(self):
        self.status = "Error"
        self.completed_at = datetime.now()
