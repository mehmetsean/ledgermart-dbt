# Data

All data in this repo is synthetic. No input data set is stored in the repo: a test run generates it with synthbiz. Some tests hold small hand-written rows.

Committed files with numbers derived from synthetic data: tests/golden/seed1_months2_small.json holds key numbers for seed 1 and carries the notice "Synthetic data from synthbiz. All rights reserved by Mehmet Tuzunkan." docs/benchmark.md holds row counts, journal line counts and timings measured on synthetic data (seed 1) and carries the same notice; README.md, docs/spec.md and docs/adr/0015-benchmark.md quote or summarize some of them. The screenshots in docs/screenshots show pages of a site built from synthetic data (seed 1, 12 months, small size). Check the golden file: `python scripts/update_golden.py --check`.

Used: models are built on output of synthbiz (https://github.com/mehmetsean/synthbiz, tag v0.2.0, commit e60de623bba11135dac1794a8e883bcc9b02face). The synthbiz LICENSE file at that commit reads: Copyright (c) 2026 Mehmet Tuzunkan. All rights reserved. Check: `gh api "repos/mehmetsean/synthbiz/contents/LICENSE?ref=e60de623bba11135dac1794a8e883bcc9b02face" --jq .content | base64 -d | head -1`

Check the tag: `gh api repos/mehmetsean/synthbiz/git/refs/tags/v0.2.0 -q .object.sha` prints 1027927ee12e0ec9c456659e5f0c94736a5335b8, an annotated tag that points to the pinned commit.

Check the target: `gh api repos/mehmetsean/synthbiz/git/tags/1027927ee12e0ec9c456659e5f0c94736a5335b8 -q .object.sha` prints e60de623bba11135dac1794a8e883bcc9b02face.

Check: `gh api repos/mehmetsean/synthbiz/commits/e60de623bba11135dac1794a8e883bcc9b02face -q .sha` prints the pinned hash. The same hash is in the dev dependencies of pyproject.toml: `grep synthbiz pyproject.toml`.

Invented, not from synthbiz: `scripts/make_second_load.py` copies a synthbiz folder and changes `vendors.csv` so that the vendor snapshot has history to show. The first vendor gets the suffix " Group" on its name, the second gets 15 more days of terms, and a vendor V-9001 named Invented Supply Co is added. These three changes are made up. The copy has a note file (SECOND_LOAD_INVENTED.txt) and the manifest key `invented_second_load`. Synthetic data, same notice as the rest. Only vendors are changed, a customer second load is not built. Check: `pytest --no-cov tests/test_second_load.py tests/test_snapshots.py`.

No real ledger, bank or company data is used or stored.
