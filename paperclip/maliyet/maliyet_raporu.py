"""Paperclip maliyetlerini yalnız okuma kipinde raporlar."""

import argparse
import ctypes
from ctypes import util
from decimal import Decimal
import os
import sys


# AJA-6308. Tarih süzgeci LAG hesabından sonra uygulanır.
TOTALS_SQL = """
WITH previous AS (
    SELECT runs.*,
           LAG(input_tokens) OVER session_runs AS previous_input,
           LAG(cached_tokens) OVER session_runs AS previous_cached,
           LAG(output_tokens) OVER session_runs AS previous_output,
           LAG(usd) OVER session_runs AS previous_usd
    FROM runs
    WINDOW session_runs AS (
        PARTITION BY agent_id, session_id ORDER BY started_at, id
    )
),
classified AS (
    SELECT previous.*,
           reused AND session_id IS NOT NULL AND previous_usd IS NOT NULL
             AND input_tokens >= previous_input
             AND cached_tokens >= previous_cached
             AND output_tokens >= previous_output AS cumulative
    FROM previous
)
SELECT agents.name, COUNT(*), COUNT(*) FILTER (WHERE cumulative),
       SUM(usd), SUM(CASE WHEN cumulative THEN usd - previous_usd ELSE usd END)
FROM classified
JOIN agents ON agents.id = classified.agent_id
WHERE started_at > $1
GROUP BY agents.id, agents.name
ORDER BY 5 DESC, agents.name, agents.id
"""

REPORT_SQL = """
WITH runs AS (
    SELECT id, agent_id, NULLIF(session_id_after, '') AS session_id, started_at,
           (usage_json->>'inputTokens')::bigint AS input_tokens,
           (usage_json->>'cachedInputTokens')::bigint AS cached_tokens,
           (usage_json->>'outputTokens')::bigint AS output_tokens,
           (usage_json->>'costUsd')::numeric AS usd,
           COALESCE((usage_json->>'sessionReused')::boolean, false) AS reused
    FROM heartbeat_runs
    WHERE usage_json->>'costUsd' IS NOT NULL AND started_at IS NOT NULL
),
""" + TOTALS_SQL.removeprefix("\nWITH ").replace(
    "$1", "(CURRENT_TIMESTAMP - $1::integer * INTERVAL '1 day')"
)


def load_libpq():
    """Load the system PostgreSQL client library without a Python dependency."""
    lib = ctypes.CDLL(os.environ.get("PAPERCLIP_LIBPQ") or util.find_library("pq") or "libpq.so.5")
    pointer = ctypes.c_void_p
    string = ctypes.c_char_p
    integer = ctypes.c_int
    signatures = {
        "PQconnectdb": (pointer, [string]),
        "PQstatus": (integer, [pointer]),
        "PQfinish": (None, [pointer]),
        "PQexec": (pointer, [pointer, string]),
        "PQexecParams": (
            pointer,
            [pointer, string, integer, pointer, ctypes.POINTER(string), pointer, pointer, integer],
        ),
        "PQresultStatus": (integer, [pointer]),
        "PQntuples": (integer, [pointer]),
        "PQgetvalue": (string, [pointer, integer, integer]),
        "PQclear": (None, [pointer]),
    }
    for name, (result, arguments) in signatures.items():
        function = getattr(lib, name)
        function.restype = result
        function.argtypes = arguments
    return lib


def read_report(days: int):
    lib = load_libpq()
    # libpq reads PGHOST, PGPORT, PGDATABASE, PGUSER and optional .pgpass.
    connection = lib.PQconnectdb(
        b"options='-c default_transaction_read_only=on -c statement_timeout=30000' connect_timeout=5"
    )
    if not connection:
        raise RuntimeError("Veritabanı bağlantısı kurulamadı.")
    try:
        if lib.PQstatus(connection) != 0:
            raise RuntimeError("Veritabanı bağlantısı kurulamadı.")
        result = lib.PQexec(connection, b"BEGIN READ ONLY")
        try:
            if not result or lib.PQresultStatus(result) != 1:  # PGRES_COMMAND_OK
                raise RuntimeError("Salt okuma kipi açılamadı.")
        finally:
            if result:
                lib.PQclear(result)
        values = (ctypes.c_char_p * 1)(str(days).encode("ascii"))
        result = lib.PQexecParams(connection, REPORT_SQL.encode(), 1, None, values, None, None, 0)
        try:
            if not result or lib.PQresultStatus(result) != 2:  # PGRES_TUPLES_OK
                raise RuntimeError("Maliyet sorgusu çalışmadı.")
            return [
                tuple(lib.PQgetvalue(result, row, column).decode() for column in range(5))
                for row in range(lib.PQntuples(result))
            ]
        finally:
            if result:
                lib.PQclear(result)
    finally:
        lib.PQfinish(connection)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Ajan başına Paperclip maliyetini gösterir.")
    parser.add_argument("--days", default=7, type=int, help="Raporun gün sayısı. Varsayılan 7.")
    args = parser.parse_args(argv)
    if not 1 <= args.days <= 2147483647:
        parser.error("Gün sayısı 1 ile 2147483647 arasında olmalıdır.")
    return args


def money(value: str) -> str:
    return f"{Decimal(value):.2f}"


def main() -> int:
    args = parse_args()
    try:
        rows = read_report(args.days)
    except OSError:
        print("PostgreSQL istemci kitaplığı yüklenemedi.", file=sys.stderr)
        return 1
    except RuntimeError as error:
        print(error, file=sys.stderr)
        return 1

    print("Ajan\tÇalışma\tBirikmiş kayıt\tHam USD\tDüzeltilmiş USD")
    for name, runs, cumulative, raw, corrected in rows:
        print(name, runs, cumulative, money(raw), money(corrected), sep="\t")
    return 0


if __name__ == "__main__":
    sys.exit(main())
