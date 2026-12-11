import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict

import boto3
import joblib
import pandas as pd
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

S3_BUCKET = os.getenv("ML_REGISTRY_BUCKET", "msme-cashflow-underwriting-ml-registry-5bd6f33d")
MODEL_PREFIX = os.getenv("MODEL_PREFIX", "models/underwriting_xgb/latest")
AWS_REGION = os.getenv("AWS_REGION", "ap-southeast-2")
LOCAL_ARTIFACT_DIR = Path("artifacts/latest")

ml_state: Dict[str, Any] = {"pipeline": None, "metadata": {}}

def load_model_artifacts() -> None:
    LOCAL_ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    model_path = LOCAL_ARTIFACT_DIR / "underwriting_pipeline.joblib"
    meta_path = LOCAL_ARTIFACT_DIR / "model_metadata.json"

    if not model_path.exists() and os.getenv("SKIP_S3_DOWNLOAD", "false").lower() != "true":
        s3 = boto3.client("s3", region_name=AWS_REGION)
        s3.download_file(S3_BUCKET, f"{MODEL_PREFIX}/underwriting_pipeline.joblib", str(model_path))
        s3.download_file(S3_BUCKET, f"{MODEL_PREFIX}/model_metadata.json", str(meta_path))

    if model_path.exists():
        ml_state["pipeline"] = joblib.load(model_path)
    if meta_path.exists():
        ml_state["metadata"] = json.loads(meta_path.read_text())

@asynccontextmanager
async def lifespan(app: FastAPI):
    load_model_artifacts()
    yield
    ml_state.clear()

app = FastAPI(
    title="MSME Cash-Flow Underwriting API",
    version="1.0.0",
    lifespan=lifespan,
)

class BorrowerApplication(BaseModel):
    requested_loan_usd: float = Field(50000.0, gt=0)
    term_months: int = Field(36, gt=0)
    avg_running_balance: float = 45000.0
    min_running_balance: float = 12000.0
    balance_volatility: float = 8500.0
    inflow_90d_usd: float = Field(180000.0, ge=0)
    outflow_90d_usd: float = Field(120000.0, ge=0)
    total_inflow_usd: float = Field(540000.0, ge=0)
    total_outflow_usd: float = Field(360000.0, ge=0)
    overdraft_txn_count: int = Field(0, ge=0)
    ledger_txn_count_all: int = Field(240, ge=0)
    total_b2b_sales_usd: float = Field(420000.0, ge=0)
    total_b2b_profit_usd: float = 84000.0
    b2b_invoice_count: int = Field(35, ge=0)
    b2b_late_invoice_count: int = Field(2, ge=0)
    fed_funds_rate: float = 5.25
    treasury_10y_rate: float = 4.25
    tbill_3m_rate: float = 5.10
    commercial_credit_index: float = 102.5
    app_year: int = 2026
    app_month: int = 12
    naics_sector_2d: str = "54"
    region_state: str = "CA"
    extra_features: Dict[str, Any] = Field(default_factory=dict)

def build_feature_row(payload: BorrowerApplication) -> pd.DataFrame:
    data = payload.model_dump(exclude={"extra_features"})
    data.update(payload.extra_features)

    # Exact 28 numeric features + 2 categorical features from model_metadata.json
    data["yield_curve_spread"] = payload.treasury_10y_rate - payload.tbill_3m_rate
    data["inflow_outflow_ratio"] = payload.inflow_90d_usd / max(payload.outflow_90d_usd, 1.0)
    data["net_monthly_cashflow_90d"] = (payload.inflow_90d_usd - payload.outflow_90d_usd) / 3.0
    data["avg_invoice_size_usd"] = payload.total_b2b_sales_usd / max(payload.b2b_invoice_count, 1)
    data["late_settlement_rate"] = payload.b2b_late_invoice_count / max(payload.b2b_invoice_count, 1)
    data["b2b_profit_margin"] = payload.total_b2b_profit_usd / max(payload.total_b2b_sales_usd, 1.0)
    data["loan_to_avg_balance_ratio"] = payload.requested_loan_usd / max(payload.avg_running_balance, 1.0)
    data["loan_to_inflow_ratio"] = payload.requested_loan_usd / max(payload.inflow_90d_usd, 1.0)
    monthly_debt = payload.requested_loan_usd / max(payload.term_months, 1)
    data["debt_service_coverage_proxy"] = data["net_monthly_cashflow_90d"] / max(monthly_debt, 1.0)

    df = pd.DataFrame([data])

    num_cols = ml_state["metadata"].get("numeric_features", [])
    cat_cols = ml_state["metadata"].get("categorical_features", [])
    expected_cols = num_cols + cat_cols
    if expected_cols:
        for col in num_cols:
            if col not in df.columns:
                df[col] = 0.0
        for col in cat_cols:
            if col not in df.columns:
                df[col] = "UNKNOWN"
        df = df[expected_cols]
    return df

def map_decision(prob: float) -> tuple[str, str]:
    if prob < 0.12:
        return "LOW", "APPROVE"
    if prob < 0.25:
        return "MEDIUM", "MANUAL_REVIEW"
    return "HIGH", "DECLINE"

@app.get("/health")
def health():
    return {
        "status": "ok",
        "model_loaded": ml_state["pipeline"] is not None,
        "model_version": ml_state["metadata"].get("model_version", "v1.0.0"),
        "metrics": ml_state["metadata"].get("metrics", {}),
    }

@app.post("/predict")
def predict(application: BorrowerApplication):
    if ml_state["pipeline"] is None:
        raise HTTPException(status_code=503, detail="Model pipeline not loaded")

    features_df = build_feature_row(application)
    prob = float(ml_state["pipeline"].predict_proba(features_df)[0, 1])
    risk_tier, decision = map_decision(prob)

    return {
        "default_probability": round(prob, 4),
        "risk_tier": risk_tier,
        "decision": decision,
        "model_version": ml_state["metadata"].get("model_version", "v1.0.0"),
    }
