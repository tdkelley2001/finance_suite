# MoneyLab development workflow

## Development environments
GitHub is the source of truth. Use Codex Cloud from a browser or Codex in VS Code locally. Work on a dedicated branch and deliver a pull request. Changes that are only on a local disk or in a chat are not shared until committed and pushed.

The existing application is Streamlit-based. The React/FastAPI architecture is a planned migration, not part of the development-foundation milestone.

## Financial engine boundary

The [canonical financial domain and configuration](FINANCIAL_DOMAIN.md) lives
in `moneylab/domain/` and `moneylab/configuration/`. Reusable calculation
primitives live in `moneylab/engine/calculations.py`. They operate on explicit
inputs and are independent of the application or external services.

`moneylab/projection/` executes canonical monthly snapshots.
`readiness.py` checks execution scope, `engine.py` coordinates the timeline
and funding, and `debt.py` and `accounting.py` own their respective
calculations. `results.py` defines output records and deterministic JSON.
See the [M03 methodology](DETERMINISTIC_MONTHLY_PROJECTION.md) for financial
conventions and supported cases.

`moneylab/economics/` defines immutable [realized economic paths](ECONOMIC_PATHS.md).
`moneylab/projection/path_execution.py` maps series to positions and supplies
economic inputs to the same monthly execution loop as M03.
`moneylab/economics/stochastic.py` produces one indexed path using the
[stochastic methodology](STOCHASTIC_ECONOMICS.md) and the existing NumPy pin.
Loading paths and executing projections stay independent of NumPy.

`moneylab/historical/` owns [offline historical evidence](HISTORICAL_DATA.md),
including explicit local CSV imports and verified dataset releases. Use an
ignored `historical-data/` directory or a separate local root for raw and
normalized data. Source acquisition credentials belong outside the store.
The [acquisition guide](HISTORICAL_ACQUISITION.md) covers the government
refresh command, source rights, and initial release validation.

`moneylab/investment/` defines [investment inputs](INVESTMENT_DOMAIN.md),
resolves opening sleeves and single-period returns, and derives portfolio
group summaries. `moneylab/projection/portfolio_execution.py` binds those
inputs to the [portfolio projection methodology](PORTFOLIO_PROJECTION.md).
The sleeve settlement supplies investment economics and allocations inside
the shared financial executor.

Keep application orchestration and session-state behavior in `suite/` or the
tool's `app.py`. Existing imports from `suite.state` and `suite.calculations`
are compatibility paths. Preserve the serialized state shape unless a
separately reviewed migration is supplied.

## Python setup
Use Python 3.11, consistent with `.devcontainer/devcontainer.json`.

Linux/macOS:
```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Windows PowerShell:
```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Run the existing app:
```bash
streamlit run app.py
```

The application uses Supabase for authenticated sessions and profile storage. A fresh development environment may require appropriately configured secrets or a strictly local development bypass. Baseline unit tests should not require actual Supabase credentials.

## Pull request checks
The GitHub Actions workflow performs Python compilation and the baseline unit tests. Future milestones should add more focused financial-reference, API, integration, and browser tests as the corresponding components are built.

## Review standards
- UI-only changes: functionality, responsive layout, accessibility.
- Data/persistence changes: schema compatibility, ownership, authentication and scenario isolation.
- Financial model changes: independent references, edge cases, timing conventions, reconciliation, reproducibility and methodological approval.
- Do not merge or deploy a change merely because CI passes.

## Cloud development reminders
Cloud environments may not have local environment variables, personal datasets, or running services. Keep setup reproducible and secrets out of Git; never use real user financial data as test fixtures. Pin changes in a PR and verify CI before review.
