"""TEST_ONLY persistence fault injection that works on the Store's SQLite file and on its PostgreSQL schema."""
from contextlib import contextmanager


@contextmanager
def rejected_writes(store, table):
    """While active, every write to `table` fails inside the database, so the Store's transaction must roll back."""
    name = 'test_only_reject_' + table
    with store._lock:
        if store._pg:
            store._db.execute("CREATE OR REPLACE FUNCTION test_only_reject() RETURNS trigger LANGUAGE plpgsql AS "
                              "$$BEGIN RAISE EXCEPTION 'TEST_ONLY persistence failure'; END$$")
            store._db.execute('CREATE TRIGGER ' + name + ' BEFORE INSERT OR UPDATE OR DELETE ON ' + table +
                              ' FOR EACH ROW EXECUTE FUNCTION test_only_reject()')
        else:
            for operation in ('INSERT', 'UPDATE', 'DELETE'):
                store._db.execute('CREATE TRIGGER ' + name + '_' + operation.lower() + ' BEFORE ' + operation + ' ON ' + table +
                                  " BEGIN SELECT RAISE(ABORT, 'TEST_ONLY persistence failure'); END")
    try:
        yield
    finally:
        with store._lock:
            if store._pg:
                store._db.execute('DROP TRIGGER ' + name + ' ON ' + table)
            else:
                for operation in ('insert', 'update', 'delete'):
                    store._db.execute('DROP TRIGGER ' + name + '_' + operation)
