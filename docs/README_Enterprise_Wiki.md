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
No deletions, attachments, or scheduled triggers are implemented in this phase.

## Phase 3: Sweeping results

Run `sweep-plan` and then `sweep-sync`. Both modes include all hardware
listed in Sweep-Results-Dashboard; the major platform input is ignored.
Hardware and model pages are discovered from the generated dashboard and
hardware page links. IO sizes remain sections of model pages. Original
HTML, summary and ZIP links are retained; charts and HTML are not copied
or embedded. Access to original GitHub reports is still required.
Only reachable pages are published; removed pages are not deleted.
