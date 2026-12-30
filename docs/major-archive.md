# Major validation historical archive (Patch 1)

Major validation is prioritized ahead of sweeping. This backfill covers Xeon 6,
Xeon 7, and XPU major validation workflows. It **does not** alter existing
validation runs, model reports, release comparisons, or the `report` branch.

## Ownership and destination

- The executing repository is both artifact source and archive destination.
- GitHub Actions automatically supplies `GITHUB_REPOSITORY`; no repository
  names or source/target inputs are required. Public and private repositories
  maintain independent archives.
- Original ZIP bytes are uploaded as monthly GitHub Release assets, not Git commits.
- Each asset is identified by source workflow run ID, attempt and artifact ID.
- Each ZIP also has a persistent per-artifact JSON sidecar with checksum, run
  metadata and model pass/fail summary when available.
- The output JSON inventories missing, expired and available artifacts.

## Prerequisites

No custom PAT or repository secret is required in Actions. The built-in
`GITHUB_TOKEN` uses `actions: read` and `contents: write`. Organization policy
must permit these permissions. The runner needs `gh` CLI, Python 3.10+,
network access to GitHub, and labels `self-hosted, linux, x64, xeon4,
recipe-validation`.

Do not make public releases of internal/private benchmark data. The destination
repository visibility and release access policy must be approved before
setting `dry_run=false`.

## Execution

The unified workflow defaults to platform=all, limit=0, and dry_run=false. Select dry_run=true for inventory only.

1. Run Actions → **Publish Major Validation Archive**.
2. Keep `dry_run=true` and initially choose `platform=xeon6`, `limit=10`.
3. Download/review `major-archive-inventory.json` from the workflow run.
4. Confirm intended destination and data classification.
5. Re-run with `dry_run=false`; repeat for `xeon7` and `xpu`.
6. Use `limit=0` for a full historical scan (can be expensive).

Locally, from the intended repository checkout with authenticated `gh`:
`python3 scripts/archive/backfill_major.py --platform xpu --limit 20 --dry-run`.
The script uses `GITHUB_REPOSITORY`, then `GH_REPO`, then `gh repo view`
to resolve one repository for both reads and writes.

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

## Permanent index (Patch 2)

The unified workflow automatically publishes after backfill. It rebuilds
`report:major/archive/index.json` and `Major-Validation.md` from release ZIPs,
checks SHA-256 against sidecars, and recovers matching historical summary files
from validated branches. Missing runs remain visible. The report branch must
already exist. Subsequent completed major workflows trigger archival and rebuild.
The workflow uses the current repository and its built-in token. It never
executes files from downloaded artifacts. Review public-repository data before
publishing. Wiki publication is not included; the Markdown can be copied to Wiki.
