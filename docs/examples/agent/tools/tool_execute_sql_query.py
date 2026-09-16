# Execute sql query
#
# Author: Yann Gaspoz

"""Executes an SQL query against the Postgres database in read only mode and returns the results."""

import json
import os
import re

import psycopg2

DB_CONFIG = {
    "dbname": os.environ.get("DB_NAME", default="agent"),
    "user": os.environ.get("DB_USER", default="agent"),
    "password": os.environ.get("DB_PASSWORD"),
    "host": os.environ.get("DB_HOST", default="localhost"),
    "port": os.environ.get("DB_PORT", default=5432),
}


def tool_execute_sql_query(sql_query: str) -> str:
    """
    Executes a SQL query against the Postgres database and returns the results.
    """
    query = sql_query.strip().rstrip(";")
    if not re.match(r"(?is)^select\b", query):
        return "Error executing SQL: only one SELECT statement is allowed"
    if ";" in query or re.search(
        r"(?is)\b(insert|update|delete|drop|alter|create|truncate|copy|grant|revoke|call|do)\b",
        query,
    ):
        return "Error executing SQL: write operations and multiple statements are not allowed"

    try:
        conn = psycopg2.connect(**DB_CONFIG)
        conn.set_session(readonly=True, autocommit=False)

        cur = conn.cursor()
        cur.execute("SET LOCAL statement_timeout = '5s'")
        cur.execute(query)
        results = cur.fetchmany(101)
        truncated = len(results) > 100
        results = results[:100]
        column_names = [desc[0] for desc in cur.description]

        cur.close()
        conn.close()

        formatted_results = [
            dict(zip(column_names, row, strict=True)) for row in results
        ]
        return json.dumps(
            {"rows": formatted_results, "truncated": truncated}, default=str
        )[:12000]

    except Exception as e:
        return f"Error executing SQL: {str(e)}"
