import os

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import declarative_base, scoped_session, sessionmaker

# The DB URL is overridable via PANOPTES_DB_URL so tests (and deployments that
# want to relocate the SQLite file) can point at an isolated path without
# patching the source.
_DB_URL = os.environ.get(
    "PANOPTES_DB_URL", "sqlite:///.panoptes.db?check_same_thread=False"
)
engine = create_engine(_DB_URL)
db_session = scoped_session(sessionmaker(autocommit=False,
                                         autoflush=False,
                                         bind=engine))
Base = declarative_base()
Base.query = db_session.query_property()


def init_db():
    # import all modules here that might define models so that
    # they will be registered properly on the metadata.  Otherwise
    # you will have to import them first before calling init_db()
    try:
        Base.metadata.create_all(bind=engine)
    except OperationalError:
        # Multiple gunicorn workers booting on a fresh DB race each other
        # here: create_all()'s existence check and the CREATE TABLE are not
        # atomic, so a loser sees "table ... already exists" and would die on
        # startup. The tables it wanted are there (a sibling created them), so
        # the sane reaction is to carry on — but re-check rather than assume,
        # in case the error was something real (locked file, bad permissions).
        inspector = inspect(engine)
        expected = set(Base.metadata.tables)
        if not expected.issubset(set(inspector.get_table_names())):
            raise
    _migrate()


def _migrate(target_engine=None):
    # create_all() only creates missing tables; it never alters existing ones.
    # Databases created by older panoptes versions therefore need any columns
    # added since to be bolted on here.
    target_engine = target_engine if target_engine is not None else engine
    inspector = inspect(target_engine)
    tables = set(inspector.get_table_names())
    if 'workflows' in tables:
        columns = {c['name'] for c in inspector.get_columns('workflows')}
        added = {
            # since 1.2.0
            'updated_at': 'DATETIME' if target_engine.dialect.name == 'sqlite' else 'TIMESTAMP',
            # since 2.0.0 (Nextflow support)
            'engine': 'VARCHAR(20)',
            'external_id': 'VARCHAR(100)',
        }
        with target_engine.begin() as conn:
            for name, sql_type in added.items():
                if name not in columns:
                    conn.execute(text(f'ALTER TABLE workflows ADD COLUMN {name} {sql_type}'))
    _widen_text_columns(target_engine, inspector, tables)


# Free-text columns that were fixed-length VARCHARs before 2.0.0 and are TEXT
# since. SQLite never enforces VARCHAR lengths, but PostgreSQL rejects longer
# values, which silently dropped events with e.g. long shell commands.
_TEXT_COLUMNS = {
    'workflow_jobs': ('msg', 'name', 'input', 'output', 'log', 'wildcards', 'shell_command'),
    'workflow_messages': ('msg',),
}


def _widen_text_columns(target_engine, inspector, tables):
    if target_engine.dialect.name != 'postgresql':
        # SQLite ignores the length anyway; other databases would need their
        # own ALTER syntax and are left as they are.
        return
    with target_engine.begin() as conn:
        for table, wanted in _TEXT_COLUMNS.items():
            if table not in tables:
                continue
            for column in inspector.get_columns(table):
                if column['name'] in wanted and getattr(column['type'], 'length', None):
                    conn.execute(text(
                        f'ALTER TABLE {table} ALTER COLUMN {column["name"]} TYPE TEXT'))
