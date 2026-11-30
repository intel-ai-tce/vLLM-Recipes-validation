"""Generate XPU reports from full validation artifacts and actual runner jobs."""
import argparse
import json
import math
import os
import re
import subprocess
import tempfile
from html import escape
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


def make_email(latest, baseline, hardware, runner, repo, report_url):
    from report_notifications import make_notification

    run, data, meta = latest
    previous_run, previous_data, previous_meta = baseline or ({}, {}, {})
    mode = "comparison" if baseline else "baseline"
    date = data.get("run_date") or meta.get("run_date") or run["created_at"][:10]
    title = f"vLLM Recipes XPU Weekly {mode.title()} Report: {hardware} ({runner[0]}) - {date}"
    notice = make_notification(previous_data, data, repo,
                               previous_run.get("html_url", ""), run["html_url"])
    old = {r["model"]: r for r in previous_data.get("models", [])}
    new = {r["model"]: r for r in data["models"]}
    # Match the Markdown report's comparable model policy.
    for field, group in notice["performance"].items():
        group["rows"] = [r for r in group["rows"]
                         if cell(new[r["model"]], old[r["model"]], field)[1] != "-"]
    if not baseline:
        notice["newly_tested"] = []
    def e(value):
        return escape(str(value if value is not None else "-"), quote=True)
    font = "font-family:Aptos,Arial,sans-serif;font-size:11pt;"
    style = font + "border:1px solid #cbd5e1;padding:6px;vertical-align:top;"
    def td(value, header=False, color=""):
        tag = "th" if header else "td"
        extra = "background:#e8eef5;text-align:left;" if header else ""
        return f'<{tag} style="{style}{extra}{color}">{e(value)}</{tag}>'
    html = [f'<html><body style="{font}"><h2 style="{font}font-size:16pt;">{e(title)}</h2>',
            f'<p style="{font}"><b>Hardware:</b> {e(hardware)}<br><b>Runner:</b> {e(runner[0])} / {e(runner[1])}<br>',
            f'<b>Latest:</b> <a href="{e(run["html_url"])}">#{e(run["run_number"])}</a><br>']
    if baseline:
        html.append(f'<b>Reference:</b> <a href="{e(previous_run["html_url"])}">#{e(previous_run["run_number"])}</a><br>')
    else:
        html.append('<b>Mode:</b> Standalone baseline (no comparison)<br>')
    html.append(f'<a href="{e(report_url)}">GitHub report and artifacts</a></p>')
    for label, entry in [("Latest", latest), ("Reference", baseline)]:
        if entry:
            tools = entry[2].get("recipe_tools", {})
            html.append(f'<p style="{font}"><b>{label} image:</b> {e(tools.get("image"))} ({e(tools.get("image_id"))})<br><b>{label} tools:</b> {e(tools.get("repository"))} @ {e(tools.get("commit"))}</p>')
    html.append('<p style="' + font + '">' + ' &middot; '.join(f'<b>{k.title()}:</b> {e(data.get(k, 0))}' for k in ("tested", "passed", "failed", "skipped")) + '</p>')
    headers = ["Model", "Status", "TP / DP"]
    if baseline:
        headers += ["Previous status", "Previous TP / DP"]
    fields = [("output_throughput", "Output tok/s", 1), ("p99_ttft_ms", "P99 TTFT ms", -1), ("p99_tpot_ms", "P99 TPOT ms", -1)]
    for _, label, _ in fields:
        headers.append(label)
        if baseline:
            headers += ["Previous " + label, "Change %"]
    headers.append("Error / skip reason")
    html.append(f'<table style="{font}border-collapse:collapse;"><thead><tr>' + ''.join(td(h, True) for h in headers) + '</tr></thead><tbody>')
    status_colors = {"PASS": "color:#166534;", "FAIL": "color:#b91c1c;", "SKIP": "color:#64748b;"}
    for model, row in sorted(new.items(), key=lambda item: item[0].lower()):
        before = old.get(model)
        cells = [td(model), td(row.get("status"), color=status_colors.get(row.get("status"), "")), td(row.get("parallelism_label"))]
        if baseline:
            status = before.get("status") if before else "NEW"
            cells += [td(status, color=status_colors.get(status, "")), td(before.get("parallelism_label") if before else "-")]
        for field, _, direction in fields:
            value, delta = cell(row, before, field)
            cells.append(td(value))
            if baseline:
                color = ""
                if delta != "-":
                    change = (metric(row, field) / metric(before, field) - 1) * 100
                    if abs(change) >= 3:
                        color = "color:#166534;" if change * direction > 0 else "color:#b91c1c;"
                cells += [td(cell(before, None, field)[0] if before else "-"), td(delta, color=color)]
        cells.append(td(row.get("skip_reason") or row.get("error") or "-"))
        html.append('<tr>' + ''.join(cells) + '</tr>')
    html.append('</tbody></table>')
    if baseline:
        removed = sorted(old.keys() - new.keys())
        if removed:
            html.append('<p><b>Models absent from latest:</b> ' + ', '.join(map(e, removed)) + '</p>')
        html.append('<p>Changes are omitted for non-PASS or different/unknown TP/DP. Green/red indicates improvement/regression of at least 3%; review benchmark settings and image changes before attributing regressions.</p>')
    html.append('</body></html>')
    notice.update({"report_type": "xpu_weekly", "comparison_mode": mode,
                   "title": title, "email_subject": title, "date": date,
                   "hardware": hardware, "runner_tag": runner[0], "runner_name": runner[1],
                   "skipped": data.get("skipped", 0), "previous_run_id": previous_data.get("run_id", ""),
                   "report_url": report_url, "exact_report_url": report_url,
                   "report_history_url": f"https://github.com/{repo}/actions/workflows/weekly-xpu-report.yml",
                   "wiki_url": "", "email_html": "\n".join(html)})
    return notice


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--notification', type=Path)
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
    baseline = reference[0] if reference else None
    args.output.write_text(render(latest, baseline, hardware, runner), encoding="utf-8")
    if args.notification:
        report_url = f"https://github.com/{repo}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
        notification = make_email(latest, baseline, hardware, runner, repo, report_url)
        args.notification.write_text(json.dumps(notification, indent=2) + "\n", encoding="utf-8")


if __name__ == '__main__':
    main()
