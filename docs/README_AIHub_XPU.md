# Export XPU Recipes concurrency sweeps to AI Benchmarking Hub

The converter is independent of GitHub Actions. It uses Python 3.9+ standard library only. It does not rerun benchmarks, execute archived shell scripts, or upload results. PerfSpect must be installed on the original benchmark server. Keep the original benchmark-time environment and configuration.

## Manual sweep conversion

After a successful Recipes Tool concurrency or full sweep, retain the generated output:

```text
output/
  env.sh
  sweep/
    run_concurrency_sweep.sh
    parallel-layout-config.yml
    concurrency-recommendation.json
    results/concurrency-tuning/<candidate>/run=*.json
```

Validation workflow artifacts additionally contain `sweep-metadata.json` and `recipe-tools.json`. Extract ZIP artifacts before conversion. The script accepts either the output root or the generated sweep directory (with `env.sh` in its parent). For other environment file locations, pass `--env-file`. The supported launcher must use `parallel-layout-config.yml`, random dataset and unlimited request rate. Other launcher layouts are rejected rather than guessed.

On the original model server, collect hardware information:

```bash
mkdir -p "$HOME/aihub-export/perf"
perfspect report --format json --output "$HOME/aihub-export/perf"
find "$HOME/aihub-export/perf" -type f -name '*.json'
```

Identify the single PerfSpect report JSON. Use the actual benchmark-time vLLM version, not the current version of an unrelated environment. For a retained original Docker image, query its immutable image ID:

```bash
docker run --rm --network none --entrypoint python3 ORIGINAL_IMAGE_ID \
  -c 'import importlib.metadata; print(importlib.metadata.version("vllm"))'
```

From the validation repository, run (replace paths and image/version with your actual values):

```bash
python3 scripts/convert_sweep_xpu_to_aihub.py \
  --source /path/to/output \
  --perfspect /path/to/perfspect-report.json \
  --output "$HOME/aihub-export/bundle" \
  --version YOUR_VERIFIED_VERSION \
  --image vllm/vllm-openai-xpu:YOUR_ORIGINAL_TAG \
  --hardware arc_pro_b70 \
  --csp on-prem
```

For AWS use `--csp aws`. For a native non-Docker run use `--image native` to identify the deployment; Hub acceptance of this label has not been verified. `--image` can be omitted if `recipe-tools.json` records it. `--run-url` is optional for manual runs. Metadata is inferred from native records when the validation wrapper metadata is absent. Do not use a later hardware snapshot if the server configuration changed. Inspect environment and results for secrets before sharing.

## Historical GitHub Actions sweep

Select **Convert XPU Sweep to AIHub** in Actions. Enter the original sweep run number, attempt (blank = latest), unique original runner label, and verified vLLM version if needed. All steps execute on that self-hosted runner, including GitHub API discovery. The runner must have `gh`, `jq`, Python, PerfSpect, and authorized network access; Docker is required for image-based version probing. The runner name, hostname and CPU topology and historical DRM render-node count are checked. Artifacts must still be retained. If the runner label is shared, the job can land on the wrong runner and will fail safely.

## Output and import

Upload only `concurrency-sweep.zip` to https://aibenchmarkinghub.intel.com/help/results-import. The separate `recommendation.json`, `summary.md`, and `concurrency-config.yml` preserve aggregate results and effective parameters. One real median-throughput repetition per valid concurrency is included; aggregate numbers can differ from Hub plots. SLA-ineligible but valid points are retained. Warmups, scheduler, parallel-layout and runtime candidate results are excluded. No synthetic metrics are generated. Review the output before importing.

## XPU-specific notes

Use the original B70/B60 host and original device visibility environment. The workflow checks runner identity, hostname, CPU topology and DRM node count; these do not prove unchanged GPU models, firmware or affinity. Review the archived `xpu-devices.json` and current PerfSpect inventory before import. The process-visible device list is recorded in the manifest description when available. Context-length, parallel-layout, scheduler and runtime sweeps are excluded. A completed concurrency recommendation is required. The exporter currently expects the same generated concurrency launcher and native result layout as Xeon; unfamiliar layouts fail rather than being silently converted.
