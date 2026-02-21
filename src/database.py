import csv
import logging
import os
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import psycopg2
import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


def get_connection():
    # Reads DB credentials from environment variables so we never hardcode
    # sensitive values in the codebase.
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", 5432)),
        dbname=os.getenv("DB_NAME", "moniepoint"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", "postgres"),
    )


# We create indexes on the columns that appear most frequently in our WHERE
# clauses and GROUP BYs. The composite index on (product, status) is especially
# useful because several of our analytics queries filter on both columns at once,
# and having a single index for both is faster than two separate ones.
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS merchant_activities (
    event_id        UUID PRIMARY KEY,
    merchant_id     VARCHAR(20)    NOT NULL,
    event_timestamp TIMESTAMPTZ,
    product         VARCHAR(20),
    event_type      VARCHAR(30),
    amount          NUMERIC(18, 2) DEFAULT 0,
    status          VARCHAR(10),
    channel         VARCHAR(10),
    region          VARCHAR(50),
    merchant_tier   VARCHAR(10)
);

CREATE INDEX IF NOT EXISTS idx_merchant_id    ON merchant_activities (merchant_id);
CREATE INDEX IF NOT EXISTS idx_status         ON merchant_activities (status);
CREATE INDEX IF NOT EXISTS idx_product        ON merchant_activities (product);
CREATE INDEX IF NOT EXISTS idx_event_ts       ON merchant_activities (event_timestamp);
CREATE INDEX IF NOT EXISTS idx_product_status ON merchant_activities (product, status);
"""

# These are the only valid values defined in the spec. Anything outside these
# sets tells us the row is malformed.
VALID_PRODUCTS = {"POS", "AIRTIME", "BILLS", "CARD_PAYMENT", "SAVINGS", "MONIEBOOK", "KYC"}
VALID_STATUSES = {"SUCCESS", "FAILED", "PENDING"}
VALID_CHANNELS = {"POS", "APP", "USSD", "WEB", "OFFLINE"}
VALID_TIERS    = {"STARTER", "VERIFIED", "PREMIUM"}


def _parse_row(row: dict) -> tuple | None:
    """
    This function takes a raw CSV row and tries to turn it into something we can
    safely insert into the database. It returns None if the row is too broken to
    be worth keeping.

    For some fields we're strict. If event_id, merchant_id, product, or status
    are missing or invalid, we throw the whole row away because because 
    our analytics depend directly on those fields.

    For other fields like channel, merchant_tier, and event_timestamp, we are more
    flexible and just store NULL instead of rejecting the row entirely, since those
    fields aren't critical for most of the queries we're running.
    """
    try:
        event_id    = row.get("event_id", "").strip()
        merchant_id = row.get("merchant_id", "").strip()
        product     = row.get("product", "").strip().upper()
        status      = row.get("status", "").strip().upper()
        event_type  = row.get("event_type", "").strip().upper()
        channel     = row.get("channel", "").strip().upper()
        tier        = row.get("merchant_tier", "").strip().upper()
        region      = row.get("region", "").strip()

        if not event_id or not merchant_id:
            return None
        if product not in VALID_PRODUCTS:
            return None
        if status not in VALID_STATUSES:
            return None

        # Some rows have garbage timestamp values like "NOT-A-DATE" so we try
        # parsing it properly and fall back to NULL rather than crashing the import.
        ts_str = row.get("event_timestamp", "").strip()
        try:
            ts_raw = datetime.fromisoformat(ts_str) if ts_str else None
        except ValueError:
            ts_raw = None

        # Same idea for amount — if it can't be parsed we default to 0
        # rather than discarding an otherwise valid row.
        try:
            amount = float(Decimal(row.get("amount", "0").strip() or "0"))
        except InvalidOperation:
            amount = 0.0

        return (
            event_id,
            merchant_id,
            ts_raw,
            product,
            event_type,
            amount,
            status,
            channel if channel in VALID_CHANNELS else None,
            region,
            tier if tier in VALID_TIERS else None,
        )

    except Exception:
        return None


INSERT_SQL = """
    INSERT INTO merchant_activities
        (event_id, merchant_id, event_timestamp, product, event_type,
         amount, status, channel, region, merchant_tier)
    VALUES %s
    ON CONFLICT (event_id) DO NOTHING
"""


def ingest_csv_files(conn):
    """
    This function reads all the activities CSV files from the data directory and
    loads them into the database. A few things to note about how this works:

    We use execute_values to insert rows in batches of 5,000 
    instead of inserting one row at a time. This makes the import much faster at this scale.

    The ON CONFLICT DO NOTHING clause means that if a row with the same event_id already exists, it is skipped. 
    This makes the import safe to run multiple times, 
    so restarting the server will not create duplicate data or cause errors.
    """
    data_dir = Path(os.getenv("DATA_DIR", "./data"))
    csv_files = sorted(data_dir.glob("activities_*.csv"))

    if not csv_files:
        raise RuntimeError(
            f"No CSV files found in '{data_dir}'. "
            "Check that DATA_DIR in your .env points to the correct folder."
        )

    # If we already have data in the table there's no point re-importing everything
    # on every restart, so we check first and skip if the data is already there.
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM merchant_activities")
        if cur.fetchone()[0] > 0:
            logger.info("Data already loaded. Skipping ingestion.")
            return

    total_inserted = 0
    total_skipped  = 0

    with conn.cursor() as cur:
        for csv_file in csv_files:
            logger.info("Importing %s ...", csv_file.name)
            batch = []

            with open(csv_file, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    parsed = _parse_row(row)
                    if parsed:
                        batch.append(parsed)
                    else:
                        total_skipped += 1

                    if len(batch) >= 5_000:
                        psycopg2.extras.execute_values(cur, INSERT_SQL, batch)
                        total_inserted += len(batch)
                        batch = []

            # Don't forget the last batch which is likely smaller than 5,000
            if batch:
                psycopg2.extras.execute_values(cur, INSERT_SQL, batch)
                total_inserted += len(batch)

    conn.commit()
    logger.info(
        "Import complete — %d rows inserted, %d rows skipped (malformed).",
        total_inserted, total_skipped,
    )


def create_schema(conn):
    with conn.cursor() as cur:
        cur.execute(SCHEMA_SQL)
    conn.commit()
    logger.info("Schema is ready.")


def setup_database():
    # This is the single entry point called at startup. It creates the schema
    # first (safe to run even if the table already exists) then handles the import.
    conn = get_connection()
    try:
        create_schema(conn)
        ingest_csv_files(conn)
    finally:
        conn.close()