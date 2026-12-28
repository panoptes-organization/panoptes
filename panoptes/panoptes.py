#!/usr/bin/env python

from panoptes.app import app
from panoptes._version import __version__
from argparse import ArgumentParser, RawTextHelpFormatter
import sys

_API_EPILOG = """\
API endpoints:
  GET    /api/service-info                        server status
  GET    /api/workflows                           all workflows
  GET    /api/workflow/<id>                       one workflow
  GET    /api/workflow/<id>/jobs                  all jobs of a workflow
  GET    /api/workflow/<id>/job/<job-id>          one job
  PUT    /api/workflow/<id>                       rename a workflow ({"name": ...})
  POST   /api/workflow/<id>/cancel                cancel a workflow (-> Cancelled)
  DELETE /api/workflow/<id>                       delete a workflow (403 while Running)
  DELETE /api/workflows/all                       clean up the database

Used by the snakemake-logger-plugin-panoptes plugin:
  GET    /create_workflow                         register a workflow
  POST   /update_workflow_status                  ingest a workflow event

Used by Nextflow's nf-weblog plugin (weblog.url = 'http://<host>:<port>/nextflow/weblog'):
  POST   /nextflow/weblog                         ingest a weblog event

Environment variables:
  PANOPTES_DB_URL          database URL [Default: sqlite:///.panoptes.db]
  PANOPTES_STALE_HOURS     hours of silence before a Running workflow is
                           marked Stale; 0 disables [Default: 48]
"""


def build_parser():
    parser = ArgumentParser(
        description="panoptes: monitor Snakemake and Nextflow workflows in real-time",
        epilog=_API_EPILOG,
        formatter_class=RawTextHelpFormatter
    )

    parser.add_argument(
        "--ip",
        dest="ip",
        help="The IP the server binds to. The default listens on ALL\n"
             "interfaces (so on Linux every 127.x.x.x loopback address and\n"
             "every network interface reach it). Use e.g. --ip 127.0.0.1 to\n"
             "restrict the server to local access only. [Default: 0.0.0.0]",
        default="0.0.0.0",
        required=False
    )

    parser.add_argument(
        "--port",
        dest="port",
        help="The port of the server [Default: 5000]",
        default="5000",
        required=False
    )

    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        dest="verbose",
        default=False,
        required=False,
        help="Be Verbose"
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"panoptes {__version__}"
    )

    return parser


def main():
    args = build_parser().parse_args()
    # threaded=True so the dev server can ingest plugin events and serve the
    # (now auto-refreshing) UI at the same time; otherwise a browser polling the
    # API blocks Snakemake's event POSTs and they time out. Production still uses
    # a real WSGI server (see the gunicorn command in the README).
    app.run(host=args.ip,
            port=args.port,
            threaded=True)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.stderr.write("User interrupt!\n")
        sys.exit(0)
