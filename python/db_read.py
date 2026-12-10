import sys
from datetime import timezone
from pathlib import Path

import psycopg

ENV_FILE = Path.home() / "podcast" / ".env"
TABLES = ["shows", "show_snapshots", "runs", "failures"]


def read_env(path):
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


env = read_env(ENV_FILE)

try:
    conn = psycopg.connect(
        host="127.0.0.1",
        port=5432,
        user=env["POSTGRES_USER"],
        password=env["POSTGRES_PASSWORD"],
        dbname=env["POSTGRES_DB"],
        connect_timeout=10,
    )
except psycopg.OperationalError as error:
    print("DB 접속 실패:", str(error).strip())
    sys.exit(1)

with conn:
    conn.read_only = True
    with conn.cursor() as cur:
        cur.execute("select version()")
        print("접속됨:", cur.fetchone()[0].split(",")[0])

        for table in TABLES:
            cur.execute(
                "select column_name, data_type from information_schema.columns"
                " where table_schema = 'public' and table_name = %s"
                " order by ordinal_position",
                (table,),
            )
            columns = cur.fetchall()
            cur.execute(f"select count(*) from {table}")
            count = cur.fetchone()[0]
            print(f"\n{table}: {count}행")
            for name, data_type in columns:
                print(f"  {name} ({data_type})")

        cur.execute(
            "select ranat, term, found, inserted, status from runs"
            " where source = 'server' order by ranat desc limit 4"
        )
        print("\n서버가 마지막으로 돌린 4건:")
        for ranat, term, found, inserted, status in cur.fetchall():
            when = ranat.astimezone(timezone.utc)
            print(f"  {when:%Y-%m-%d %H:%M} UTC  {term}: found {found} / inserted {inserted} / {status}")

print("\n== 읽기 끝 (아무것도 바꾸지 않음) ==")
