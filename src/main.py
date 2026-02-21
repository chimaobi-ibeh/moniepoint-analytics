import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException

from src.database import setup_database
from src.analytics import (
    get_top_merchant,
    get_monthly_active_merchants,
    get_product_adoption,
    get_kyc_funnel,
    get_failure_rates,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # When the app boots up, we want to make sure the database is ready before
    # we start accepting requests. setup_database() handles creating the schema
    # and importing the CSV files if they haven't been loaded yet.
    logger.info("Starting up — initialising database ...")
    setup_database()
    logger.info("Ready. API is live on port 8080.")
    yield
    logger.info("Shutting down.")


app = FastAPI(
    title="Moniepoint Analytics API",
    description=(
        "Processes merchant activity logs and exposes analytics endpoints "
        "for Moniepoint's Growth & Intelligence team."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/analytics/top-merchant")
def top_merchant():
    """Returns the merchant with the highest total successful transaction volume across all products."""
    try:
        result = get_top_merchant()
        if not result:
            raise HTTPException(status_code=404, detail="No data found.")
        return result
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("top-merchant failed: %s", exc)
        raise HTTPException(status_code=500, detail="Could not retrieve data.")


@app.get("/analytics/monthly-active-merchants")
def monthly_active_merchants():
    """Returns the count of unique merchants who had at least one successful event per month."""
    try:
        return get_monthly_active_merchants()
    except Exception as exc:
        logger.error("monthly-active-merchants failed: %s", exc)
        raise HTTPException(status_code=500, detail="Could not retrieve data.")


@app.get("/analytics/product-adoption")
def product_adoption():
    """Returns unique merchant count per product, sorted from most to least adopted."""
    try:
        return get_product_adoption()
    except Exception as exc:
        logger.error("product-adoption failed: %s", exc)
        raise HTTPException(status_code=500, detail="Could not retrieve data.")


@app.get("/analytics/kyc-funnel")
def kyc_funnel():
    """Returns the KYC conversion funnel showing unique merchants at each successful stage."""
    try:
        return get_kyc_funnel()
    except Exception as exc:
        logger.error("kyc-funnel failed: %s", exc)
        raise HTTPException(status_code=500, detail="Could not retrieve data.")


@app.get("/analytics/failure-rates")
def failure_rates():
    """Returns the failure rate per product, sorted highest to lowest. PENDING events are excluded."""
    try:
        return get_failure_rates()
    except Exception as exc:
        logger.error("failure-rates failed: %s", exc)
        raise HTTPException(status_code=500, detail="Could not retrieve data.")


@app.get("/health")
def health():
    return {"status": "ok"}