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
