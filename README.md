# nir2-okn-investment-index

---

[![OSA-improved](https://img.shields.io/badge/improved%20by-OSA-yellow)](https://github.com/aimclub/OSA)

---

## Table of Contents

- [Overview](#overview)
- [Core Features](#core-features)
- [Installation](#installation)
- [Getting Started](#getting-started)
- [Testing](#testing)
- [Examples](#examples)
- [Documentation](#documentation)
- [Contributing](#contributing)
- [License](#license)
- [Citation](#citation)

---

## Overview

nir2-okn-investment-index is a Python research and data analytics project that reproduces investment attractiveness, CAPEX/payback, sensitivity, and dataset quality calculations for cultural heritage objects from the НИР 2 study. It serves researchers and analysts verifying these calculations and dataset diagnostics, as well as developers reviewing or extending the scoring and scenario methodology. The repository combines command-line calculation workflows with a local-only web application that exposes a JSON API and browser interface for interactive scenario analysis, complemented by runnable examples and methodology documentation. See Getting Started for setup and execution steps.

---

## Core Features

- **Reproducible financial and investment scoring:** Computes unit and total CAPEX, payback periods, and aggregate investment attractiveness index (ИИП ОКН) scores for cultural heritage objects, exporting spreadsheet-ready CSV tables for research reporting.
- **Base unit-cost sensitivity analysis:** Recalculates financial metrics and investment scores across a cost grid so analysts can measure how cost assumptions affect object rankings.
- **Dataset quality and applicability diagnostics:** Summarizes algorithm applicability, regulatory regimes, protection-document completeness, and text-case inconsistencies to support source-data auditing before modeling.
- **Local scenario modeling web app:** Runs custom or single-object scenarios through a local-only server with an interactive map, validating inputs and saving provenance snapshots as JSON for reproducibility.

---

## Installation

Install nir2-okn-investment-index using one of the following methods:

**Using the current local checkout:**

1. Open the repository root:
```sh
cd path/to/nir2-okn-investment-index
```

2. Install the project dependencies:

```sh
pip install -r requirements.txt
```

---

## Getting Started

**Prerequisites:** Python 3 (the CLI scripts and app use the standard library plus the packages listed in `requirements.txt`; install them as described in Installation).

1. **Reproduce the pilot CAPEX and investment-index calculations** (НИР 2, раздел 2). Reads the bundled reference data in `data/reference/` and writes tables 10–12 to `results/`:

```bash
python run_pilot.py
```

Outputs: `results/table10_finance.csv`, `results/table11_scores.csv`, `results/table12_sensitivity.csv`.

2. **Reproduce the dataset statistics** (НИР 2, раздел 3). By default reads the anonymized export `data/raw/dataset_anonymized.xlsx`; pass a different path as the first argument if needed:

```bash
python run_stats.py
```

Outputs: `results/stats_applicability.csv`, `results/stats_regimes.csv`, `results/stats_completeness.csv`, and `results/stats_summary.json`.

3. **Launch the local comparison app** (catalog, run scenarios, map). Listens only on `127.0.0.1` and is not intended for public hosting:

```bash
python app.py
```

Open the served address in a browser; saved runs are persisted as JSON files under `results/runs/`.

---

## Testing

Run the test suite with:

```
python -m unittest discover tests
```

The suite currently covers the scenario logic in `tests/test_scenarios.py`; there are no other test modules in `tests/`. Changes to `src/scenarios.py`, `src/scoring.py`, `src/finance.py`, and other modules in `src/` should be checked with this command after edits.

Note: the repository has no shared fixtures or configuration beyond `tests/test_scenarios.py`; anything it does not import directly is untested by the suite.

---

## Examples

Runnable examples live in the repository root: `run_pilot.py` (pilot CAPEX and investment-index calculations) and `run_stats.py` (dataset statistics) — see Getting Started for inputs and outputs.

---

## Documentation

A detailed nir2-okn-investment-index description is available [here](./docs).

---

## Contributing

- **[Report Issues](./.github/ISSUE_TEMPLATE/BUG_ISSUE.md)**: Submit bugs found or log feature requests for the project.

- **[Submit Pull Requests](./.github/CONTRIBUTING.md)**: To learn more about making a contribution to nir2-okn-investment-index.

---

## License

This project is protected under the MIT. For more details, refer to the [LICENSE](./LICENSE) file.

---

## Citation

### APA format:

    Denis Yakovlev (2026). nir2-okn-investment-index repository [Computer software]. https://github.com/mfthesun/nir2-okn-investment-index

### BibTeX format:

    @misc{nir2-okn-investment-index,

        author = {Denis Yakovlev},

        title = {nir2-okn-investment-index repository},

        year = {2026},

        url = {https://github.com/mfthesun/nir2-okn-investment-index}

    }

---