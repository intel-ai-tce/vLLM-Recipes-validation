"""Compare full-catalog major XPU validation runs across releases."""
import argparse
import json
import os
import re
import tempfile
from pathlib import Path

import report_weekly_xpu as weekly


def identify(repo, run):
    path = (f"repos/{repo}/actions/runs/{run['id']}/attempts/"
            f"{run['run_attempt']}/jobs?per_page=100")
    for job in weekly.pages(path, "jobs"):
        tags = {label.lower() for label in job.get("labels", [])} & {"1c", "3c", "4c"}
        if job["name"] == "validate" and len(tags) == 1 and job.get("runner_name"):
            return next(iter(tags)), job["runner_name"]
    return None


def load(repo, run, hardware):
    path = f"repos/{repo}/actions/runs/{run['id']}/artifacts?per_page=100"
    pattern = re.compile(r"xpu-([a-z][a-z0-9_]*)-major-"
                         + str(run["run_number"]) + "-" + str(run["run_attempt"]))
    for artifact in weekly.pages(path, "artifacts"):
        match = pattern.fullmatch(artifact["name"])
        if not match or artifact["expired"] or (hardware and hardware != match[1]):
            continue
        with tempfile.TemporaryDirectory() as directory:
            weekly.gh("run", "download", str(run["id"]), "--repo", repo,
                      "--name", artifact["name"], "--dir", directory)
            for path in sorted(Path(directory).rglob("weekly-summary.json"),
                               key=lambda p: len(p.parts)):
                root = path.parent
                required = [root / name for name in (
                    "discovery.json", "run-metadata.json", "major-run-metadata.json")]
                if not all(p.is_file() for p in required):
                    continue
                discovery, meta, major = [json.loads(p.read_text()) for p in required]
                data = json.loads(path.read_text())
                expected = f"major-xpu-{run['run_number']}-attempt-{run['run_attempt']}"
                if meta.get("run_id") != expected:
                    continue
                if major.get("test_model") or major.get("skip_models"):
                    continue
                if not major.get("requested_version"):
                    continue
                if not discovery.get("count") or len({r["model"] for r in data.get("models", [])}) != discovery["count"]:
                    continue
                meta["major"] = major
                return match[1], data, meta
    return None


def version(entry):
    return entry[2]["major"]["requested_version"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--notification", required=True, type=Path)
    args = parser.parse_args()
    repo = os.environ["GH_REPO"]
    hardware = os.environ.get("HARDWARE", "")
    tag = os.environ.get("RUNNER_TAG", "")
    mode = os.environ.get("MODE", "auto")
    latest_id = os.environ.get("LATEST_RUN_ID", "")
    baseline_id = os.environ.get("BASELINE_RUN_ID", "")
    if mode == "baseline" and baseline_id:
        raise SystemExit("baseline_run_id cannot be used in baseline mode")
    workflow = weekly.api(f"repos/{repo}/actions/workflows/major-version-xpu.yml")["id"]
    runs = weekly.pages(f"repos/{repo}/actions/workflows/{workflow}/runs?status=completed&branch=main&per_page=100", "workflow_runs")
    runs.sort(key=lambda r: r["run_number"], reverse=True)

    def select(run_id, before=None, runner=None, exclude_version=None):
        candidates = [weekly.api(f"repos/{repo}/actions/runs/{run_id}")] if run_id else runs
        for run in candidates:
            if (run["workflow_id"] != workflow or run["status"] != "completed"
                    or run["head_branch"] != "main" or run["conclusion"] not in ("success", "failure")
                    or (before is not None and run["run_number"] >= before)):
                continue
            identity = identify(repo, run)
            if not identity or (tag and identity[0] != tag) or (runner and identity != runner):
                continue
            loaded = load(repo, run, hardware)
            if loaded:
                hw, data, meta = loaded
                entry = (run, data, meta)
                if version(entry) != exclude_version:
                    return entry, hw, identity
        return None

    selected = select(latest_id)
    if not selected:
        raise SystemExit("No matching full-catalog major XPU artifact found")
    latest, hardware, runner = selected
    reference = None
    if mode != "baseline":
        reference = select(baseline_id, latest[0]["run_number"], runner, version(latest))
        if not reference and (mode == "comparison" or baseline_id):
            raise SystemExit("No earlier different-release run on the same physical runner")
    baseline = reference[0] if reference else None
    release = f"{version(baseline)} -> {version(latest)}" if baseline else version(latest)
    report = weekly.render(latest, baseline, hardware, runner)
    report = report.replace("# Weekly XPU", "# Major Version XPU", 1)
    heading, rest = report.split("\n", 1)
    settings = [f"**Releases:** {weekly.esc(release)}", ""]
    for label, entry in (("Latest", latest), ("Reference", baseline)):
        if entry:
            major = entry[2]["major"]
            settings += [f"**{label} benchmark:** {weekly.esc(major.get('bench_num_prompts'))} prompts; "
                         f"{weekly.esc(major.get('bench_num_runs'))} runs; "
                         f"image: {weekly.esc(major.get('vllm_image'))}", ""]
    if baseline and any(latest[2]["major"].get(k) != baseline[2]["major"].get(k)
                        for k in ("bench_num_prompts", "bench_num_runs", "recipes_base_url")):
        settings += ["**Warning:** Benchmark settings differ across releases; interpret changes cautiously.", ""]
    args.output.write_text(heading + "\n\n" + "\n".join(settings) + "\n" + rest, encoding="utf-8")
    report_url = f"https://github.com/{repo}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    notice = weekly.make_email(latest, baseline, hardware, runner, repo, report_url)
    for key in ("title", "email_subject", "email_html"):
        notice[key] = notice[key].replace("XPU Weekly", "XPU Major Version")
    for key in ("title", "email_subject"):
        notice[key] += f" [{release}]"
    notice["report_type"] = "xpu_major"
    notice["report_history_url"] = f"https://github.com/{repo}/actions/workflows/major-version-xpu-report.yml"
    notice["latest_version"] = version(latest)
    notice["baseline_version"] = version(baseline) if baseline else ""
    args.notification.write_text(json.dumps(notice, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
