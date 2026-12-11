import numpy as np
from fastapi.testclient import TestClient

from app.main import app, ml_state

class DummyPipeline:
    def predict_proba(self, df):
        row = df.iloc[0]
        if row.get("overdraft_txn_count", 0) > 5 or row.get("inflow_outflow_ratio", 1.0) < 0.8:
            return np.array([[0.20, 0.80]])
        return np.array([[0.94, 0.06]])

ml_state["pipeline"] = DummyPipeline()
ml_state["metadata"] = {"model_version": "v1.0.0-test", "metrics": {"holdout_roc_auc": 0.6798}}

client = TestClient(app)

def test_health_endpoint():
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["model_loaded"] is True

def test_predict_low_risk_approve():
    payload = {
        "requested_loan_usd": 50000,
        "term_months": 36,
        "avg_running_balance": 45000,
        "inflow_90d_usd": 180000,
        "outflow_90d_usd": 120000,
        "overdraft_txn_count": 0,
        "b2b_invoice_count": 20,
        "b2b_late_invoice_count": 1,
    }
    res = client.post("/predict", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert 0.0 <= data["default_probability"] <= 1.0
    assert data["decision"] == "APPROVE"

def test_predict_high_risk_decline():
    payload = {
        "requested_loan_usd": 250000,
        "term_months": 24,
        "avg_running_balance": 1200,
        "inflow_90d_usd": 30000,
        "outflow_90d_usd": 65000,
        "overdraft_txn_count": 9,
        "b2b_invoice_count": 10,
        "b2b_late_invoice_count": 6,
    }
    res = client.post("/predict", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert 0.0 <= data["default_probability"] <= 1.0
    assert data["decision"] == "DECLINE"
