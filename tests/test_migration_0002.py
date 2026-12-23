"""Migration 0002 on a PostgreSQL that will not give us ``pg_trgm``.

The refusal is produced by the server, not raised in Python: on PostgreSQL a
failed statement aborts the transaction, which is exactly what a mocked
exception would not do.
"""
from __future__ import annotations

from importlib import import_module
from types import SimpleNamespace

import pytest

from .marks import requires_postgres

migration = import_module("stapel_search.migrations.0002_postgres_index_structures")


@requires_postgres
@pytest.mark.django_db
def test_a_refused_extension_leaves_the_rest_of_the_migration_running():
    from django.db import connection

    def refuse(execute, sql, params, many, context):
        sql = sql.replace("EXISTS pg_trgm", "EXISTS stapel_no_such_extension")
        sql = sql.replace("gin_trgm_ops", "stapel_no_such_opclass")
        return execute(sql, params, many, context)

    def indexes() -> set[str]:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT indexname FROM pg_indexes WHERE tablename = 'search_document' "
                "AND schemaname = current_schema()"
            )
            return {row[0] for row in cursor.fetchall()}

    with connection.cursor() as cursor:
        # Inside the test's transaction, so both come back on rollback.
        cursor.execute("DROP INDEX IF EXISTS search_doc_trgm_idx")
        cursor.execute("DROP INDEX IF EXISTS search_doc_catpath_idx")

    with connection.execute_wrapper(refuse):
        migration.forwards(None, SimpleNamespace(connection=connection))

    present = indexes()
    # The index declared AFTER the refused one was still built.
    assert "search_doc_catpath_idx" in present
    assert "search_doc_trgm_idx" not in present
