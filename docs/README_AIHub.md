# Export Xeon Recipes concurrency sweeps to AI Benchmarking Hub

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
python3 scripts/convert_sweep_xeon6_to_aihub.py \
  --source /path/to/output \
  --perfspect /path/to/perfspect-report.json \
  --output "$HOME/aihub-export/bundle" \
  --version 0.35.0 \
  --image vllm/vllm-openai-cpu:v0.35.0-x86_64 \
  --hardware xeon6 \
  --csp on-prem
```

For AWS use `--csp aws`. For a native non-Docker run use `--image native` to identify the deployment; Hub acceptance of this label has not been verified. `--image` can be omitted if `recipe-tools.json` records it. `--run-url` is optional for manual runs. Metadata is inferred from native records when the validation wrapper metadata is absent. Do not use a later hardware snapshot if the server configuration changed. Inspect environment and results for secrets before sharing.

## Historical GitHub Actions sweep

Select **Convert Xeon Sweep to AIHub** in Actions. Enter the original sweep run number, attempt (blank = latest), unique original runner label, and verified vLLM version if needed. All steps execute on that self-hosted runner, including GitHub API discovery. The runner must have `gh`, `jq`, Python, PerfSpect, and authorized network access; Docker is required for image-based version probing. The runner name, hostname and CPU topology are checked. Artifacts must still be retained. If the runner label is shared, the job can land on the wrong runner and will fail safely.

## Output and import

Upload only `concurrency-sweep.zip` to https://aibenchmarkinghub.intel.com/help/results-import. The separate `recommendation.json`, `summary.md`, and `concurrency-config.yml` preserve aggregate results and effective parameters. One real median-throughput repetition per valid concurrency is included; aggregate numbers can differ from Hub plots. SLA-ineligible but valid points are retained. Warmups, scheduler, parallel-layout and runtime candidate results are excluded. No synthetic metrics are generated. Review the output before importing.
