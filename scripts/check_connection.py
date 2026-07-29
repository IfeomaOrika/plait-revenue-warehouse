"""Step 1 of the build: prove the warehouse is reachable before anything writes to it.

Run:  python scripts/check_connection.py

Exits non-zero on any failure so this can gate the rest of the build.
Checks, in order:
  1. DATABASE_URL is present and looks like a Neon pooled URI
  2. A connection can be opened (tolerating Neon free-tier cold start)
  3. The server version is what we think it is
  4. The role can actually create a schema, not just read
"""

import os
import sys
import time

import psycopg2
from dotenv import load_dotenv

CONNECT_TIMEOUT = 10  # Neon free tier suspends after 5 min idle; first wake takes a few seconds
COLD_START_RETRIES = 3
EXPECTED_MAJOR = 18


def fail(msg: str) -> None:
    print(f"FAIL  {msg}")
    sys.exit(1)


def ok(msg: str) -> None:
    print(f"ok    {msg}")


def main() -> None:
    load_dotenv()
    url = os.getenv("DATABASE_URL")

    if not url:
        fail("DATABASE_URL is not set. Create a .env file with the Neon connection string.")

    if not url.startswith("postgresql://"):
        fail("DATABASE_URL does not start with postgresql:// — check you copied the whole URI.")

    if "-pooler." not in url:
        print(
            "WARN  This is the direct connection string, not the pooled one.\n"
            "      dbt opens several connections at once and Neon's free compute caps at 2 CU.\n"
            "      In the Neon console's Connect dialog, switch on 'Connection pooling'\n"
            "      and copy the host containing '-pooler'."
        )
    else:
        ok("Using the pooled connection string")

    if "sslmode=" not in url:
        print("WARN  No sslmode in the URI. Neon requires TLS; append ?sslmode=require")

    conn = None
    for attempt in range(1, COLD_START_RETRIES + 1):
        try:
            conn = psycopg2.connect(url, connect_timeout=CONNECT_TIMEOUT)
            break
        except psycopg2.OperationalError as exc:
            if attempt == COLD_START_RETRIES:
                fail(f"Could not connect after {COLD_START_RETRIES} attempts: {exc}")
            print(f"      attempt {attempt} failed, compute may be waking from scale-to-zero, retrying...")
            time.sleep(3)

    ok("Connection opened")

    with conn:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database(), current_user, version()")
            database, user, version = cur.fetchone()
            ok(f"Connected to '{database}' as '{user}'")

            cur.execute("SHOW server_version")
            server_version = cur.fetchone()[0]
            major = int(server_version.split(".")[0])
            if major != EXPECTED_MAJOR:
                print(
                    f"WARN  Server is Postgres {server_version}, expected {EXPECTED_MAJOR}. "
                    f"Not fatal, but the README should say {major}."
                )
            else:
                ok(f"Postgres {server_version}")

            # Read is not enough — the load step needs to create schemas and tables.
            cur.execute("CREATE SCHEMA IF NOT EXISTS _connection_check")
            cur.execute("CREATE TABLE IF NOT EXISTS _connection_check.probe (id int)")
            cur.execute("INSERT INTO _connection_check.probe VALUES (1)")
            cur.execute("SELECT count(*) FROM _connection_check.probe")
            assert cur.fetchone()[0] >= 1
            cur.execute("DROP SCHEMA _connection_check CASCADE")
            ok("Role can create, write to, and drop a schema")

    conn.close()
    print("\nWarehouse is reachable and writable. Safe to proceed to the raw load.")


if __name__ == "__main__":
    main()
