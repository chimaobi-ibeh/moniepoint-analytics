# Moniepoint Analytics API

**Author:** Ibeh Chimaobi Samuel  
**Stack:** Python 3.11, FastAPI, PostgreSQL, psycopg2

---

## What this project does

Moniepoint merchants interact with a lot of products daily, from POS transactions to airtime vending, bill payments, savings, KYC verification and more. All of that activity gets logged, and this project takes those logs (about 365 CSV files worth of data for a full year) and makes sense of them through a REST API.

The API answers five key business questions: who is the highest volume merchant, how many merchants are active each month, which products are merchants actually using, how many merchants are progressing through KYC verification, and which products have the highest failure rates. It is the kind of information a growth or business intelligence team would need to make real decisions.

---

## Getting it running

You will need Python 3.11 or higher and PostgreSQL installed on your machine.

**Step 1 - Create the database**

Open pgAdmin or psql and run:
```sql
CREATE DATABASE moniepoint;
```

**Step 2 - Clone the repo and set up a virtual environment**

```bash
git clone https://github.com/<your-username>/moniepoint-analytics.git
cd moniepoint-analytics

python -m venv .venv
source .venv/bin/activate
# On Windows: .venv\Scripts\activate

pip install -r requirements.txt
```

**Step 3 - Set up your environment variables**

```bash
cp .env.example .env
```

Open the .env file and fill in your Postgres credentials:
```
DB_HOST=localhost
DB_PORT=5432
DB_NAME=moniepoint
DB_USER=postgres
DB_PASSWORD=your_actual_password
DATA_DIR=./data
```

**Step 4 - Add the CSV files**

Place all the activities CSV files inside the data folder:
```
moniepoint-analytics/
└── data/
    ├── activities_20240101.csv
    ├── activities_20240102.csv
    └── ...
```

**Step 5 - Start the API**

```bash
uvicorn src.main:app --host 0.0.0.0 --port 8080
```

The first time you run it, you will see it importing the CSV files one by one. Once it says "Ready. API is live on port 8080" everything is set. From that point on, restarting the server is fast because it detects the data is already loaded and skips the import.

---

## Testing the endpoints

```bash
curl http://localhost:8080/analytics/top-merchant
curl http://localhost:8080/analytics/monthly-active-merchants
curl http://localhost:8080/analytics/product-adoption
curl http://localhost:8080/analytics/kyc-funnel
curl http://localhost:8080/analytics/failure-rates
```

You can also open **http://localhost:8080/docs** in your browser to use the Swagger UI, which lets you call and inspect each endpoint interactively without needing curl.

---

## Project structure

```
moniepoint-analytics/
├── src/
│   ├── main.py        # App entry point, startup logic, and route handlers
│   ├── database.py    # DB connection, schema creation, and CSV ingestion
│   └── analytics.py   # The SQL query logic behind each endpoint
├── data/              # CSV files go here (gitignored)
├── .env.example       # Template showing what environment variables are needed
├── requirements.txt
└── README.md
```

The code is split across three files intentionally. main.py only deals with HTTP concerns, database.py handles everything around Postgres and data loading, and analytics.py is purely the query logic. Keeping them separate means each file has one clear job and it is easy to find where something lives.

---

## Assumptions and decisions

**On the data:** Some rows in the CSV files have malformed timestamps (things like "NOT-A-DATE" instead of a valid ISO 8601 value). Rather than letting those rows crash the import, the ingestion logic stores the timestamp as NULL and keeps the row. Most of the analytics queries do not depend on the timestamp so the data is still useful. Rows that are missing an event_id, merchant_id, or have an unrecognised product or status are discarded entirely since those fields are fundamental.

**On top merchant:** Only SUCCESS events contribute to the total volume. A failed or pending transaction means money did not actually move, so counting it would misrepresent who is genuinely doing the most business on the platform.

**On product adoption:** All statuses are counted here. If a merchant attempted to use a product, they have adopted it. Filtering to only successes would undercount the actual reach of each product.

**On the KYC funnel:** Only successful events count at each stage. A document submission that failed should not appear in the funnel as submitted because the merchant has not actually progressed.

**On failure rates:** PENDING events are excluded. The formula is FAILED divided by (SUCCESS plus FAILED) multiplied by 100. PENDING transactions have not resolved yet so including them would inflate the failure rate unfairly.

**On performance:** All five endpoints run as single SQL queries with no Python side aggregation. Indexes on merchant_id, status, product, event_timestamp, and a composite index on (product, status) keep queries fast. CSV rows are inserted in batches of 5000 using execute_values which is significantly faster than inserting one row at a time. For a dataset scaling into hundreds of millions of rows, the logical next step would be monthly table partitioning on event_timestamp.