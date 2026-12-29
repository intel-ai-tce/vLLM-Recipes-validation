# Major validation historical archive (Patch 1)

Major validation is prioritized ahead of sweeping. This backfill covers Xeon 6,
Xeon 7, and XPU major validation workflows. It **does not** alter existing
validation runs, model reports, release comparisons, or the `report` branch.

## Ownership and destination

- **Source code:** `intel-ai-tce/vLLM-Recipes-validation` (latest `main`).
- **Default archive target:** `intel-sandbox/vLLM-Recipes-validation`.
- Source and destination can be changed through workflow inputs.
- Original ZIP bytes are uploaded as monthly GitHub Release assets, not Git commits.
- Each asset is identified by source workflow run ID, attempt and artifact ID.
- Each ZIP also has a persistent per-artifact JSON sidecar with checksum, run
  metadata and model pass/fail summary when available.
- The output JSON inventories missing, expired and available artifacts.

## Prerequisites

Create `MAJOR_ARCHIVE_TOKEN` as a source-repository Actions secret, using a
fine-grained PAT or equivalent token with **Actions read** on the source repo
and **Contents write** on the target repo. Restrict repository access to the
specific repos. The runner needs `gh` CLI, Python 3.10+, network access to
both GitHub repos, and labels `self-hosted, linux, x64, xeon4, recipe-validation`.

Do not make public releases of internal/private benchmark data. The destination
repository visibility and release access policy must be approved before
setting `dry_run=false`.

## Execution

1. Run Actions → **Backfill Major Validation Archive**.
2. Keep `dry_run=true` and initially choose `platform=xeon6`, `limit=10`.
3. Download/review `major-archive-inventory.json` from the workflow run.
4. Confirm intended destination and data classification.
5. Re-run with `dry_run=false`; repeat for `xeon7` and `xpu`.
6. Use `limit=0` for a full historical scan (can be expensive).

Locally: `GH_TOKEN=... python3 scripts/archive/backfill_major.py --platform xpu --limit 20 --dry-run`.

## Limitations / next patch

Expired Actions artifact bytes are unrecoverable from the Actions API. Existing
`validated-*` history and `report` branch may still preserve summaries; this
patch deliberately does **not** claim missing original artifacts can be restored.
Historical logs, recovered comparison summaries, normalized model-level JSON,
per-run report-branch indexes, and automated triggers are follow-up work.

Release assets should be audited before using the archive for compliance or
long-term storage. Verify repository visibility, retention policies, archive
size, and access control. Releases do not inherently guarantee immutability:
repo administrators can replace/delete assets.
