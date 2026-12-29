# Major validation Wiki

The Publish Major Validation Archive workflow renders pages from index.json and
stores them under report:major/archive/wiki/ and in the major-archive-report
artifact. No extra token is needed for this part. Pages are generated for each
platform, with history, compatibility, raw performance and non-pass outcomes.
Versions and images fall back to model runtime metadata; version-specific branch history is retained even when Actions runs are unavailable. Performance is not a controlled comparison.

To publish to Wiki, enable Wiki and initialize its Home page in the current
repository. GitHub's workflow token is not reliably supported for Wiki Git
writes. Optionally configure MAJOR_WIKI_TOKEN with organization-approved access
for Wiki Git pushes (a classic PAT with repo scope where allowed, authorized
for SSO if needed). Do not use a cross-repository token unnecessarily. Without
this secret the workflow skips Wiki push; copy pages manually instead.
The workflow only copies generated Major-*.md pages and never replaces Home
or _Sidebar. Add a link to Major-Validation-Dashboard from Home once.
Review the data before enabling publication on a public repository.

Xeon 6 release pages (history, compatibility, performance and failures) use
one representative run per numeric release. A run must have a summary matching
the discovered catalog exactly; explicit single-model and image-override runs
are excluded. Prefer workflow success, then the newest run number and attempt.
Model failures do not disqualify a complete run. Major-xeon6-All-Runs retains
all execution records; the archive index and overview coverage counts remain
unfiltered. Xeon 7 and XPU selection is unchanged. Missing catalog evidence
means a run is shown only in All Runs, not the release comparison.
