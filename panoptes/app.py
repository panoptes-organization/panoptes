import traceback
import uuid

import humanfriendly
from flask import Flask, request, render_template, send_from_directory, jsonify
from functools import wraps, update_wrapper
from datetime import datetime
from flask import make_response

from panoptes import __version__
from panoptes.database import init_db, db_session
from panoptes.models import Workflows
from panoptes.routes import *
from panoptes.schema_forms import SnakemakeUpdateForm
from panoptes.server_utilities.db_queries import maintain_jobs, get_db_workflow_by_name, reset_db_workflow, reconcile_stale_workflows
from panoptes.server_utilities.nextflow import ingest_weblog_event

app = Flask(__name__, template_folder="static/src/")
app.config['TEMPLATES_AUTO_RELOAD'] = True
app.register_blueprint(routes)
app.jinja_env.globals.update(get_jobs=get_jobs)
app.jinja_env.globals.update(get_job=get_job)
app.jinja_env.globals.update(get_rule_progress=get_rule_progress)
app.jinja_env.globals.update(version=__version__)

init_db()


@app.teardown_appcontext
def shutdown_session(exception=None):
    # db_session is thread-local and the dev server runs each request on its
    # own thread: without this, every finished request's session keeps its
    # pooled connection checked out until the pool is exhausted (#209).
    db_session.remove()


# you can add @nocache in any endpoint to disable caching
def nocache(view):
    @wraps(view)
    def no_cache(*args, **kwargs):
        response = make_response(view(*args, **kwargs))
        response.headers['Last-Modified'] = datetime.now()
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, post-check=0, pre-check=0, max-age=0'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '-1'
        return response

    return update_wrapper(no_cache, view)

@app.route('/')
def index():
    wf = [w.get_workflow() for w in get_db_workflows()]
    info = {
        'workflows': len(wf),
        'completed': sum([1 if w['status'] == 'Done' else 0 for w in wf]),
        'jobs_done': sum([w['jobs_done'] if w['jobs_done'] else 0 for w in wf]),
        'jobs_total': sum([w['jobs_total'] if w['jobs_total'] else 0 for w in wf]),
    }
    return render_template("index.html", info=info)


@app.route('/workflows/')
@nocache
def workflows_page():
    workflows = [w.get_workflow() for w in get_db_workflows()]
    return render_template('workflows.html', workflows=workflows)


@app.route('/about')
def about():
    return render_template('about.html')


@app.route('/contribute')
def contribute():
    return render_template('contribute.html')


@app.route('/searchResults')
@nocache
def search_results():
    userinput = request.args.get('q')
    workflows = [w.get_workflow() for w in get_db_workflows()]
    filteredworkflows = [w for w in workflows if userinput in w['name']]
    alljobs = []
    for wf in workflows:
        jobs = [j.get_job_json() for j in get_db_jobs(wf['id'])]
        filteredjobs = [j for j in jobs if userinput in j['name']]
        alljobs.extend(filteredjobs)

    return render_template('searchResults.html', workflows=filteredworkflows, alljobs=alljobs)


@app.route('/workflow/<id>', methods=['GET'])
@nocache
def get_status(id):
    try:
        workflow = get_db_workflows_by_id(id).get_workflow()

        if workflow:
            return render_template('workflow.html', workflow=workflow)
        else:
            return render_template('404.html')

    except:
        traceback.print_exc()
        return render_template('404.html')


@app.route('/workflow/<wf_id>/job/<job_id>', methods=['GET'])
def get_job_status(wf_id, job_id):
    return render_template('job.html', job=get_job(wf_id, job_id))


@app.route('/create_workflow', methods=['GET'])
def create_workflow():
    try:
        # Accept `workflow_id` (current) or the older `name` (back-compat with
        # snakemake-logger-plugin-panoptes <= 0.2.1) as the stable identifier.
        workflow_id = request.args.get('workflow_id') or request.args.get('name')
        if workflow_id:
            # Give a long-silent "Running" workflow the chance to become Stale
            # first, so restarting after a crash can still reuse its entry
            # (Stale, unlike Running, is not protected below).
            reconcile_stale_workflows()
            existing = get_db_workflow_by_name(workflow_id)
            if existing is not None:
                if existing.status == 'Running' or existing.engine == 'nextflow':
                    # Restart protection (#153): never wipe a workflow that
                    # still looks live — reusing its id here would silently
                    # delete the run's history, and if it *is* live (an id
                    # collision or a double start) both runs' events would
                    # interleave into one row. Track the new run under its own
                    # suffixed entry instead. To restart under the original
                    # id, cancel the old run first
                    # (POST /api/workflow/<id>/cancel), mirroring the
                    # cancel-before-delete rule. A Nextflow run that happens
                    # to share the name is never reused either: it belongs to
                    # another engine's run.
                    workflow_id = f"{workflow_id}-{uuid.uuid4().hex[:8]}"
                else:
                    # Terminal (Done/Error/Cancelled/No Execution) or Stale:
                    # reset the entry so the re-run starts from a clean state
                    # under the same id.
                    reset_db_workflow(existing.id)
                    return existing.get_workflow()
        w = Workflows(workflow_id or str(uuid.uuid4()), "Running")
        db_session.add(w)
        db_session.commit()

        return w.get_workflow()
    except:
        traceback.print_exc()
        return render_template('404.html')


@app.route('/update_workflow_status', methods=['POST'])
def update_status():
    # Snakemake's legacy --wms-monitor used form-encoded bodies; the Snakemake 9
    # logger plugin (snakemake-logger-plugin-panoptes) does the same, but other
    # clients may send JSON, so accept either.
    payload = request.get_json(silent=True) or request.form

    update_form = SnakemakeUpdateForm()
    errors = update_form.validate(payload)
    if errors:
        return jsonify({"errors": errors}), 400

    r = update_form.load(payload)
    try:
        maintain_jobs(msg=r["msg"], wf_id=r["id"])
    except Exception:
        # Don't fail the whole pipeline on a single unparseable event — log it
        # server-side and keep going.
        traceback.print_exc()
    return "ok"


@app.route('/nextflow/weblog', methods=['POST'])
def nextflow_weblog():
    # Target of Nextflow's nf-weblog plugin (`weblog.url` in nextflow.config;
    # `-with-weblog <url>` on Nextflow versions that still have it). It sends
    # one JSON event per request and ignores the response, so anything that
    # parses as JSON gets a 200: an event panoptes can't use is dropped rather
    # than reported as an error.
    payload = request.get_json(silent=True, force=True)
    if not isinstance(payload, dict):
        return jsonify({"errors": {"body": "expected a JSON object"}}), 400
    try:
        ingest_weblog_event(payload)
    except Exception:
        db_session.rollback()
        traceback.print_exc()
    return "ok"


@app.route('/vendor/<path:path>')
def send_vendor(path):
    return send_from_directory('static/vendor', path)


@app.route('/node_modules/<path:path>')
def send_node_modules_charts(path):
    return send_from_directory('static/node_modules', path)


@app.route('/<path:path>')
def send_js(path):
    return send_from_directory('static/src', path)


@app.template_filter('formatdatetime')
def format_datetime(value, format="%d %b %Y %I:%M %p"):
    """Format a date time to (Default): d Mon YYYY HH:MM P"""
    if value is None:
        return ""
    return value.strftime(format)\



@app.template_filter('formatdelta')
def format_delta(value):
    """Format a date time to (Default): d Mon YYYY HH:MM P"""
    if value is None:
        return ""

    return humanfriendly.format_timespan(value)


@app.errorhandler(Exception)
def handle_bad_request(e):
    return render_template('404.html')


if __name__ == '__main__':
    app.run()
