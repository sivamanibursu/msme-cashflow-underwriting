import json
import os
import uuid
from datetime import datetime, timezone
import boto3
import joblib
import polars as pl
from scipy.stats import ks_2samp
from sklearn.compose import ColumnTransformer
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from xgboost import XGBClassifier

GOLD_LOCAL_PATH = "data/gold/sme_hybrid/gold_underwriting_features.parquet"
S3_GOLD_BUCKET = "msme-cashflow-underwriting-gold-5bd6f33d"
S3_REGISTRY_BUCKET = "msme-cashflow-underwriting-ml-registry-5bd6f33d"
ARTIFACT_DIR = "artifacts/model_v1"

os.makedirs("data/gold/sme_hybrid", exist_ok=True)
os.makedirs(ARTIFACT_DIR, exist_ok=True)
s3 = boto3.client("s3")

# 1. Load Gold Feature Store (Pull from S3 if not cached locally)
if not os.path.exists(GOLD_LOCAL_PATH):
    print(f"Downloading Gold dataset from s3://{S3_GOLD_BUCKET}...")
    s3.download_file(S3_GOLD_BUCKET, "gold_underwriting_features.parquet", GOLD_LOCAL_PATH)

df = pl.read_parquet(GOLD_LOCAL_PATH)
print(f"Loaded Gold dataset: {df.shape} | Overall Default Rate: {df['default_flag'].mean():.2%}")

# 2. Define Strict Feature Schema (Only numeric dtypes + categoricals; excludes IDs & dates)
TARGET_COL = "default_flag"
CATEGORICAL_COLS = ["naics_sector_2d", "region_state"]
EXCLUDE_COLS = {"sme_id", "bank_account_id", "application_date", "naics_industry", TARGET_COL}
NUMERIC_COLS = [
    c for c, dtype in df.schema.items()
    if c not in EXCLUDE_COLS and c not in CATEGORICAL_COLS and dtype.is_numeric()
]
FEATURE_COLS = NUMERIC_COLS + CATEGORICAL_COLS
print(f"Using {len(NUMERIC_COLS)} numeric features + {len(CATEGORICAL_COLS)} categorical features.")


# 3. Leakage-Free Stratified Group Split (Grouped by bank_account_id, stratified by default_flag)
sgkf = StratifiedGroupKFold(n_splits=5)
train_idx, test_idx = next(
    sgkf.split(df, df[TARGET_COL].to_numpy(), groups=df["bank_account_id"].to_numpy())
)

train_df = df[train_idx]
test_df = df[test_idx]

print(
    f"Train rows: {len(train_df)} (Default: {train_df[TARGET_COL].mean():.2%}) | "
    f"Test rows: {len(test_df)} (Default: {test_df[TARGET_COL].mean():.2%})"
)

X_train = train_df.select(FEATURE_COLS).to_pandas()
y_train = train_df[TARGET_COL].to_numpy()
X_test = test_df.select(FEATURE_COLS).to_pandas()
y_test = test_df[TARGET_COL].to_numpy()

# 4. Build Preprocessing + XGBoost Pipeline
neg_count = int((y_train == 0).sum())
pos_count = max(int((y_train == 1).sum()), 1)
scale_pos_weight = round(neg_count / pos_count, 2)

preprocessor = ColumnTransformer(
    transformers=[
        ("num", "passthrough", NUMERIC_COLS),
        ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAL_COLS),
    ]
)

xgb_params = {
    "n_estimators": 250,
    "max_depth": 5,
    "learning_rate": 0.05,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "scale_pos_weight": scale_pos_weight,
    "eval_metric": "aucpr",
    "random_state": 42,
    "n_jobs": -1,
}

pipeline = Pipeline(steps=[
    ("preprocessor", preprocessor),
    ("classifier", XGBClassifier(**xgb_params)),
])

# 5. Train & Evaluate on Holdout Set
print("Training XGBoost underwriting model...")
pipeline.fit(X_train, y_train)

y_prob = pipeline.predict_proba(X_test)[:, 1]
roc_auc = float(roc_auc_score(y_test, y_prob))
pr_auc = float(average_precision_score(y_test, y_prob))
ks_stat = float(ks_2samp(y_prob[y_test == 1], y_prob[y_test == 0]).statistic)

metrics = {
    "holdout_roc_auc": round(roc_auc, 4),
    "holdout_pr_auc": round(pr_auc, 4),
    "holdout_ks_statistic": round(ks_stat, 4),
    "train_rows": len(train_df),
    "test_rows": len(test_df),
}

# 6. Log Run Manifest & Register Model Bundle to AWS S3 ML Registry
run_id = f"run_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"
model_path = f"{ARTIFACT_DIR}/underwriting_pipeline.joblib"
metadata_path = f"{ARTIFACT_DIR}/model_metadata.json"

joblib.dump(pipeline, model_path)

metadata = {
    "model_version": "v1.0.0",
    "run_id": run_id,
    "trained_at_utc": datetime.now(timezone.utc).isoformat(),
    "split_strategy": "StratifiedGroupKFold_by_bank_account_id",
    "hyperparameters": xgb_params,
    "numeric_features": NUMERIC_COLS,
    "categorical_features": CATEGORICAL_COLS,
    "metrics": metrics,
}
with open(metadata_path, "w", encoding="utf-8") as f:
    json.dump(metadata, f, indent=2)

# Upload immutable experiment run log + versioned model + latest pointer
s3.upload_file(metadata_path, S3_REGISTRY_BUCKET, f"experiments/underwriting_xgb/{run_id}.json")
s3_prefix = "models/underwriting_xgb/v1.0.0"
s3.upload_file(model_path, S3_REGISTRY_BUCKET, f"{s3_prefix}/underwriting_pipeline.joblib")
s3.upload_file(metadata_path, S3_REGISTRY_BUCKET, f"{s3_prefix}/model_metadata.json")
s3.upload_file(model_path, S3_REGISTRY_BUCKET, "models/underwriting_xgb/latest/underwriting_pipeline.joblib")
s3.upload_file(metadata_path, S3_REGISTRY_BUCKET, "models/underwriting_xgb/latest/model_metadata.json")

print("\n--- Evaluation Results (Holdout Test Set) ---")
print(json.dumps(metrics, indent=2))
print(f"\nLogged experiment run: s3://{S3_REGISTRY_BUCKET}/experiments/underwriting_xgb/{run_id}.json")
print(f"Registered model bundle: s3://{S3_REGISTRY_BUCKET}/{s3_prefix}/")
