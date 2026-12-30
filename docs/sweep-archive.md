# Sweeping results archive

Run **Publish Sweeping Results Archive** with `dry_run=true` first. Download
`sweep-archive-report` to inspect the generated index and Markdown. Then run
with `dry_run=false` to backfill available artifacts, publish the report branch
and optionally publish Wiki pages. Subsequent completed Xeon, XPU and manual
sweeps trigger the same scan automatically. Existing archived artifact IDs are
skipped. The major archive concurrency group serializes report branch writes.

The workflow uses the current repository, Xeon4 runner and existing
`MAJOR_WIKI_TOKEN`. No AIHub upload is performed. Add a link to
`Sweep-Results-Dashboard` in Wiki Home/sidebar manually if desired.

Original ZIPs and extracted original HTML/summary files are stored in monthly
`sweep-archive-YYYY-MM` releases. HTML links download the file; GitHub is not an
HTML hosting service. Open locally; any external report dependencies may need
files from the ZIP. Failed, expired and missing artifacts remain visible.
The index does not reconstruct expired artifacts or infer missing GPU counts.
Summary values come from one recorded stage (scheduler, concurrency, then
parallel layout); no best-candidate recalculation. Missing fields remain blank.
Manual B200 imports use their normalized sweep artifact, not AIHub bundles.

## Unified portal and HTML hosting

Both publishers regenerate Wiki Home from the two existing dashboards. Home is managed by automation; keep custom content on another page. Sweep publication reindexes original release ZIPs and checks their SHA256 without replacing assets. This adds download time. Version provenance distinguishes Docker tags from observed runtime. Configuration columns may include preceding-stage recommendations; performance remains from the named stage.

Pages is disabled by default. Confirm organization-approved private visibility before enabling it. Select **GitHub Actions** as Pages source, not a branch. Set repository variable `SWEEP_PAGES_ENABLED=true` only after approval. Run Publish Sweep HTML Pages manually, verify access with an unauthorized account, then set `SWEEP_PAGES_BASE_URL` to the actual deployed site URL and run Publish Sweeping Results Archive (dry_run=false). The separate Pages workflow deploys archived HTML only; it does not deploy raw ZIPs. Disable the variable and remove the Pages URL variable if hosting must stop; also disable Pages itself to remove existing public access. Original HTML is trusted benchmark output and may contain internal data or external dependencies.
