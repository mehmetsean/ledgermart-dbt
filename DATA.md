# Data

All data in this repo is synthetic. No data files are stored in the repo: a test run generates them with synthbiz.

Used: models are built on output of synthbiz (https://github.com/mehmetsean/synthbiz, tag v0.2.0, commit e60de623bba11135dac1794a8e883bcc9b02face). The synthbiz LICENSE file at that commit reads: Copyright (c) 2026 Mehmet Tuzunkan. All rights reserved. Check: `gh api "repos/mehmetsean/synthbiz/contents/LICENSE?ref=e60de623bba11135dac1794a8e883bcc9b02face" --jq .content | base64 -d | head -1`

Check the tag: `gh api repos/mehmetsean/synthbiz/git/refs/tags/v0.2.0 -q .object.sha` prints 1027927ee12e0ec9c456659e5f0c94736a5335b8, an annotated tag that points to the pinned commit.

Check the target: `gh api repos/mehmetsean/synthbiz/git/tags/1027927ee12e0ec9c456659e5f0c94736a5335b8 -q .object.sha` prints e60de623bba11135dac1794a8e883bcc9b02face.

Check: `gh api repos/mehmetsean/synthbiz/commits/e60de623bba11135dac1794a8e883bcc9b02face -q .sha` prints the pinned hash. The same hash is in the dev dependencies of pyproject.toml: `grep synthbiz pyproject.toml`.

Planned: a small second load of vendor and customer files with an invented change set, labeled as invented, so that snapshots have history to show.

No real ledger, bank or company data is used or stored. Any example file is planned to carry the same all rights reserved notice as the code.
