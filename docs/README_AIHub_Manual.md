# Manual recipe sweep import

Upload the original Recipes Tool sweep ZIP and PerfSpect JSON (preferred) or ZIP to a private repository release. The release preserves the source archives independently of the 90-day Actions artifact retention. Do not upload credentials or sensitive data to public releases. Run **Manual Recipe Sweep Import** with the release tag and exact asset names. The runner need not match the benchmark hardware. It needs gh, Python 3 with venv, access to PyYAML, and the existing AIHub TLS and secret setup.

The PerfSpect input must be a standalone JSON report with a GPU section, or a ZIP containing exactly one such report (the raw file is optional and preserved when included). Supply the historical vLLM version if the sweep ZIP or optional metadata ZIP does not contain `vllm-version.txt`. Docker image is optional. The importer never executes archived scripts. It supports random, unlimited-rate concurrency sweeps and selects the median output-throughput repetition per valid point. The original recommendation and all raw measurements are retained. Recipe attachment is disabled in the workflow until the AIHub hardware identifier is verified. The existing `scripts/upload_aihub.sh` is reused; enable upload only for results not already imported. A failed upload leaves the converted artifact available for inspection.

The report includes concurrency candidates; parallel-layout and scheduler raw outputs are preserved but not rendered yet. Existing Xeon/XPU workflows are unchanged. Persistent dashboard indexing is a separate enhancement.

## Submit a manual B200 sweep (preferred)

On the original benchmark host, collect PerfSpect:

```bash
perfspect report --format json --output ./perf
```

Upload the original sweep ZIP and the generated JSON report to an approved private repository release. No metadata ZIP, RAW file, NVIDIA SMI output or additional collection script is required. Obtain the historical version from the original model server environment if it is not recorded in the sweep:

```bash
python3 -c "import vllm; print(vllm.__version__)"
```

Example release creation:

```bash
gh release create manual-b200-20261224-32k-1k \
    sweep-32k-1k.zip perf/SYS03.json \
    --target main --title "B200 32K/1K manual sweep" \
    --notes "Original sweep and PerfSpect report" \
    --prerelease --latest=false
```

Run **Manual Recipe Sweep Import** with:

| Input | Example |
| --- | --- |
| release_tag | manual-b200-20261224-32k-1k |
| sweep_asset | sweep-32k-1k.zip |
| perfspect_asset | SYS03.json |
| hardware | b200 |
| accelerator | gpu |
| platform_name | SYS03 - 8x NVIDIA B200 |
| csp | on-prem |
| runner_label | xeon4 (or another available eligible runner) |
| vllm_version | 0.33.0 (verified historical version) |
| docker_image | Optional; leave blank if unknown |
| upload_to_aihub | false for initial verification |

The importer copies the original report to `perfspect.json` in both the normalized sweep artifact and the AIHub bundle. Existing metadata ZIP submissions remain supported. PerfSpect records installed GPUs, not the number used by the benchmark. Enable uploading only after verifying the report and confirming the results have not already been imported.
