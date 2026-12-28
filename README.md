# ![alt text](panoptes/static/src/img/brand/panoptes.png "panoptes")

[![CI](https://github.com/panoptes-organization/panoptes/actions/workflows/python-package-conda-pip.yml/badge.svg)](https://github.com/panoptes-organization/panoptes/actions/workflows/python-package-conda-pip.yml)
[![PyPI](https://img.shields.io/pypi/v/panoptes-ui.svg)](https://pypi.org/project/panoptes-ui/)
[![Bioconda](https://img.shields.io/conda/vn/bioconda/panoptes-ui.svg)](https://anaconda.org/bioconda/panoptes-ui)
[![Python versions](https://img.shields.io/pypi/pyversions/panoptes-ui.svg)](https://pypi.org/project/panoptes-ui/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE.md)

**👁️ panoptes is a real-time dashboard for [Snakemake](https://snakemake.readthedocs.io/en/stable/) and [Nextflow](https://www.nextflow.io/) workflows** — see every running pipeline, which jobs are done, running, or failed, and drill into any one of them, all from a browser instead of `tail -f` on a log file.

panoptes is a service that can be used by:
- 🧬 Data scientists, bioinformaticians, etc. that want to have a general overview of the progress of their pipelines and the status of their jobs
- 🖥️ Administrations that want to monitor their servers
- 🌐 Web developers that want to integrate the service in bigger web applications

**Supported workflow engines:**
- 🐍 [Snakemake](https://snakemake.readthedocs.io/en/stable/), through the panoptes logger plugin (Snakemake 9) or `--wms-monitor` (older versions) — see [Snakemake 9 support](#snakemake-9-support)
- 🌊 [Nextflow](https://www.nextflow.io/), through its `nf-weblog` plugin — see [Nextflow support](#nextflow-support)

Runs of both engines can be monitored side by side on the same panoptes server.

> ⚠️ **Snakemake 9 users:** the legacy `--wms-monitor` flag was removed upstream.
> Monitoring is now delivered via a logger plugin — see
> [Snakemake 9 support](#snakemake-9-support) below.

## Table of contents

- ⚡ [Quickstart](#quickstart)
- 📦 [Installation](#installation)
  - 💻 [Local](#local)
  - 🐳 [Containers](#containers)
- 🧪 [Run an example workflow](#run-an-example-workflow)
- 🐍 [Snakemake 9 support](#snakemake-9-support)
- 🌊 [Nextflow support](#nextflow-support)
- 🚦 [Workflow statuses](#workflow-statuses)
- 🔌 [panoptes API](#panoptes-api)
- 🤝 [Contribute](#contribute)
- 💬 [Contact](#contact)

## Quickstart

The fastest way to see panoptes running is the published 🐳 container image —
no Python environment to set up:

```bash
docker run -p 5000:5000 ghcr.io/panoptes-organization/panoptes:latest
```

> 🍎 **On macOS**, port 5000 is usually taken by the AirPlay Receiver, and
> http://127.0.0.1:5000 then shows an AirPlay `403` page instead of panoptes.
> Map another port instead, e.g. `docker run -p 5001:5000 ...`, and use
> `5001` in the addresses below.

Then open http://127.0.0.1:5000. From here, point a Snakemake 9 workflow at it
with `--logger panoptes` (see [Snakemake 9 support](#snakemake-9-support)), or
a Nextflow run with its weblog plugin (see [Nextflow support](#nextflow-support)),
to watch a real run come in.

Prefer conda or pip instead? See [Installation](#installation) below for a
persistent, non-throwaway setup.

# Installation

Requirements:
- Python>=3.11
- virtualenv
- [sqlite3](https://www.sqlite.org/download.html)

## Local
### pypi

Create virtual environment
```bash
python3 -m venv venv
```

Activate virtual environment
```bash
source venv/bin/activate
```

Install via pypi
```bash
pip install panoptes-ui
```

### conda

Create conda environment
```bash
conda create --name panoptes -c conda-forge -c bioconda panoptes-ui
```

Activate conda environment
```bash
conda activate panoptes
```

### Source code

Clone repo
```bash
git clone https://github.com/panoptes-organization/panoptes.git
```

Enter repo
```bash
cd panoptes
```

Create virtual environment
```bash
python3 -m venv venv
```

Activate virtual environment
```bash
source venv/bin/activate
```

Install all requirements
```bash
pip install .
```

### Run the server
By default the server binds to `0.0.0.0:5000` — i.e. it listens on **all** network interfaces (open http://127.0.0.1:5000 in your browser) — and generates the sqlite database `.panoptes.db`.

Because `0.0.0.0` means every interface, the server is reachable from other machines on your network (and, on Linux, on any `127.x.x.x` loopback address — the whole `127.0.0.0/8` block is loopback by standard). If you only need local access, restrict it with:
```bash
panoptes --ip 127.0.0.1
```

To use another port, pass `--port` (e.g. `panoptes --port 5001`); on macOS,
port 5000 is usually taken by the AirPlay Receiver.

The running version is shown in the web UI under **About** (and is available programmatically as `panoptes.__version__`).

Environment variables:

| Variable | Default | Description |
| --- | --- | --- |
| `PANOPTES_DB_URL` | `sqlite:///.panoptes.db` | Database URL — any SQLAlchemy-supported database; see [Using PostgreSQL](#using-postgresql-or-another-sqlalchemy-supported-database). |
| `PANOPTES_STALE_HOURS` | `48` | Hours without any event before a `Running` workflow is marked `Stale` (e.g. its Snakemake or Nextflow process was killed and never reported back). Set to `0` to disable. A `Stale` workflow flips back to `Running` if events resume, and can be deleted directly. |

#### Upgrading from 1.x

No manual steps are needed: on startup panoptes adds what 2.0 needs to an
existing database, and existing workflows are shown as Snakemake runs. On
PostgreSQL, the free-text job columns are also widened to `TEXT`, so long rule
names, file lists and shell commands are no longer rejected.

#### Using PostgreSQL (or another SQLAlchemy-supported database)

SQLite is the zero-setup default, but panoptes talks to its database purely
through SQLAlchemy, so `PANOPTES_DB_URL` can point at a PostgreSQL server
instead:

```bash
pip install 'panoptes-ui[postgres]'   # pulls the psycopg2 driver
export PANOPTES_DB_URL='postgresql+psycopg2://user:password@dbhost:5432/panoptes'
panoptes
```

When to prefer PostgreSQL over the default SQLite file:

- **Containers** — state lives outside the container, so restarts and
  redeployments keep the history without volume mounts.
- **HPC / network filesystems** — SQLite relies on file locking that is
  unreliable on NFS; if the panoptes working directory is on network storage,
  use PostgreSQL.
- **Several gunicorn workers or panoptes instances** — PostgreSQL handles
  concurrent writers natively instead of serializing on a file lock.

The full test suite runs against a real PostgreSQL in CI, so this stays
supported. Other SQLAlchemy-supported databases (e.g. MySQL/MariaDB) are
expected to work the same way but are not exercised by CI.

Installing via conda or using the biocontainer instead of pip? The bioconda
package (and therefore the container image) ships the `psycopg2` driver from
recipe version 1.6.0 onward, so `PANOPTES_DB_URL` can point at PostgreSQL out
of the box — which pairs naturally with running the container against an
external database instead of mounting volumes for SQLite.

#### Using the development server
```bash
panoptes
```

#### Using a WSGI server
Install all necessary packages (see above), plus a WSGI server (e.g. [gunicorn](https://gunicorn.org/) or [waitress](https://docs.pylonsproject.org/projects/waitress/en/latest/)), and run the server:
```bash
gunicorn --access-logfile logs/access.log --error-logfile logs/error.log --timeout 120 --bind :5000 panoptes.app:app
```

## Containers
### Docker

Requirements:
- docker

Pull the image that is automatically built from bioconda. Replace `<tag>` with a release from the list of available tags: https://quay.io/repository/biocontainers/panoptes-ui?tab=tags
```
docker pull quay.io/biocontainers/panoptes-ui:<tag>
```

Then run the container with:

```bash
docker run -p 5000:5000 -it quay.io/biocontainers/panoptes-ui:<tag> panoptes
```

On Apple Silicon Macs, Docker prints a warning that the image is built for
`linux/amd64`: that's expected, and the image runs under emulation (add
`--platform linux/amd64` to the command to silence it).

> Note: In this case the database is stored inside the container, so every
> time you restart the server the database will be empty. To keep it, mount a
> folder from the host and point `PANOPTES_DB_URL` at a file in it:
>
> ```bash
> docker run -p 5000:5000 -it \
>   -v "$PWD/panoptes-data:/data" \
>   -e PANOPTES_DB_URL='sqlite:////data/panoptes.db?check_same_thread=False' \
>   quay.io/biocontainers/panoptes-ui:<tag> panoptes
> ```
>
> Or use PostgreSQL (see [Using PostgreSQL](#using-postgresql-or-another-sqlalchemy-supported-database)).

### Docker compose

Requirements:
- docker
- docker-compose

Build
```bash
docker-compose build
```

Run
```bash
docker-compose up -d
```

Server should run on: http://127.0.0.1:8000

Stop
```bash
docker-compose down
```

### Singularity

You can also deploy the server with singularity. To do so pull the image with singularity. Replace `<tag>` with a release from the list of available tags: https://quay.io/repository/biocontainers/panoptes-ui?tab=tags

```bash
singularity pull docker://quay.io/biocontainers/panoptes-ui:<tag>
```

This saves the image as `panoptes-ui_<tag>.sif`. Then start the server with:
```bash
singularity exec panoptes-ui_<tag>.sif panoptes
```

Singularity runs in your current directory by default, so the database
`.panoptes.db` is written there and kept between runs.

# Run an example workflow

A small reference pipeline (samtools sort/index → htseq-count → merge across
four samples) that already wires up `--logger panoptes` lives at
[snakemake_example_workflow](https://github.com/panoptes-organization/snakemake_example_workflow).
Follow the instructions there to exercise this server end-to-end.

The same pipeline, on the same data, is available for Nextflow at
[nextflow_example_workflow](https://github.com/panoptes-organization/nextflow_example_workflow),
configured to report to panoptes through `nf-weblog`.

Both examples have switches that make one job fail once and be retried, or
fail for good, to see how panoptes shows retried and failed runs.

# Snakemake 9 support

Starting with Snakemake 9, the `--wms-monitor` flag that older panoptes versions
relied on has been removed. Monitoring is instead delivered through
[logger plugins](https://snakemake.readthedocs.io/en/stable/executing/monitoring.html).

To stream events from a Snakemake 9 workflow to panoptes, install the companion
logger plugin with either pip or conda:

```bash
pip install snakemake-logger-plugin-panoptes
# or
conda install -c conda-forge -c bioconda snakemake-logger-plugin-panoptes
```

Then pass `--logger panoptes` to Snakemake:

```bash
snakemake \
    --cores 1 \
    --logger panoptes \
    --logger-panoptes-address http://127.0.0.1:5000
```

### Re-runs under a stable id

By default every invocation registers a **new** workflow in panoptes. If you
want re-runs of the same pipeline to show up as the *same* workflow — e.g. a
run fails halfway, you fix the problem and resume — give it a stable id:

```bash
snakemake \
    --cores 1 \
    --logger panoptes \
    --logger-panoptes-address http://127.0.0.1:5000 \
    --logger-panoptes-workflow-id my-pipeline
```

When a run starts with an id panoptes already knows, the existing workflow
entry is reset and reused instead of a second entry being created, so the
dashboard tracks the latest state of that pipeline under one entry.

**Restart protection:** the entry is only reset when the previous run is in a
finished state (`Done`, `Error`, `Cancelled`, `Stale`, …). A run interrupted
with Ctrl+C or failed mid-way ends up as `Error`, so the normal
fail-fix-restart cycle just works. But if the previous run still shows
`Running` — either it is genuinely alive, or its process was killed hard
(`kill -9`) and never got to report — panoptes will not wipe its history:
the new run is tracked under a fresh entry with a random suffix (e.g.
`my-pipeline-1a2b3c4d`) instead. To restart under the original id in that
case, first cancel the stuck entry (the ban button in the UI, or
`POST /api/workflow/<id>/cancel`) and then re-run — mirroring the
cancel-before-delete rule.

The plugin lives in its own repository:
[panoptes-organization/snakemake-logger-plugin-panoptes](https://github.com/panoptes-organization/snakemake-logger-plugin-panoptes).
It registers a workflow with panoptes via `GET /create_workflow` on the first
event and then translates Snakemake's `LogEvent` records (`JOB_INFO`,
`JOB_STARTED`, `JOB_FINISHED`, `JOB_ERROR`, `SHELLCMD`, `PROGRESS`, `ERROR`,
`RUN_INFO`) into the JSON payloads that panoptes' `/update_workflow_status`
endpoint already understands. When a run ends without error, the plugin also
emits a `workflow_success` event so panoptes can mark the workflow `Done` even
when Snakemake never reported `done == total` — e.g. with `--until`, where the
reported total is the whole DAG but only a subset actually runs.

Workflows orchestrated by Snakemake &lt; 9 continue to work unchanged via the
legacy `--wms-monitor http://<host>:<port>` flag.

## Using panoptes via the Snakemake Python API

If you drive Snakemake programmatically instead of via the CLI, enable the
panoptes logger by passing the plugin's settings in
`OutputSettings.log_handler_settings` — the API equivalent of
`--logger panoptes --logger-panoptes-address ...`:

```python
from pathlib import Path

from snakemake.api import SnakemakeApi
from snakemake.settings.types import OutputSettings, ResourceSettings
from snakemake_logger_plugin_panoptes import LogHandlerSettings

panoptes_settings = LogHandlerSettings(
    address="http://127.0.0.1:5000",  # where the panoptes server runs
    workflow_id="my-workflow",        # optional: stable id, so re-runs reuse
                                      # the same workflow entry in panoptes
)

with SnakemakeApi(
    OutputSettings(
        log_handler_settings={"panoptes": panoptes_settings},
    )
) as snakemake_api:
    workflow_api = snakemake_api.workflow(
        resource_settings=ResourceSettings(cores=2),
        snakefile=Path("Snakefile"),
    )
    dag_api = workflow_api.dag()
    dag_api.execute_workflow()
```

Requires `snakemake>=9` and `snakemake-logger-plugin-panoptes` (see above) in
the same environment. Everything else (workflow registration, per-job events,
end-of-run success reporting) behaves exactly as with the CLI flags.

# Nextflow support

Nextflow reports a run to an HTTP endpoint through its
[`nf-weblog`](https://github.com/nextflow-io/nf-weblog) plugin, which Nextflow
fetches by itself, so there is nothing to install on the Nextflow side: point
the plugin at panoptes'
`/nextflow/weblog` endpoint in your `nextflow.config`:

```groovy
plugins {
  id 'nf-weblog'
}

weblog {
  enabled = true
  url = 'http://127.0.0.1:5000/nextflow/weblog'
  includeCached = true
}
```

and run your pipeline as usual:

```bash
nextflow run main.nf
```

The settings can also live in a
separate file passed with `nextflow run main.nf -c panoptes.config`, which
leaves the pipeline's own configuration untouched. On Nextflow versions that
still have the `-with-weblog` command-line option, the plugin configuration can
be replaced by `nextflow run main.nf -with-weblog http://127.0.0.1:5000/nextflow/weblog`.

To try it with a ready-made pipeline, use
[nextflow_example_workflow](https://github.com/panoptes-organization/nextflow_example_workflow),
which is already configured this way.

### How a Nextflow run appears in panoptes

- **Workflow:** each run appears under its Nextflow run name (e.g.
  `happy_euler`), labelled *Nextflow* in the **Engine** column. Renaming it in
  panoptes does not affect how later events are matched to it.
- **Jobs:** every task is a job. Tasks are grouped by process in the
  per-process progress breakdown, and a job's page shows the task name, tag,
  hash, attempt, the path of its `.command.log` and its script.
- **Progress:** Nextflow discovers tasks as the run goes, so the job counts
  reflect the tasks submitted so far rather than a fixed total.
- **Completion:** the workflow becomes `Done` when Nextflow reports that the
  run succeeded, and `Error` when it reports that the run failed (including a
  run interrupted with Ctrl+C).
- **Failed tasks:** a failed task is shown as an `Error` job, but it fails the
  workflow only if the run itself fails: with `errorStrategy 'retry'` or
  `'ignore'` the run carries on, and each retry appears as a job of its own.
  Failed attempts of a run that succeeds don't count towards its progress.

### Resumed runs

A run restarted with `-resume` keeps its Nextflow session, and panoptes
tracks it under the same workflow entry, reset to a clean state, as long as
the previous run is finished (`Done`, `Error`, `Cancelled` or `Stale`). The
entry keeps its name. If the previous run still shows `Running`, its history
is kept and the resumed run gets an entry of its own, as with
[Snakemake re-runs](#re-runs-under-a-stable-id).

Tasks that `-resume` skips are reported because of `includeCached = true` in
the `weblog` block above, and appear as `Done` jobs; without it, they are left
out of the resumed run.

### Notes

- Cancelling a Nextflow workflow in panoptes marks it `Cancelled` so it can be
  deleted, but it does not stop the Nextflow process.
- panoptes does not check the plugin's optional `basicToken` setting. If the
  server is reachable by others, keep it on a trusted network or behind an
  authenticating reverse proxy.
- If panoptes is restarted during a run, the run carries on in panoptes with
  its next event; events sent while panoptes was down are not recorded.

# Workflow statuses

| Status | Meaning |
| --- | --- |
| 🔵 `Running` | The workflow is registered and events are arriving. |
| ✅ `Done` | Snakemake: all jobs finished (`done == total`), or the plugin reported end-of-run success (e.g. `--until` runs). Nextflow: the run reported success. |
| ❌ `Error` | Snakemake: a job or the workflow reported an error. Nextflow: the run reported failure. |
| 🚫 `Cancelled` | Explicitly cancelled via `POST /api/workflow/<id>/cancel`. |
| 💤 `Stale` | No events for more than `PANOPTES_STALE_HOURS` (default 48h) — the Snakemake or Nextflow process was probably killed. Reverts to `Running` if events resume. |
| ⚪ `No Execution` | Snakemake reported there was nothing to be done. |

The web pages poll the JSON API every few seconds and refresh automatically when the data changes, so a dashboard left open tracks running workflows without manual reloads. A workflow page also shows a **per-rule progress breakdown** (per process, for Nextflow) below the overall progress bar, so a run with hundreds of jobs but few rules stays legible at a glance.

# panoptes API

Panoptes provides the following API endpoints:

Endpoint | Method | Description 
-- | -- | --
`/api/service-info` | `GET` | Server status
`/api/workflows` | `GET` | Get all workflows
`/api/workflow/<workflow-id>` | `GET` | Get workflow status
`/api/workflow/<workflow-id>/jobs` | `GET` | Get all jobs of a workflow
`/api/workflow/<workflow-id>/job/<job-id>` | `GET` | Get job status
`/api/workflow/<workflow-id>` | `PUT` | Rename a workflow  <br>  Expects a dictionary with new name <br> (e.g. `{'name': 'my new workflow name'}`)
`/api/workflow/<workflow-id>/cancel` | `POST` | Cancel a workflow (sets its status to `Cancelled`). Use this to move a workflow that is stuck as `Running` (e.g. a dry run, or a process killed with `kill -9`) into a deletable state.
`/api/workflow/<workflow-id>` | `DELETE` | Delete a workflow. A workflow that is still `Running` is protected and returns `403`; cancel it first via the endpoint above.
`/api/workflows/all` | `DELETE` | Clean up database (deletes all workflows, including running ones)

Workflows and jobs carry an `engine` field: `snakemake` or `nextflow`.

The following endpoints are used by Snakemake (through the logger plugin, or `--wms-monitor`):

Endpoint | Method | Description 
-- | -- | --
`/api/service-info` | `GET` | Server status (same as above)
`/create_workflow` | `GET` | Get a unique id/name str(uuid.uuid4()) for each workflow
`/update_workflow_status` | `POST` | Panoptes receives a dictionary from snakemake that contains: <br> - A log message dictionary (JSON-encoded) <br> - The current timestamp <br> - The unique id/name of the workflow. <br> (e.g. `{'msg': json.dumps(message), 'timestamp': time.asctime(), 'id': id}`)

The following endpoint is used by Nextflow (through the `nf-weblog` plugin):

Endpoint | Method | Description
-- | -- | --
`/nextflow/weblog` | `POST` | Receives one weblog event (a JSON object) per request. The workflow is registered by its first event; no separate registration call is needed.

# Contribute

Please see the [Contributing instructions](CONTRIBUTING.md).

## CI server

Changes on master (and pull requests against it) trigger a [GitHub Actions](https://github.com/panoptes-organization/panoptes/actions) build that runs the test suite and live end-to-end runs of the Snakemake and Nextflow example workflows (a successful, a retried and a failing run of each).

# Contact

In case the [issues section](https://github.com/panoptes-organization/panoptes/issues) is not enough for you, you can also contact us via [discord](https://discord.gg/vMcZCVZ)
