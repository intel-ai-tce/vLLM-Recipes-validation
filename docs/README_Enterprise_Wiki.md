# Enterprise Wiki synchronization — phase 1

Configure repository variables CONFLUENCE_URL, CONFLUENCE_SPACE_KEY,
CONFLUENCE_PARENT_PAGE_ID and ENTERPRISE_WIKI_SYNC_ENABLED=true, plus the
CONFLUENCE_TOKEN secret. Use an approved token and internal runner with trusted TLS.

Run Enterprise Wiki Sync manually with mode `check` first, then `write-test`
 twice to verify creation and update. The test page is retained for inspection;
 no existing report pages are modified. Do not run from untrusted branches.
 The workflow is independent of benchmark workflows and does not publish reports yet.
