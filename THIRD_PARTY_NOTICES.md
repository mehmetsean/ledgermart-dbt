# Third-party notices

The ledgermart-dbt package has one third-party runtime dependency, DuckDB (pinned 2.0.1), used by the raw loader.

The optional dbt extra installs dbt-core, dbt-duckdb and dbt-metricflow. Dev tools (pytest, pytest-cov, hypothesis, ruff, mypy, sqlfluff, pre-commit, types-PyYAML) are installed for checks. The build tool hatchling is used to build the package. Each of these keeps its own license. Licenses as listed in the installed package metadata (checked with importlib.metadata in the check environment):

- dbt-core 1.12.7: Apache-2.0
- dbt-duckdb 1.11.1: Apache-2 (as the installed metadata says)
- dbt-adapters (installed with dbt-core): Apache-2.0 (the installed metadata has the classifier "License :: OSI Approved :: Apache Software License", and dist-info/licenses/LICENSE is the Apache License, Version 2.0)
- dbt-metricflow 0.16.0: Apache-2.0
- metricflow 0.214.0 (installed with dbt-core and dbt-metricflow): Apache-2.0
- duckdb 2.0.1: MIT (runtime dependency)
- pytest: MIT
- pytest-cov: MIT
- hypothesis: MPL-2.0
- ruff: MIT
- mypy: MIT
- sqlfluff: MIT
- pre-commit: MIT
- types-PyYAML 6.0.12.20261122: Apache-2.0
- PyYAML (installed with dbt-core, read by the profile test): MIT

Check the dbt-adapters license: `python -c "import importlib.metadata as m; print(m.metadata('dbt-adapters').get_all('Classifier'))"` prints the Apache classifier. The file `dist-info/licenses/LICENSE` in the same install starts with "Apache License" and "Version 2.0".

hatchling 1.33.0 is the build backend and is not installed in the check environment. Its license is MIT. Check: `gh api repos/pypa/hatch/license --jq .license.spdx_id` prints MIT.

synthbiz, pinned to commit e60de62 (own repo, all rights reserved), is a dev dependency that generates the input data. Check the license: `gh api "repos/mehmetsean/synthbiz/contents/LICENSE?ref=e60de623bba11135dac1794a8e883bcc9b02face" --jq .content | base64 -d | head -1` prints the copyright line.

The optional browser check uses Playwright. It is not a dependency of the package, CI does not install it, and nothing of it is stored in this repo. The setup steps in README.md install these two packages, with the licenses their package.json files list:

- playwright 1.64.1: Apache-2.0
- playwright-core 1.64.1: Apache-2.0

Check after step 1: `grep '"license"' build/browser-check/node_modules/playwright/package.json build/browser-check/node_modules/playwright-core/package.json`. The browser that step 2 downloads keeps its own licenses, which are not listed here.

One dbt package is used by one test. `dbt deps` downloads it into `dbt_packages/` (not stored in this repo). It is pinned in packages.yml and package-lock.yml and keeps its own license:

- dbt_utils 1.4.1: Apache-2.0

Check after `dbt deps`: `head -2 dbt_packages/dbt_utils/LICENSE` prints the Apache License, Version 2.0 heading.

A generated dbt docs site embeds the source of macros from dbt-adapters (shown as `macro.dbt.` entries), dbt-duckdb and dbt_utils, in `site/dbt-docs/index.html` after `python scripts/build_site.py`. That source stays under the license of its package, listed here, and is not covered by the license of this repo. Check after a build: `grep -c "macro.dbt_utils." site/dbt-docs/index.html` prints a number above zero.

Check where the macros come from: `python -c "import importlib.metadata as m; print([str(f) for f in m.files('dbt-adapters') if 'global_project' in str(f)][:3])"` prints paths under `dbt/include/global_project`.

The same file is built on the docs page that ships with dbt-core (`dbt/task/docs/index.html`). That page holds bundled third-party JavaScript, for example jQuery UI. The bundled code keeps its own licenses, which are not listed one by one here, and is not covered by the license of this repo. Check after a build: `grep -c "Copyright jQuery Foundation" site/dbt-docs/index.html` prints a number above zero.
