# MSME (Micro, Small & Medium Enterprise) Cash-Flow Underwriting

## Project Objective & Business Problem

Traditional banks often reject creditworthy **Micro, Small, and Medium Enterprises (MSMEs)** due to limited physical collateral and thin credit bureau histories. The objective of this project is to build an end-to-end, production-grade **Cash-Flow Underwriting Engine & MLOps Pipeline** that predicts borrower default risk using real-time bank ledger liquidity, B2B invoice settlement behavior, and macroeconomic credit conditions.

---

## End-to-End Architecture & MLOps Pipeline

```text
[4 Raw Data Sources] ──► [AWS S3 Bronze] ──► [AWS S3 Silver] ──► [AWS S3 Gold (515K x 36)]
       │                                                                   │
  SBA 7(a) Loans                                            StratifiedGroupKFold Split
  Bank Ledgers                                              XGBoost Classifier (v1.0.0)
  B2B Invoices                                                             │
  FRED Macro                                                               ▼
                                                            [AWS S3 ML Registry & Run Logs]
                                                                           │
                                                                           ▼
                                                            [FastAPI Scoring API + Docker]
```

### Key Architectural Highlights
* **Hybrid Multi-Source Star Schema:** Integrates 4 open-licensed datasets (**515,077** resolved U.S. SBA 7(a) SME loans across `472,321` paid-in-full and `42,756` charged-off accounts, **64,698** commercial bank ledger transactions, **54,789** corporate B2B invoices, and **26,641** daily FRED macroeconomic observations) into compressed Apache Parquet tables.
* **Leakage-Free Temporal Feature Engineering:** Enforces strict pre-application cutoffs (`invoice_date < application_date` and `txn_date < application_date`), backward `as-of` macroeconomic joins (`FEDFUNDS`, `DGS10`, `TBILL3M`, `DRBLACBS`), and account-grouped splits (`StratifiedGroupKFold` on `bank_account_id`) so zero future information leaks into training.
* **AWS S3 Medallion Infrastructure (IaC):** Automated provisioning of isolated **Bronze, Silver, Gold, and ML Registry** S3 buckets with encryption and public-access blocks via **Terraform** (`ap-southeast-2`).
* **Model Training, Registry & Evaluation (`v1.0.0`):** Trains a class-balanced **XGBoost** underwriting model on 30 engineered cash-flow, B2B settlement, and macro features, logging immutable JSON experiment manifests and versioned `.joblib` model bundles directly to AWS S3:
  * **Holdout ROC-AUC:** `0.6798`
  * **Holdout PR-AUC:** `0.1884` (**2.27x lift** over the `8.30%` portfolio default baseline)
  * **Holdout KS-Statistic:** `0.2568` (`25.68%` separation between defaulters and non-defaulters)
* **Tech Stack:** Python 3.15, Polars, PyArrow, Terraform, AWS S3 (`boto3`), Scikit-Learn, XGBoost, FastAPI, Docker, GitHub Actions.

---

## Repository Structure

```text
msme-cashflow-underwriting/
├── infra/terraform/          # Terraform IaC for AWS S3 Medallion & ML Registry buckets
├── scripts/
│   ├── download_fred.py          # Fetches daily FRED macro interest rate & credit series
│   ├── inspect_raw.py            # Audits raw CSV/JSON schemas prior to ingestion
│   ├── build_hybrid_dataset.py   # Phase 0: Builds 4 Bronze Parquet tables
│   ├── verify_bronze.py          # Validates row counts & null integrity in Bronze
│   ├── build_silver.py           # Phase 1: Point-in-time cleaning & as-of macro joins -> S3
│   ├── build_gold.py             # Phase 1: 36-feature Gold underwriting matrix -> S3
│   └── train_model.py            # Phase 2: XGBoost training, KS/AUC metrics & S3 Model Registry
├── app/                      # Phase 3 (In Progress): FastAPI real-time scoring microservice
├── SETUP_GUIDE.md            # Complete reproducible PowerShell & AWS CLI execution log
└── README.md
```

---

## Quickstart & Reproducibility

See [`SETUP_GUIDE.md`](SETUP_GUIDE.md) for the complete step-by-step PowerShell setup, Terraform provisioning, AWS S3 upload commands, and model training workflow.

---

## Data Licenses & Attribution

* **AgamiAI Indian Bank Statements:** Apache 2.0 (`AgamiAI/Indian-Bank-Statements`).
* **U.S. SBA National Loan Dataset:** Public Domain (`FOIA_7a_FY2020_Present` & historical 7(a) FOIA files).
* **DataCo Smart Supply Chain Dataset:** CC BY 4.0 — Constante, Fabian; Silva, Fernando; Pereira, António (2019), *"DataCo SMART SUPPLY CHAIN FOR BIG DATA ANALYSIS"*, Mendeley Data, V5, DOI: `10.17632/8gx2fvg2k6.5`.
* **FRED Economic Series:** Public Domain (`DRBLACBS`, `FEDFUNDS`, `DGS10`, `TBILL3M`).
