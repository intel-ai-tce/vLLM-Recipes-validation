#!/usr/bin/env python3
"""Compare the newest two eligible Xeon 6 pinned-release validation runs."""
from __future__ import annotations

import argparse
import html as html_lib
import json
import re
import subprocess
import tempfile
from pathlib import Path

from compare_weekly import compare
from report_notifications import make_notification
from send_teams_report import build_email_html
from email_font import apply_aptos
from benchmark_statistics import variability_rows


def release(value: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(value).strip())
    if not match:
        raise ValueError(f"Not a pinned vLLM release: {value!r}")
    return tuple(map(int, match.groups()))


def gh(*arguments: str) -> str:
    return subprocess.check_output(["gh", *arguments], text=True)


def eligible(meta: dict) -> bool:
    """Require full catalog, pinned image, same benchmarking policy."""
    try:
        release(meta["version"])
    except (KeyError, ValueError, TypeError):
        return False
    return not meta.get("image_override") and not meta.get("model")


def legacy_metadata(summary: dict) -> dict | None:
    """Recover a pinned release from an older artifact's recorded image tag.

    This is intentionally restricted to official pinned CPU image names, never
    the workflow run number. Legacy run input equivalence is not verifiable.
    """
    recipe = summary.get("recipe_tools") or {}
    if recipe.get("source") != "image":
        return None
    image = str(recipe.get("image") or "")
    match = re.fullmatch(r"vllm/vllm-openai-cpu:(v\d+\.\d+\.\d+)-x86_64", image)
    if not match or not recipe.get("image_id"):
        return None
    return {
        "version": match.group(1),
        "runner": "legacy-unverified", "recipe_api_base": "legacy-unverified",
        "vllm_env_vars": "legacy-unverified", "recipe_tools_repo": "",
        "recipe_tools_ref": "legacy-unverified", "bench_num_prompts": "legacy-unverified",
        "model": "", "image_override": "", "legacy_inferred": True,
    }


def settings(meta: dict) -> tuple:
    """Benchmark settings; physical runner differences are reported separately."""
    return tuple(str(meta.get(k, "")) for k in (
        "recipe_api_base", "vllm_env_vars", "recipe_tools_repo",
        "recipe_tools_ref", "bench_num_prompts",
    )) + (str(meta.get("bench_num_warmups", "0")),)


def complete(summary: dict, discovery: dict | None = None) -> bool:
    """All discovered models must have terminal results; FAIL is acceptable."""
    models = summary.get("models") or []
    ids = [row.get("model") for row in models]
    if not ids or any(not mid for mid in ids) or len(set(ids)) != len(ids):
        return False
    if any(row.get("status") not in ("PASS", "FAIL") for row in models):
        return False
    if (summary.get("tested") != len(models) or
            summary.get("passed") != sum(row["status"] == "PASS" for row in models) or
            summary.get("failed") != sum(row["status"] == "FAIL" for row in models)):
        return False
    if discovery is not None:
        expected = [row.get("hf_id") for row in discovery.get("models", [])]
        if not expected or len(set(expected)) != len(expected) or set(expected) != set(ids):
            return False
        # Preserve strict model/result matching, but tolerate transient recipe
        # lookup failures outside the successfully discovered catalog.
        for err in discovery.get("discovery_errors") or []:
            if not isinstance(err, dict) or not any(
                word in str(err.get("error", "")).lower()
                for word in ("connection reset", "timed out", "timeout", "temporary failure")
            ):
                return False
    return True


def hardware(system_info: str) -> dict:
    """Read stable CPU and memory fields from collect_system_info.sh output."""
    fields = {"Architecture", "Model name", "CPU(s)", "Socket(s)",
              "Core(s) per socket", "Thread(s) per core", "NUMA node(s)"}
    result = {}
    section = ""
    for line in system_info.splitlines():
        if line.startswith("===== ") and line.endswith(" ====="):
            section = line.removeprefix("===== ").removesuffix(" =====")
            continue
        if section == "lscpu" and ":" in line:
            key, value = line.split(":", 1)
            if key.strip() in fields:
                result[key.strip()] = value.strip()
        if section == "free -h" and line.startswith("Mem:"):
            parts = line.split()
            if len(parts) > 1:
                result["Memory"] = parts[1]
    return result


def common_workloads_match(first: dict, second: dict) -> bool:
    """Verify observed benchmark policy for every model measured in both runs.

    A source change is not proof that the recipe-tool implementations are
    identical. This is a narrowly scoped, opt-in observational comparison.
    """
    old = {row["model"]: row for row in first["summary"]["models"]}
    new = {row["model"]: row for row in second["summary"]["models"]}
    comparable = [model for model in old.keys() & new.keys()
                  if old[model].get("status") == "PASS"
                  and new[model].get("status") == "PASS"]
    if not comparable:
        return False
    for model in comparable:
        a, b = old[model], new[model]
        if not a.get("workload") or not b.get("workload"):
            return False
        if a["workload"] != b["workload"]:
            return False
        if not a.get("benchmark_profile") or not b.get("benchmark_profile"):
            return False
        if a["benchmark_profile"] != b["benchmark_profile"]:
            return False
        if a.get("benchmark_trust_remote_code") != b.get("benchmark_trust_remote_code"):
            return False
    return True


def compatible(first: dict, second: dict, *, allow_tool_source_change: bool = False) -> bool:
    a, b = first["metadata"], second["metadata"]
    # Never bypass the warmup check, including for legacy metadata.
    if str(a.get("bench_num_warmups", "0")) != str(b.get("bench_num_warmups", "0")):
        return False
    if a.get("history_inferred") or b.get("history_inferred"):
        from major_history import history_compatible
        return history_compatible(first, second, allow_tool_source_change)
    # Other settings in legacy runs may be unverified, so check model IDs.
    if a.get("legacy_inferred") or b.get("legacy_inferred"):
        if allow_tool_source_change:
            return False  # An opt-in exception requires auditable metadata.
        return ({row["model"] for row in first["summary"]["models"]} ==
                {row["model"] for row in second["summary"]["models"]})
    if settings(a) == settings(b):
        return True
    if not allow_tool_source_change:
        return False
    # Only repo/ref may differ. Never relax API, env, prompts, or warmups.
    for key in ("recipe_api_base", "vllm_env_vars", "bench_num_prompts"):
        if str(a.get(key, "")) != str(b.get(key, "")):
            return False
    source_a = (first["summary"].get("recipe_tools") or {}).get("source")
    source_b = (second["summary"].get("recipe_tools") or {}).get("source")
    if {source_a, source_b} != {"github", "image"}:
        return False
    return common_workloads_match(first, second)


def latest_by_release(candidates: list[dict]) -> dict:
    """Choose the latest eligible run/attempt independently of report range."""
    def order(run):
        match = re.fullmatch(r"major-(\d+)(?:-attempt-(\d+))?",
                             str(run["summary"].get("run_id", "")))
        if not match:
            raise ValueError(f"Unrecognized major run ID: {run['summary'].get('run_id')}")
        return int(match[1]), int(match[2] or 0)

    selected = {}
    for run in candidates:
        if not eligible(run["metadata"]) or not complete(run["summary"]):
            continue
        version = release(run["metadata"]["version"])
        if version not in selected or order(run) > order(selected[version]):
            selected[version] = run
    return selected


def select_pair(candidates: list[dict], *, allow_tool_source_change: bool = False) -> tuple[dict, dict]:
    """Use the same latest eligible runs as an explicit release range."""
    by_release = latest_by_release(candidates)
    versions = sorted(by_release)
    if len(versions) < 2:
        raise ValueError("No compatible lower-release run with compatible workload: "
                         "at least two eligible releases are required")
    baseline, candidate = (by_release[v] for v in versions[-2:])
    if not compatible(baseline, candidate,
                      allow_tool_source_change=allow_tool_source_change):
        raise ValueError("No compatible lower-release run with compatible workload: "
                         f"latest runs {baseline['summary']['run_id']} and "
                         f"{candidate['summary']['run_id']} are incompatible; "
                         "older runs will not be substituted")
    return baseline, candidate


def candidates_from_artifacts(repo: str, limit: int, hardware_id: str = "xeon6",
                              recipe_hardware: str = "xeon6") -> list[dict]:
    """Use actual run artifacts scoped to the physical validation hardware."""
    api = (f"repos/{repo}/actions/workflows/major-version-{hardware_id}.yml/"
           "runs?status=completed&per_page=100")
    # --paginate emits one JSON object per page; --jq flattens consistently.
    records = gh("api", "--paginate", api, "--jq",
                 '.workflow_runs[] | select(.event == "workflow_dispatch" and .head_branch == "main") | [.id,.run_number,.run_attempt,.html_url] | @tsv')
    found = []
    for line in records.splitlines()[:limit]:
        parts = line.split("\t")
        if len(parts) != 4:
            continue
        run_id, run_number, attempt, url = parts
        artifact = f"{hardware_id}-major-{run_number}-{attempt}"
        with tempfile.TemporaryDirectory(prefix="major-report-") as directory:
            try:
                subprocess.run(["gh", "run", "download", run_id, "--repo", repo,
                                "--name", artifact, "--dir", directory], check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                print(f"Skipping run #{run_number} attempt {attempt}: artifact unavailable")
                continue
            root = Path(directory)
            meta_file = next(root.rglob("major-run-metadata.json"), None)
            summary_file = next(root.rglob("weekly-summary.json"), None)
            discovery_file = next(root.rglob("discovery.json"), None)
            system_file = next(root.rglob("system-info.txt"), None)
            if not summary_file:
                print(f"Skipping run #{run_number}: weekly-summary.json missing")
                continue
            try:
                summary = json.loads(summary_file.read_text())
                if summary.get("run_id") != f"major-{run_number}-attempt-{attempt}":
                    print(f"Skipping run #{run_number}: summary ID mismatch")
                    continue
                meta = (json.loads(meta_file.read_text()) if meta_file
                        else legacy_metadata(summary))
                # Prefer recorded per-model workload settings. Older artifacts
                # had no warmup setting and therefore used zero warmups.
                warmups = {str((m.get("workload") or {}).get("num_warmups", 0))
                           for m in summary.get("models", [])}
                if len(warmups) != 1:
                    print(f"Skipping run #{run_number}: mixed warmup policies")
                    continue
                if meta is not None:
                    meta["bench_num_warmups"] = warmups.pop()
                discovery = json.loads(discovery_file.read_text()) if discovery_file else None
                if (summary.get("hardware") != hardware_id
                        or (discovery is not None and
                            discovery.get("hardware") != recipe_hardware)
                        or any(m.get("hardware") != hardware_id
                               for m in summary.get("models", []))
                        or (hardware_id != "xeon6" and
                            (meta or {}).get("hardware") != hardware_id)
                        or (hardware_id != "xeon6" and
                            (meta or {}).get("recipe_hardware") != recipe_hardware)):
                    print(f"Skipping run #{run_number}: hardware identity mismatch")
                    continue
                if not meta or not eligible(meta):
                    print(f"Skipping run #{run_number}: ineligible/missing metadata")
                    continue
                if not complete(summary, discovery):
                    print(f"Skipping run #{run_number}: incomplete catalog/results "
                          f"(tested={summary.get('tested')}, "
                          f"recorded={len(summary.get('models') or [])})")
                    continue
            except (ValueError, OSError, TypeError) as exc:
                print(f"Skipping run #{run_number}: artifact parsing failed: {exc}")
                continue
            found.append({"metadata": meta, "summary": summary, "url": url,
                          "run_id": run_id,
                          "hardware": hardware(system_file.read_text()) if system_file else {},
                          "catalog_verified": discovery is not None,
                          "discovery_errors": (discovery or {}).get("discovery_errors") or []})
            # Scan the full window: newer-by-version may have run earlier in time.
            # Only selecting the first available pair could pick older versions.
    return found


def candidates_from_github(repo: str, limit: int, hardware_id: str = "xeon6",
                           recipe_hardware: str = "xeon6") -> list[dict]:
    """Combine artifacts and physical-hardware-scoped validation branches."""
    from major_history import candidates_from_branches, merge_candidates

    try:
        artifacts = candidates_from_artifacts(repo, limit, hardware_id, recipe_hardware)
    except subprocess.CalledProcessError as exc:
        print(f"Actions candidate discovery failed: {exc}")
        artifacts = []
    try:
        branches = candidates_from_branches(repo, artifacts, hardware_id, recipe_hardware)
    except (subprocess.CalledProcessError, ValueError) as exc:
        print(f"Branch candidate discovery failed: {exc}")
        branches = []
    return merge_candidates(artifacts, branches)


def tool_source_warning(baseline: dict, candidate: dict) -> str | None:
    """Explicitly identify comparisons involving different recipe-tool sources."""
    a = baseline["summary"].get("recipe_tools") or {}
    b = candidate["summary"].get("recipe_tools") or {}
    if a.get("source") == b.get("source"):
        return None
    return ("Recipe tooling source differs: baseline "
            f"{a.get('source', 'unknown')} ({a.get('repository') or 'image-bundled'}, "
            f"commit {a.get('commit') or 'not recorded'}); candidate "
            f"{b.get('source', 'unknown')} ({b.get('repository') or 'image-bundled'}, "
            f"commit {b.get('commit') or 'not recorded'}). "
            "Shared passing models have matching recorded workloads and benchmark "
            "profiles; tool implementation equivalence is NOT established. "
            "Interpret performance differences as observational, not release-only effects.")


def comparison_coverage(baseline: dict, candidate: dict) -> str:
    old = {row["model"]: row for row in baseline["summary"]["models"]}
    new = {row["model"]: row for row in candidate["summary"]["models"]}
    passed = sum(old[m].get("status") == "PASS" and new[m].get("status") == "PASS"
                 for m in old.keys() & new.keys())
    fixed = sum(old[m].get("status") != "PASS" and new[m].get("status") == "PASS"
                for m in old.keys() & new.keys())
    regressed = sum(old[m].get("status") == "PASS" and new[m].get("status") != "PASS"
                    for m in old.keys() & new.keys())
    return (f"Models passing both releases: {passed}; recovered: {fixed}; "
            f"validation regressions: {regressed}; new: {len(new.keys() - old.keys())}; "
            f"removed: {len(old.keys() - new.keys())}.")


def generate(baseline: dict, candidate: dict, repo: str, output: Path,
             hardware_id: str = "xeon6", recipe_hardware: str = "xeon6") -> None:
    bv = "v" + ".".join(map(str, release(baseline["metadata"]["version"])))
    cv = "v" + ".".join(map(str, release(candidate["metadata"]["version"])))
    old, new = baseline["summary"], candidate["summary"]
    document = compare(old, new, baseline["url"], candidate["url"])
    label = hardware_id.replace("xeon", "Xeon ")
    document = (document.replace("# Xeon 6 — Weekly Recipe Validation Comparison",
                                 f"# {label} — Major Release Comparison: {bv} → {cv}")
                .replace("**Previous:**", f"**Baseline ({bv}):**")
                .replace("**Latest:**", f"**Candidate ({cv}):**")
                .replace("| Previous | Latest |", "| Baseline | Candidate |")
                .replace("| Model | Previous | Latest |", "| Model | Baseline | Candidate |")
                .replace("Not tested in latest", "Not tested in candidate"))
    recipes_url = ("https://recipes.vllm.ai/browse?panel=open&hw="
                   f"{recipe_hardware}")
    scope = (f"{label} using {recipe_hardware} [vLLM Recipes]({recipes_url}) "
              f"validation on vLLM releases **{bv}** and **{cv}**.")
    # Keep this sentence directly below the Markdown report heading.
    document = document.replace("\n", "\n\n" + scope + "\n", 1)
    coverage = comparison_coverage(baseline, candidate)
    document += "\n## Major-version comparison coverage\n\n" + coverage + "\n"
    warning = tool_source_warning(baseline, candidate)
    if warning:
        document += "\n⚠️ **Benchmark tooling caveat:** " + warning + "\n"
    old_hw = baseline.get("hardware") or {}
    new_hw = candidate.get("hardware") or {}
    hw_fields = ("Model name", "Architecture", "CPU(s)", "Socket(s)",
                 "Core(s) per socket", "Thread(s) per core", "NUMA node(s)", "Memory")
    hw_rows = [("Runner", baseline["metadata"].get("runner"),
                candidate["metadata"].get("runner"))]
    hw_rows += [(field, old_hw.get(field), new_hw.get(field)) for field in hw_fields]
    changes = [(field, a, b) for field, a, b in hw_rows if a and b and a != b]
    unknown = [field for field, a, b in hw_rows if not a or not b]
    status = ("⚠️ Hardware differences detected. Performance deltas may reflect "
              "hardware changes, not just the vLLM release." if changes else
              "Hardware fields recorded for both runs match." if not unknown else
              "⚠️ Hardware equivalence cannot be fully verified: some fields are missing.")
    hw_table = ["", "## Hardware comparison", "", f"**{status}**", "",
                "| Field | Baseline | Candidate | Assessment |",
                "| --- | --- | --- | --- |"]
    for field, a, b in hw_rows:
        assessment = "⚠️ Different" if a and b and a != b else "Same" if a and b else "Unknown"
        hw_table.append(f"| {field} | {str(a or 'Not recorded').replace('|', '/')} | "
                        f"{str(b or 'Not recorded').replace('|', '/')} | {assessment} |")
    hw_table += ["", "Hardware comes from the archived system-info.txt. "
                 "A missing value is not evidence of matching hardware.", ""]
    document += "\n".join(hw_table)
    baseline_warmups = baseline["metadata"].get("bench_num_warmups", "0")
    candidate_warmups = candidate["metadata"].get("bench_num_warmups", "0")
    document += ("\n## Benchmark warmup policy\n\n"
                 "| Setting | Baseline | Candidate |\n| --- | ---: | ---: |\n"
                 f"| Unmeasured warmup requests per model | {baseline_warmups} | "
                 f"{candidate_warmups} |\n\n"
                 "Warmup requests are excluded from the measured prompt count. "
                 "Historical major artifacts without this field are treated as zero warmups.\n")
    if baseline["metadata"].get("legacy_inferred") or candidate["metadata"].get("legacy_inferred"):
        document += "\n⚠️ **Legacy metadata:** Workload equivalence cannot be confirmed.\n"
    if not baseline.get("catalog_verified", True) or not candidate.get("catalog_verified", True):
        document += "\n⚠️ **Catalog evidence:** At least one run lacked archived discovery.json. " \
                    "Only the summary's terminal result counts could be checked.\n"
    for label, run in (("Baseline", baseline), ("Candidate", candidate)):
        errors = run.get("discovery_errors") or []
        if errors:
            document += (f"\n⚠️ **{label} recipe discovery warnings ({len(errors)}):**\n\n"
                         "All models in the discovered catalog have terminal results; "
                         "the following additional recipe lookups failed:\n\n")
            for err in errors:
                model_id = str(err.get("hf_id", "unknown")).replace("`", "")
                message = str(err.get("error", "unknown")).replace("|", "/")
                document += f"- `{model_id}`: {message}\n"
    document += ("\n**Selection:** Newest eligible completed full-catalog run, paired with the "
                 "newest distinct release with compatible workload settings. "
                 "Baseline always uses the lower semantic version. "
                 "Legacy artifacts can use the exact recorded Docker image tag and "
                 "digest to recover the pinned release. For legacy runs, runner, "
                 "prompt count, environment overrides, and recipe API settings "
                 "cannot be independently verified; confirm they match before "
                 "attributing performance differences to the vLLM release.\n")
    notification = make_notification(old, new, repo, baseline["url"], candidate["url"])
    identifier = f"{cv}-vs-{bv}-{candidate['run_id']}-{baseline['run_id']}"
    identifier = re.sub(r"[^A-Za-z0-9_.-]", "_", identifier)
    base = f"https://github.com/{repo}"
    report_dir = "major" if hardware_id == "xeon6" else f"major/{hardware_id}"
    notification.update({
        "hardware": hardware_id, "recipe_hardware": recipe_hardware,
        "report_type": "major", "baseline_version": bv, "candidate_version": cv,
        "title": f"{label} vLLM major validation: {bv} → {cv}",
        "report_id": identifier,
        "report_url": f"{base}/blob/report/{report_dir}/latest.md",
        "report_history_url": f"{base}/tree/report/{report_dir}/history",
        "exact_report_url": f"{base}/blob/report/{report_dir}/history/{identifier}.md",
        "baseline_run_url": baseline["url"], "candidate_run_url": candidate["url"],
    })
    # Use a major-release-specific email overview. The weekly formatter's
    # single-row summary describes only the candidate and is misleading here.
    def email_table(headers, rows):
        def td(value, heading=False):
            tag = "th" if heading else "td"
            style = ("background:#e9eef5;font-weight:bold;" if heading else "")
            return (f'<{tag} style="border:1px solid #cbd5e1;padding:6px;{style}">'
                    f'{html_lib.escape(str(value), quote=True)}</{tag}>')

        head = "<tr>" + "".join(td(value, True) for value in headers) + "</tr>"
        body = "".join("<tr>" + "".join(td(value) for value in row) + "</tr>"
                       for row in rows)
        return ('<table style="border-collapse:collapse;width:100%;font-size:13px">'
                + head + body + "</table>")

    overview_rows = []
    for title, key in (("Tested", "tested"), ("Passed", "passed"), ("Failed", "failed")):
        previous = int(notification["previous_" + key])
        latest = int(notification[key])
        overview_rows.append([title, previous, latest, f"{latest - previous:+d}"])

    previous_models = {row["model"]: row for row in old["models"]}
    latest_models = {row["model"]: row for row in new["models"]}
    regressions = notification["new_failures"]
    recovered = notification["recovered_models"]
    added = notification["newly_tested"]
    removed = notification["not_tested_latest"]
    transitions = ([(model, "Regression") for model in regressions]
                   + [(model, "Recovered") for model in recovered]
                   + [(model, "Newly tested") for model in added]
                   + [(model, "Not tested in candidate") for model in removed])
    transitions_html = email_table(
        ["Model", f"Baseline ({bv})", f"Candidate ({cv})", "Assessment"],
        [[model, previous_models.get(model, {}).get("status", "NOT TESTED"),
          latest_models.get(model, {}).get("status", "NOT TESTED"), label]
         for model, label in transitions]
    ) if transitions else "<p>No status transitions.</p>"
    summary_html = email_table(
        ["Measure", f"Baseline ({bv})", f"Candidate ({cv})", "Delta"], overview_rows)
    scope_html = (f'<p><strong>Validation scope:</strong> {html_lib.escape(label)} using {html_lib.escape(recipe_hardware)} recipes. '
                  f'<a href="{html_lib.escape(recipes_url, quote=True)}">vLLM Recipes</a> '
                  f'validated on vLLM releases <strong>{html_lib.escape(bv)}</strong> '
                  f'and <strong>{html_lib.escape(cv)}</strong>.</p>')
    intro = (f'<h2>{html_lib.escape(notification["title"])}</h2>'
             + scope_html
             + f'<p><strong>Baseline ({html_lib.escape(bv)}):</strong> '
               f'{html_lib.escape(str(old.get("run_id", "unknown")))} '
               f'({html_lib.escape(str(old.get("run_date", "-")))})<br>'
               f'<strong>Candidate ({html_lib.escape(cv)}):</strong> '
               f'{html_lib.escape(str(new.get("run_id", "unknown")))} '
               f'({html_lib.escape(str(new.get("run_date", "-")))})</p>'
             + '<h3>Overall result</h3>' + summary_html
             + '<h3>Status transitions</h3>'
             + f'<p><strong>Regressions:</strong> {len(regressions)} | '
               f'<strong>Recovered:</strong> {len(recovered)} | '
               f'<strong>Newly tested:</strong> {len(added)} | '
               f'<strong>No longer tested:</strong> {len(removed)}</p>'
             + transitions_html)

    # Preserve the existing throughput/TTFT/TPOT tables and later sections.
    html = build_email_html(notification)
    first_heading = '<h2>Xeon 6 Weekly vLLM Recipes Validation</h2>'
    performance_heading = '<h3>Output Throughput (tok/s)</h3>'
    if first_heading not in html or performance_heading not in html:
        raise ValueError("Weekly email template changed; cannot locate performance tables")
    html = (html[:html.index(first_heading)] + intro
            + html[html.index(performance_heading):])
    html = (html.replace("Previous", f"Baseline ({bv})")
            .replace("Latest", f"Candidate ({cv})")
            .replace("This weekly report", "This major release report"))
    hardware_html = ("<h2>Hardware comparison</h2>"
                     + "<p><strong>" + html_lib.escape(status) + "</strong></p>"
                     + "<table border='1' cellpadding='5'><tr><th>Field</th>"
                       "<th>Baseline</th><th>Candidate</th><th>Assessment</th></tr>")
    for field, a, b in hw_rows:
        assessment = "Different" if a and b and a != b else "Same" if a and b else "Unknown"
        hardware_html += "<tr>" + "".join(
            "<td>" + html_lib.escape(str(value)) + "</td>"
            for value in (field, a or "Not recorded", b or "Not recorded", assessment)
        ) + "</tr>"
    hardware_html += "</table>"
    if "</body>" in html:
        html = html.replace("</body>", hardware_html + "</body>")
    else:
        html += hardware_html
    warmup_html = ("<h2>Benchmark warmup policy</h2><p>Unmeasured warmup requests "
                   f"per model: baseline {html_lib.escape(str(baseline_warmups))}; "
                   f"candidate {html_lib.escape(str(candidate_warmups))}. "
                   "Historical runs without recorded warmups count as zero.</p>")
    html = html.replace("</body>", warmup_html + "</body>") if "</body>" in html else html + warmup_html
    coverage_html = "<h2>Major-version comparison coverage</h2><p>" + html_lib.escape(coverage) + "</p>"
    if warning:
        coverage_html += ("<p><strong>Benchmark tooling caveat:</strong> "
                          + html_lib.escape(warning) + "</p>")
    html = (html.replace("</body>", coverage_html + "</body>")
            if "</body>" in html else html + coverage_html)
    warnings = []
    for label, run in (("Baseline", baseline), ("Candidate", candidate)):
        for err in run.get("discovery_errors") or []:
            content = (f"{label}: {err.get('hf_id', 'unknown')}: "
                       f"{err.get('error', 'unknown')}")
            warnings.append("<li>" + html_lib.escape(content) + "</li>")
    if warnings:
        warning_html = ("<h2>Recipe discovery warnings</h2>"
                        "<p>All discovered catalog models completed, but "
                        "additional recipe lookups failed:</p><ul>"
                        + "".join(warnings) + "</ul>")
        html = (html.replace("</body>", warning_html + "</body>")
                if "</body>" in html else html + warning_html)
    keys = ("output_throughput", "p99_ttft_ms", "p99_tpot_ms", "request_goodput")
    headers = ["Release", "Model", "Output tok/s", "P99 TTFT ms", "P99 TPOT ms", "Goodput req/s"]
    rows = list(variability_rows((baseline, candidate), keys))
    if rows:
        note = ("Throughput/goodput: mean; P99: median of run-level P99s. "
                "± is sample standard deviation, not a confidence interval. "
                "Legacy single runs have no standard deviation; mixed run counts are observational.")
        document += "\n## Benchmark run variability\n\n" + note + "\n\n"
        document += "| " + " | ".join(headers) + " |\n| " + " | ".join(["---"] * len(headers)) + " |\n"
        document += "".join("| " + " | ".join(str(v).replace("|", "/") for v in row) + " |\n" for row in rows)
        block = "<h3>Benchmark run variability</h3><p>" + html_lib.escape(note) + "</p>" + email_table(headers, rows)
        html = html.replace("</body>", block + "</body>") if "</body>" in html else html + block
    notification["email_html"] = apply_aptos(html)
    output.mkdir(parents=True, exist_ok=True)
    (output / "latest.md").write_text(document, encoding="utf-8")
    (output / "notification.json").write_text(json.dumps(notification, indent=2) + "\n", encoding="utf-8")
    (output / "filename.txt").write_text(identifier + ".md\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--scan-limit", type=int, default=60)
    parser.add_argument("--hardware", choices=("xeon6", "xeon7"), default="xeon6")
    parser.add_argument("--recipe-hardware", default="xeon6")
    parser.add_argument("--allow-tool-source-change", action="store_true",
                        help="Opt in to cross-source comparison when recorded per-model "
                             "benchmark workloads and profiles match. Tool code equivalence "
                             "is not guaranteed; strict behavior is the default.")
    args = parser.parse_args()
    if args.scan_limit < 2:
        parser.error("scan-limit must be at least 2")
    pair = select_pair(candidates_from_github(
        args.repo, args.scan_limit, args.hardware, args.recipe_hardware),
        allow_tool_source_change=args.allow_tool_source_change)
    generate(*pair, repo=args.repo, output=args.output_dir,
             hardware_id=args.hardware, recipe_hardware=args.recipe_hardware)
    from major_history import annotate_report
    annotate_report(args.output_dir, pair)
    print("Major comparison:", pair[0]["metadata"]["version"], "→",
          pair[1]["metadata"]["version"])


if __name__ == "__main__":
    main()
