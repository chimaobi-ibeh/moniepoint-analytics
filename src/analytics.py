import logging
from decimal import Decimal

from src.database import get_connection

logger = logging.getLogger(__name__)


def get_top_merchant() -> dict:
    """
    This function finds the merchant with the highest cumulative transaction amount
    across all products. We only count SUCCESS events here because FAILED and PENDING
    events represent money that never actually moved, so including them would give
    a misleading picture of who is actually doing the most business.
    """
    sql = """
        SELECT merchant_id, SUM(amount) AS total_volume
        FROM merchant_activities
        WHERE status = 'SUCCESS'
        GROUP BY merchant_id
        ORDER BY total_volume DESC
        LIMIT 1
    """
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql)
            row = cursor.fetchone()

    if not row:
        return {}

    return {
        "merchant_id": row[0],
        "total_volume": float(round(Decimal(str(row[1])), 2)),
    }


def get_monthly_active_merchants() -> dict:
    """
    This function counts how many unique merchants had at least one successful
    event in each calendar month. We filter out rows where event_timestamp is NULL
    because there is no way to assign a month to a row without a valid timestamp,
    so including those would just make the counts inaccurate.
    """
    sql = """
        SELECT TO_CHAR(event_timestamp, 'YYYY-MM') AS month,
               COUNT(DISTINCT merchant_id) AS active_merchants
        FROM merchant_activities
        WHERE status = 'SUCCESS'
        AND event_timestamp IS NOT NULL
        GROUP BY month
        ORDER BY month
    """
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql)
            rows = cursor.fetchall()

    return {row[0]: row[1] for row in rows}


def get_product_adoption() -> dict:
    """
    This function returns how many unique merchants used each product, sorted from
    most to least adopted. We count all statuses here not just successes, because
    the whole point of this metric is to measure reach. If a merchant tried to use
    a product they have adopted it regardless of whether that attempt succeeded.
    """
    sql = """
        SELECT product, COUNT(DISTINCT merchant_id) AS merchant_count
        FROM merchant_activities
        GROUP BY product
        ORDER BY merchant_count DESC
    """
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql)
            rows = cursor.fetchall()

    return {row[0]: row[1] for row in rows}


def get_kyc_funnel() -> dict:
    """
    This function returns the KYC conversion funnel across three stages which are
    document submission, verification, and tier upgrade. We only count successful
    events at each stage because a document submission that failed should not count
    as submitted from a funnel perspective since the merchant has not actually progressed.
    """
    sql = """
        SELECT event_type, COUNT(DISTINCT merchant_id) AS cnt
        FROM merchant_activities
        WHERE product = 'KYC'
        AND status = 'SUCCESS'
        AND event_type IN ('DOCUMENT_SUBMITTED', 'VERIFICATION_COMPLETED', 'TIER_UPGRADE')
        GROUP BY event_type
    """
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql)
            rows = cursor.fetchall()

    counts = {row[0]: row[1] for row in rows}

    # Using .get() with a default of 0 so that if a stage has no data we still
    # return it in the response rather than leaving the key out entirely.
    return {
        "documents_submitted": counts.get("DOCUMENT_SUBMITTED", 0),
        "verifications_completed": counts.get("VERIFICATION_COMPLETED", 0),
        "tier_upgrades": counts.get("TIER_UPGRADE", 0),
    }


def get_failure_rates() -> list:
    """
    This function calculates the failure rate per product using the formula:
    FAILED / (SUCCESS + FAILED) * 100.

    We exclude PENDING events because those transactions are not finished yet,
    so counting them as failures would make the failure rate look higher than it really is.

    The NULLIF in the denominator is just a safety measure to avoid division
    by zero in case a product somehow has no completed transactions at all.
    """
    sql = """
        SELECT
            product,
            ROUND(
                100.0 * SUM(CASE WHEN status = 'FAILED' THEN 1 ELSE 0 END)
                / NULLIF(SUM(CASE WHEN status IN ('SUCCESS', 'FAILED') THEN 1 ELSE 0 END), 0),
                1
            ) AS failure_rate
        FROM merchant_activities
        WHERE status IN ('SUCCESS', 'FAILED')
        GROUP BY product
        ORDER BY failure_rate DESC
    """
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql)
            rows = cursor.fetchall()

    return [
        {"product": row[0], "failure_rate": float(row[1]) if row[1] is not None else 0.0}
        for row in rows
    ]