import os
import boto3
import polars as pl

SILVER_DIR = "data/silver/sme_hybrid"
GOLD_DIR = "data/gold/sme_hybrid"
S3_SILVER_BUCKET = "msme-cashflow-underwriting-silver-5bd6f33d"
S3_GOLD_BUCKET = "msme-cashflow-underwriting-gold-5bd6f33d"

os.makedirs(SILVER_DIR, exist_ok=True)
os.makedirs(GOLD_DIR, exist_ok=True)
s3 = boto3.client("s3")


def load_silver_table(filename: str) -> pl.DataFrame:
    local_path = f"{SILVER_DIR}/{filename}"
    if not os.path.exists(local_path):
        print(f"Downloading {filename} from s3://{S3_SILVER_BUCKET}...")
        s3.download_file(S3_SILVER_BUCKET, filename, local_path)
    return pl.read_parquet(local_path)


print("1. Loading Silver tables...")
silver_sme = load_silver_table("silver_sme_applications.parquet")
silver_ledger = load_silver_table("silver_bank_ledger.parquet")
silver_invoices = load_silver_table("silver_b2b_invoices.parquet")

# 2. Point-in-Time Bank Ledger Aggregations (Strict txn_date < application_date cutoff)
print("2. Engineering leakage-free bank cash-flow features...")
ledger_pit = (
    silver_sme.select("sme_id", "bank_account_id", "application_date")
    .join(silver_ledger, on="bank_account_id", how="inner")
    .filter(pl.col("txn_date") < pl.col("application_date"))
    .with_columns(
        (pl.col("application_date") - pl.col("txn_date")).dt.total_days().alias("days_before_app")
    )
)

ledger_features = (
    ledger_pit.group_by("sme_id")
    .agg([
        pl.len().alias("ledger_txn_count_all"),
        pl.col("amount").filter(pl.col("direction") == "INFLOW").sum().fill_null(0.0).alias("total_inflow_usd"),
        pl.col("amount").filter(pl.col("direction") == "OUTFLOW").sum().fill_null(0.0).alias("total_outflow_usd"),
        pl.col("amount").filter((pl.col("direction") == "INFLOW") & (pl.col("days_before_app") <= 90)).sum().fill_null(0.0).alias("inflow_90d_usd"),
        pl.col("amount").filter((pl.col("direction") == "OUTFLOW") & (pl.col("days_before_app") <= 90)).sum().fill_null(0.0).alias("outflow_90d_usd"),
        pl.col("running_balance").mean().fill_null(0.0).alias("avg_running_balance"),
        pl.col("running_balance").min().fill_null(0.0).alias("min_running_balance"),
        pl.col("running_balance").std().fill_null(0.0).alias("balance_volatility"),
        (pl.col("running_balance") < 0).sum().alias("overdraft_txn_count"),
    ])
    .with_columns([
        (pl.col("total_inflow_usd") / (pl.col("total_outflow_usd") + 1.0)).alias("inflow_outflow_ratio"),
        ((pl.col("inflow_90d_usd") - pl.col("outflow_90d_usd")) / 3.0).alias("net_monthly_cashflow_90d"),
    ])
)

# 3. Point-in-Time B2B Invoice Behavior Features
print("3. Engineering B2B invoice settlement features...")
invoice_features = (
    silver_invoices.group_by("sme_id")
    .agg([
        pl.len().alias("b2b_invoice_count"),
        pl.col("declared_sales_usd").sum().fill_null(0.0).alias("total_b2b_sales_usd"),
        pl.col("net_profit_usd").sum().fill_null(0.0).alias("total_b2b_profit_usd"),
        pl.col("declared_sales_usd").mean().fill_null(0.0).alias("avg_invoice_size_usd"),
        pl.col("late_settlement_flag").mean().fill_null(0.0).alias("late_settlement_rate"),
    ])
    .with_columns([
        (pl.col("total_b2b_profit_usd") / (pl.col("total_b2b_sales_usd") + 1.0)).alias("b2b_profit_margin"),
    ])
)

# 4. Assemble Gold Underwriting Feature Matrix
print("4. Assembling Gold feature matrix...")
gold_features = (
    silver_sme
    .join(ledger_features, on="sme_id", how="left")
    .join(invoice_features, on="sme_id", how="left")
    .with_columns([
        pl.col("naics_industry").str.slice(0, 2).alias("naics_sector_2d"),
        pl.col("application_date").dt.year().alias("app_year"),
        pl.col("application_date").dt.month().alias("app_month"),
    ])
    .with_columns([
        pl.col(c).fill_null(0)
        for c in [
            "ledger_txn_count_all", "total_inflow_usd", "total_outflow_usd",
            "inflow_90d_usd", "outflow_90d_usd", "avg_running_balance",
            "min_running_balance", "balance_volatility", "overdraft_txn_count",
            "inflow_outflow_ratio", "net_monthly_cashflow_90d", "b2b_invoice_count",
            "total_b2b_sales_usd", "total_b2b_profit_usd", "avg_invoice_size_usd",
            "late_settlement_rate", "b2b_profit_margin",
        ]
    ])
    .with_columns([
        (pl.col("requested_loan_usd") / (pl.col("avg_running_balance").abs() + 1000.0)).alias("loan_to_avg_balance_ratio"),
        (pl.col("requested_loan_usd") / (pl.col("total_inflow_usd") + 1000.0)).alias("loan_to_inflow_ratio"),
        (pl.col("net_monthly_cashflow_90d") / ((pl.col("requested_loan_usd") / 36.0) + 1.0)).alias("debt_service_coverage_proxy"),
    ])
)

# 5. Data Quality Guardrail Assertions
assert gold_features.height == silver_sme.height, "Row count mismatch after Gold joins!"
assert gold_features["default_flag"].null_count() == 0, "Null values found in target default_flag!"

local_gold_path = f"{GOLD_DIR}/gold_underwriting_features.parquet"
gold_features.write_parquet(local_gold_path)
s3.upload_file(local_gold_path, S3_GOLD_BUCKET, "gold_underwriting_features.parquet")

print(f"Saved Gold feature store: {gold_features.shape}")
print(f"Uploaded directly to s3://{S3_GOLD_BUCKET}/gold_underwriting_features.parquet")
