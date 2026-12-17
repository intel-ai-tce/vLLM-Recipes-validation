# Xeon 7 major-version validation (temporary Xeon 6 recipe fallback)

The physical validation target is **Xeon 7** (`HARDWARE=xeon7`), while
Recipes discovery and `serve_with_recipe.sh` use the published **Xeon 6**
renderings (`RECIPE_HARDWARE=xeon6`). This does **not** establish native Xeon 7
recipe support. Each model result records both IDs.

## Runner setup

Register a self-hosted Linux/x64 runner with labels `xeon7`,
`recipe-validation`, and `local` (or `aws`). It needs working Docker, Git,
Python 3, and access to the existing Hugging Face cache. Set repository variable
`HF_HOME` to an absolute, writable directory, and set the `HF_TOKEN` secret.

## Run the workflow

Actions → **Major Version Xeon 7 Recipe Validation** → Run workflow.
Choose the pinned release, start with one model, then clear the model field for
full-catalog validation. The default image is the pinned official CPU image
`vllm/vllm-openai-cpu:vX.Y.Z-x86_64`; check Xeon 7 compatibility first.

The workflow reuses `scripts/weekly.sh` with 100 measured prompts, 3 measured
benchmark repetitions per model, and the existing warmup/runtime settings.
Results publish to `validated-xeon7-vX.Y.Z` and `xeon7-major-*` artifacts,
separate from the Xeon 6 catalog.

Once at least two full-release catalogs exist, run **Major Version Xeon 7
Comparison Report** (or let it trigger after validation completes). The report
is under `report:major/xeon7/`, separate from Xeon 6's `report:major/`.
The Xeon 7 report workflow does not send the existing Xeon 6-branded Power
Automate email; configure a Xeon 7 email flow separately if needed.

**Caution:** these results measure Xeon 6 recipe configurations on Xeon 7.
Do not interpret them as performance-tuned Xeon 7 Recipes.
