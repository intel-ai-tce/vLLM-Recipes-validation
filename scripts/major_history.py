"""Read immutable major validation history when Actions artifacts expire."""
from __future__ import annotations

import html
import json
import re
import subprocess
from urllib.parse import quote

RUN = re.compile(r"major-(\d+)-attempt-(\d+)")
# The branch selector is constructed from the requested physical hardware.


def recover_metadata(summary, discovery, version, hardware_id="xeon6"):
    """Infer observed settings, not missing workflow dispatch inputs."""
    from compare_major import complete

    if not isinstance(discovery, dict) or not complete(summary, discovery):
        raise ValueError("incomplete discovery catalog")
    tools = summary.get("recipe_tools") or {}
    image = f"vllm/vllm-openai-cpu:{version}-x86_64"
    if tools.get("image") != image or not tools.get("image_id"):
        raise ValueError("official pinned image not verified")
    if tools.get("source") not in {"image", "github"}:
        raise ValueError("unknown recipe tools source")
    if tools["source"] == "github" and not all(
        tools.get(k) for k in ("repository", "ref", "commit")
    ):
        raise ValueError("missing GitHub recipe tools provenance")
    rows = summary["models"]
    for row in rows:
        runtime = row.get("runtime") or {}
        if (runtime.get("image") != image
                or runtime.get("image_id") != tools["image_id"]
                or runtime.get("container_env_override_names") != []):
            raise ValueError("unverified image or container environment overrides")
        if row.get("hardware") != hardware_id:
            raise ValueError("unexpected hardware")

    def uniform(values, label):
        values = list(values)
        if any(v is None or v == "" for v in values) or len(set(values)) != 1:
            raise ValueError(f"missing or mixed {label}")
        return str(values[0])

    return {
        "version": version, "model": "", "image_override": "",
        "runner": "historical-unverified", "history_inferred": True,
        "recipe_api_base": uniform((r.get("recipes_base_url") for r in rows), "API"),
        "vllm_env_vars": "",
        "recipe_tools_repo": tools.get("repository") or "",
        "recipe_tools_ref": tools.get("ref") or "",
        "bench_num_prompts": uniform((r.get("workload", {}).get("num_prompts") for r in rows), "prompts"),
        "bench_num_warmups": uniform((r.get("workload", {}).get("num_warmups") for r in rows), "warmups"),
    }


def history_compatible(first, second, allow_tool_source_change=False):
    """Require auditable shared workloads when dispatch metadata was inferred."""
    from compare_major import common_workloads_match

    a, b = first["metadata"], second["metadata"]
    if a.get("legacy_inferred") or b.get("legacy_inferred"):
        return False
    for key in ("recipe_api_base", "vllm_env_vars", "bench_num_prompts"):
        if str(a.get(key, "")) != str(b.get(key, "")):
            return False
    ta = first["summary"].get("recipe_tools") or {}
    tb = second["summary"].get("recipe_tools") or {}
    if ta.get("source") == tb.get("source") == "github":
        if any(not ta.get(k) or ta.get(k) != tb.get(k) for k in ("repository", "ref")):
            return False
    elif ta.get("source") == tb.get("source") == "image":
        pass
    elif not allow_tool_source_change or {ta.get("source"), tb.get("source")} != {"github", "image"}:
        return False
    return common_workloads_match(first, second)


def read_history(read, path, version, url, hardware_id="xeon6",
                 recipe_hardware="xeon6"):
    from compare_major import complete, eligible, hardware, release

    def load(name):
        return json.loads(read(f"{path}/{name}"))

    summary = load("weekly-summary.json")
    discovery = load("discovery.json")
    if not isinstance(summary, dict) or not isinstance(discovery, dict):
        raise ValueError("invalid summary or discovery JSON")
    if summary.get("run_id") != path.rsplit("/", 1)[-1] or summary.get("history_path") != path:
        raise ValueError("history identity mismatch")
    if (summary.get("hardware", "xeon6") != hardware_id
            or discovery.get("hardware", "xeon6") != recipe_hardware
            or (hardware_id != "xeon6" and
                discovery.get("hardware") != recipe_hardware)
            or any(row.get("hardware") != hardware_id
                   for row in summary.get("models", []))):
        raise ValueError("history hardware identity mismatch")
    if not complete(summary, discovery):
        raise ValueError("incomplete history")
    try:
        meta = load("major-run-metadata.json")
    except FileNotFoundError:
        if hardware_id != "xeon6":
            raise ValueError("Xeon 7 history requires explicit major-run metadata")
        meta = recover_metadata(summary, discovery, version, hardware_id)
    if (not isinstance(meta, dict) or not eligible(meta)
            or release(meta["version"]) != release(version)
            or (hardware_id != "xeon6" and
                (meta.get("hardware") != hardware_id or
                 meta.get("recipe_hardware") != recipe_hardware))):
        raise ValueError("ineligible or mismatched release metadata")
    warmups = {str((r.get("workload") or {}).get("num_warmups", 0)) for r in summary["models"]}
    if len(warmups) != 1:
        raise ValueError("mixed warmup policies")
    meta["bench_num_warmups"] = warmups.pop()
    try:
        hw = hardware(read(f"{path}/system-info.txt"))
    except FileNotFoundError:
        hw = {}
    return {"metadata": meta, "summary": summary, "url": url,
            "run_id": summary["run_id"], "hardware": hw,
            "catalog_verified": True, "data_source": "validation branch",
            "discovery_errors": discovery.get("discovery_errors") or []}


def candidates_from_branches(repo, artifacts=(), hardware_id="xeon6",
                             recipe_hardware="xeon6"):
    """Discover hardware-scoped history independently of Actions retention."""
    from compare_major import gh, release
    branch_pattern = re.compile(
        rf"validated-{re.escape(hardware_id)}-(v\d+\.\d+\.\d+)")

    known = {(release(r["metadata"]["version"]), r["summary"]["run_id"])
             for r in artifacts}

    def entries(path, sha):
        data = json.loads(gh("api", f"repos/{repo}/contents/{path}?ref={sha}"))
        if not isinstance(data, list):
            raise ValueError(f"not a history directory: {path}")
        return data

    def read(path, sha):
        # Only a real 404 means absent; authentication/network errors must not
        # be mistaken for missing historical metadata.
        result = subprocess.run(["gh", "api", f"repos/{repo}/contents/{path}?ref={sha}",
                                 "-H", "Accept: application/vnd.github.raw+json"],
                                text=True, capture_output=True, check=False)
        if result.returncode:
            if "HTTP 404" in result.stderr:
                raise FileNotFoundError(path)
            raise ValueError(result.stderr.strip() or "GitHub history read failed")
        return result.stdout

    found = []
    records = gh("api", "--paginate", f"repos/{repo}/branches?per_page=100",
                 "--jq", '.[] | [.name,.commit.sha] | @tsv')
    for line in records.splitlines():
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        branch, sha = parts
        match = branch_pattern.fullmatch(branch)
        if not match:
            continue
        try:
            dates = entries("history", sha)
        except (subprocess.CalledProcessError, ValueError) as exc:
            print(f"Skipping branch {branch}: {exc}")
            continue
        for date in dates:
            if date.get("type") != "dir" or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date["name"]):
                continue
            try:
                runs = entries(date["path"], sha)
            except (subprocess.CalledProcessError, ValueError) as exc:
                print(f"Skipping {branch}/{date['name']}: {exc}")
                continue
            for run in runs:
                if run.get("type") != "dir" or not RUN.fullmatch(run["name"]):
                    continue
                if (release(match[1]), run["name"]) in known:
                    continue
                path = run["path"]
                try:
                    candidate = read_history(
                        lambda p: read(p, sha), path, match[1],
                        f"https://github.com/{repo}/tree/{sha}/{quote(path)}",
                        hardware_id, recipe_hardware)
                    found.append(candidate)
                except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
                    print(f"Skipping {branch}/{path}: {exc}")
    return found


def merge_candidates(artifacts, branches):
    """Prefer artifacts for the same release/run/attempt; newest attempts first."""
    from compare_major import release

    merged = {}
    for candidate in [*artifacts, *branches]:
        key = (release(candidate["metadata"]["version"]), candidate["summary"]["run_id"])
        merged.setdefault(key, candidate)

    def order(candidate):
        match = RUN.fullmatch(candidate["summary"]["run_id"])
        return tuple(map(int, match.groups())) if match else (0, 0)

    return sorted(merged.values(), key=order, reverse=True)


def annotate_report(output, runs):
    """Add source links and inference caveats without changing metric tables."""
    from email_font import apply_aptos

    md = ["", "## Validation data sources", ""]
    block = ["<h3>Validation data sources</h3><ul>"]
    for run in runs:
        source = run.get("data_source", "Actions artifact")
        label = f"{run['metadata']['version']} — {run['summary']['run_id']} — {source}"
        if run["metadata"].get("history_inferred"):
            label += (" (observed metadata reconstructed; original dispatch inputs "
                      "unverified; performance comparison is observational)")
        md.append(f"- [{label}]({run['url']})")
        block.append(f'<li><a href="{html.escape(run["url"], quote=True)}">{html.escape(label)}</a></li>')
    block.append("</ul>")
    with (output / "latest.md").open("a", encoding="utf-8") as stream:
        stream.write("\n".join(md) + "\n")
    path = output / "notification.json"
    notice = json.loads(path.read_text(encoding="utf-8"))
    body = notice["email_html"]
    section = apply_aptos("".join(block))
    notice["email_html"] = body.replace("</body>", section + "</body>") if "</body>" in body else body + section
    path.write_text(json.dumps(notice, indent=2) + "\n", encoding="utf-8")
