"""Generate XPU reports from full validation artifacts and actual runner jobs."""
import argparse
import json
import math
import os
import re
import subprocess
import tempfile
from pathlib import Path


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True)


def api(path):
    return json.loads(gh("api", path))


def pages(path, key):
    return [item for page in json.loads(gh("api", "--paginate", "--slurp", path))
            for item in page[key]]


def identify(repo, run):
    jobs = pages(f"repos/{repo}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page=100", "jobs")
    for job in jobs:
        labels = {label.lower() for label in job.get("labels", [])}
        tags = labels & {"3c", "4c"}
        if job["name"] == "validate" and len(tags) == 1 and job.get("runner_name"):
            return next(iter(tags)), job["runner_name"]
    return None


def load(repo, run, hardware):
    artifacts = pages(f"repos/{repo}/actions/runs/{run['id']}/artifacts?per_page=100", "artifacts")
    pattern = re.compile(r"xpu-([a-z][a-z0-9_]*)-weekly-" + str(run["run_number"]) + r"$")
    for artifact in artifacts:
        match = pattern.fullmatch(artifact["name"])
        if not match or artifact["expired"] or (hardware and match[1] != hardware):
            continue
        with tempfile.TemporaryDirectory() as directory:
            gh("run", "download", str(run["id"]), "--repo", repo,
               "--name", artifact["name"], "--dir", directory)
            root = Path(directory)
            for path in sorted(root.rglob("weekly-summary.json"), key=lambda p: len(p.parts)):
                discovery = path.parent / "discovery.json"
                metadata = path.parent / "run-metadata.json"
                if not discovery.is_file() or not metadata.is_file():
                    continue
                data = json.loads(path.read_text())
                meta = json.loads(metadata.read_text())
                expected = f"run-{run['run_number']}-attempt-{run['run_attempt']}"
                if meta.get("run_id") != expected:
                    continue
                # Reject single-model or incomplete runs rather than silently
                # treating them as full catalog baselines.
                count = json.loads(discovery.read_text()).get("count")
                rows = data.get("models", [])
                if not count or len({r['model'] for r in rows}) != count:
                    continue
                return match[1], data, meta
    return None


def esc(value):
    return str(value if value is not None else "-").replace("|", "\\|").replace("\n", " ")


def metric(row, key):
    try:
        value = float((row.get("metrics") or {})[key])
        return value if math.isfinite(value) else None
    except (KeyError, TypeError, ValueError):
        return None


def cell(row, old, key):
    value = metric(row, key)
    if row.get("status") != "PASS" or value is None:
        return "-", "-"
    previous = metric(old, key) if old else None
    delta = "-"
    if (old and old.get("status") == "PASS" and previous and previous > 0
            and row.get("parallelism_label") not in (None, "", "Unknown", "N/A")
            and row.get("parallelism_label") == old.get("parallelism_label")):
        delta = f"{(value / previous - 1) * 100:+.1f}%"
    return f"{value:.2f}", delta


def render(latest, baseline, hardware, runner):
    run, data, meta = latest
    previous = {r['model']: r for r in baseline[1]['models']} if baseline else {}
    lines = [f"# Weekly XPU {'Comparison' if baseline else 'Baseline'} Report", "",
             f"**Hardware:** {hardware} · **Runner:** {runner[0]} / {runner[1]}", "",
             f"**Latest:** [{run['run_number']}]({run['html_url']})", ""]
    if baseline:
        lines += [f"**Reference:** [{baseline[0]['run_number']}]({baseline[0]['html_url']})", ""]
    for label, entry in [("Latest", latest), ("Reference", baseline)]:
        if entry:
            tools = entry[2].get("recipe_tools", {})
            lines += [f"**{label} image:** {esc(tools.get('image'))} ({esc(tools.get('image_id'))})  ",
                      f"**{label} tools:** {esc(tools.get('repository'))} @ {esc(tools.get('commit'))}", ""]
    lines += [" · ".join(f"**{k.title()}:** {data.get(k, 0)}" for k in ("tested", "passed", "failed", "skipped")), ""]
    headers = ["Model", "Status", "TP / DP"]
    if baseline:
        headers += ["Previous status", "Previous TP / DP"]
    for title in ("Output tok/s", "P99 TTFT ms", "P99 TPOT ms"):
        headers.append(title)
        if baseline:
            headers += ["Previous " + title, "Change %"]
    headers.append("Error / skip reason")
    def line(values):
        return "| " + " | ".join(map(esc, values)) + " |"
    lines += [line(headers), line(["---"] * len(headers))]
    for row in sorted(data['models'], key=lambda r: r['model'].lower()):
        old = previous.get(row['model'])
        values = [row['model'], row.get('status'), row.get('parallelism_label')]
        if baseline:
            values += [old.get('status') if old else 'NEW', old.get('parallelism_label') if old else '-']
        for key in ('output_throughput', 'p99_ttft_ms', 'p99_tpot_ms'):
            value, delta = cell(row, old, key)
            values.append(value)
            if baseline:
                values += [cell(old, None, key)[0] if old else '-', delta]
        values.append(row.get('skip_reason') or row.get('error') or '-')
        lines.append(line(values))
    removed = sorted(previous.keys() - {r['model'] for r in data['models']})
    if removed:
        lines += ['', '## Models absent from latest run', '', *[f'- {esc(m)}' for m in removed]]
    if baseline:
        lines += ['', 'Changes are relative to the reference. Positive throughput and negative latency are improvements. Changes are omitted for non-PASS or different/unknown TP/DP. Benchmark settings and image changes must be reviewed before attributing regressions.']
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    repo = os.environ['GH_REPO']
    hardware = os.environ.get('HARDWARE', '')
    tag = os.environ.get('RUNNER_TAG', '')
    mode = os.environ.get('MODE', 'auto')
    latest_id = os.environ.get('LATEST_RUN_ID', '')
    baseline_id = os.environ.get('BASELINE_RUN_ID', '')
    if mode == 'baseline' and baseline_id:
        raise SystemExit('baseline_run_id is not valid in baseline mode')
    workflow = api(f'repos/{repo}/actions/workflows/weekly-xpu.yml')['id']
    runs = pages(f'repos/{repo}/actions/workflows/{workflow}/runs?status=completed&branch=main&per_page=100', 'workflow_runs')
    def select(run_id, before=None, runner=None):
        candidates = [api(f'repos/{repo}/actions/runs/{run_id}')] if run_id else runs
        for run in candidates:
            if (run['workflow_id'] != workflow or run['status'] != 'completed'
                    or run['head_branch'] != 'main' or run['conclusion'] not in ('success', 'failure')
                    or (before and run['run_number'] >= before)):
                continue
            identity = identify(repo, run)
            if not identity or (tag and identity[0] != tag) or (runner and runner != identity):
                continue
            loaded = load(repo, run, hardware)
            if loaded:
                hw, data, meta = loaded
                return (run, data, meta), hw, identity
        return None
    selected = select(latest_id)
    if not selected:
        raise SystemExit('No matching completed full-catalog XPU validation artifact found')
    latest, hardware, runner = selected
    reference = None
    if mode != 'baseline':
        reference = select(baseline_id, latest[0]['run_number'], runner)
        if not reference and (mode == 'comparison' or baseline_id):
            raise SystemExit('No earlier full-catalog run with the same hardware, runner tag and physical runner name')
    args.output.write_text(render(latest, reference[0] if reference else None, hardware, runner))


if __name__ == '__main__':
    main()
