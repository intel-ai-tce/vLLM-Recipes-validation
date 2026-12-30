# Enterprise Wiki synchronization — phase 1

Configure repository variables CONFLUENCE_URL, CONFLUENCE_SPACE_KEY,
CONFLUENCE_PARENT_PAGE_ID and ENTERPRISE_WIKI_SYNC_ENABLED=true, plus the
CONFLUENCE_TOKEN secret. Use an approved token and internal runner with trusted TLS.

Run Enterprise Wiki Sync manually with mode `check` first, then `write-test`
 twice to verify creation and update. The test page is retained for inspection;
 no existing report pages are modified. Do not run from untrusted branches.
 The workflow is independent of benchmark workflows and does not publish reports yet.

## Phase 2: Major validation

Run `major-plan` with platform `xeon6`, then `major-sync` after reviewing
planned changes. Repeat to verify unchanged pages are skipped. Select `all`
for all three platforms. Only main is permitted. The Wiki clone uses the
workflow token; if access is denied, configure approved Wiki read access.
Pages are managed exclusively by the publisher; manual edits are unsupported.
No deletions or attachments are implemented.

## Phase 3: Sweeping results

Run `sweep-plan` and then `sweep-sync`. Both modes include all hardware
listed in Sweep-Results-Dashboard; the major platform input is ignored.
Hardware and model pages are discovered from the generated dashboard and
hardware page links. IO sizes remain sections of model pages. Original
HTML, summary and ZIP links are retained; charts and HTML are not copied
or embedded. Access to original GitHub reports is still required.
Only reachable pages are published; removed pages are not deleted.

## Phase 4: Automatic synchronization

Successful non-dry-run Wiki publication dispatches Enterprise Wiki Sync with
`all-sync` using the repository workflow token (actions: write). Both areas
are synchronized from one Wiki checkout, so coalesced pending runs do not
lose updates to either area. Dispatch failure is a warning, not an archive
failure. A daily recovery run at 11:23 UTC also uses `all-sync`. Scheduled
runs use Xeon4. The existing ENTERPRISE_WIKI_SYNC_ENABLED variable gates
both dispatch and synchronization. Manual modes remain available.

A failed major publication does not prevent the sweep step from attempting
publication if Wiki checkout succeeded; the overall run still fails.
No separate plan is needed. Review failed Enterprise Wiki Sync runs and
rerun them after resolving the cause. No new secrets are required.

## Phase 4B: Unified parent portal

Run `portal-plan` to validate Home.md and its published destinations without
writing. Set `ENTERPRISE_WIKI_PORTAL_ENABLED=true` to permit `portal-sync`
and the portal step at the end of successful `all-sync` runs. The master
switch still applies. The portal uses the configured parent page ID, appends
one managed section on first publication, and preserves surrounding storage
content. Do not edit the managed section or its BEGIN/END paragraphs.
If Confluence normalizes those boundaries unexpectedly, publication stops;
inspect the storage format before retrying. Disabling the portal switch leaves
existing content in place. Review the parent page history after first sync.
