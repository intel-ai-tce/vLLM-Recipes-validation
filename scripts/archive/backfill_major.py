#!/usr/bin/env python3
"""Inventory and optionally archive major validation Actions artifacts.

Uses GitHub CLI for GitHub REST calls and release uploads; stores immutable
original Actions artifact ZIP bytes.  Nothing is published in --dry-run mode.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import io
import zipfile
from datetime import datetime, timezone
from pathlib import Path

WORKFLOWS = {
    "xeon6": "major-version-xeon6.yml",
    "xeon7": "major-version-xeon7.yml",
    "xpu": "major-version-xpu.yml",
}
ARTIFACTS = {
    "xeon6": re.compile(r"xeon6-major-(?:validated-)?(?P<number>\d+)-(?P<attempt>\d+)$"),
    "xeon7": re.compile(r"xeon7-major-(?:validated-)?(?P<number>\d+)-(?P<attempt>\d+)$"),
    "xpu": re.compile(r"xpu-(?P<hardware>[a-z][a-z0-9_]*)-major-(?:validated-)?(?P<number>\d+)-(?P<attempt>\d+)$"),
}


def gh(*args: str, binary: bool = False):
    proc = subprocess.run(["gh", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode:
        raise RuntimeError(f"gh {args[0]} failed: {proc.stderr.decode(errors='replace')[:600]}")
    return proc.stdout if binary else proc.stdout.decode()


def api(path: str):
    return json.loads(gh("api", path))


def pages(path: str, key: str):
    page = 1
    while True:
        sep = "&" if "?" in path else "?"
        obj = api(f"{path}{sep}per_page=100&page={page}")
        items = obj.get(key, [])
        yield from items
        if len(items) < 100:
            break
        page += 1


def safe(value: str):
    return re.sub(r"[^a-zA-Z0-9_.-]", "_", value)


def summarize_zip(data: bytes):
    """Read metadata without changing the uploaded original archive."""
    result = {"summary_found": False}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = [n for n in z.namelist() if n.endswith("weekly-summary.json")]
            if not names:
                return result
            # Prefer top-level summary over a separately copied history payload.
            name = min(names, key=lambda n: (n.count("/"), len(n)))
            doc = json.loads(z.read(name))
            models = doc.get("models") or []
            result.update({"summary_found": True, "summary_path": name,
                           "validation_run_id": doc.get("run_id"),
                           "tested": doc.get("tested"), "passed": doc.get("passed"),
                           "failed": doc.get("failed"),
                           "model_results": [{"model": m.get("model"),
                                              "status": m.get("status")} for m in models]})
            return result
    except (zipfile.BadZipFile, ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
        result["summary_error"] = str(e)
        return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--platform", choices=[*WORKFLOWS, "all"], default="all")
    p.add_argument("--limit", type=int, default=0, help="Latest N runs per workflow; 0 means all")
    p.add_argument("--run-id", type=int, help="Only archive one workflow run")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--output", type=Path, default=Path("major-archive-inventory.json"))
    p.add_argument("--no-release", action="store_true", help="Download/inventory only")
    args = p.parse_args()
    if args.limit < 0 or args.run_id is not None and args.run_id < 1:
        p.error("limit/run-id must be nonnegative/positive")
    repo = os.environ.get("GITHUB_REPOSITORY") or os.environ.get("GH_REPO")
    if not repo:
        repo = gh("repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        p.error("Could not determine current GitHub repository")
    platforms = list(WORKFLOWS) if args.platform == "all" else [args.platform]
    records = []
    with tempfile.TemporaryDirectory(prefix="major-backfill-") as tmp:
        for platform in platforms:
            workflow = WORKFLOWS[platform]
            endpoint = f"repos/{repo}/actions/workflows/{workflow}/runs"
            count = 0
            for run in pages(endpoint, "workflow_runs"):
                if args.run_id and run["id"] != args.run_id:
                    continue
                if run.get("status") != "completed":
                    continue
                count += 1
                if args.limit and count > args.limit:
                    break
                artifacts = list(pages(f"repos/{repo}/actions/runs/{run['id']}/artifacts", "artifacts"))
                matching = [a for a in artifacts if ARTIFACTS[platform].fullmatch(a['name'])]
                if not matching:
                    records.append({"platform":platform,"run_id":run["id"],"attempt":run.get("run_attempt"),
                                    "run_url":run["html_url"],"status":"no_matching_artifact"})
                for artifact in matching:
                    rec={"platform":platform,"source_repo":repo,"run_id":run["id"],
                         "run_number":run.get("run_number"),"attempt":run.get("run_attempt"),
                         "created_at":run.get("created_at"),"conclusion":run.get("conclusion"),
                         "run_url":run["html_url"],"artifact_id":artifact["id"],
                         "artifact_name":artifact["name"],"artifact_size":artifact.get("size_in_bytes"),
                         "expires_at":artifact.get("expires_at"),"expired":artifact.get("expired",False)}
                    if artifact.get("expired"):
                        rec["status"]="expired"
                    elif args.dry_run:
                        rec["status"]="available"
                    else:
                        filename=safe(f"{platform}-run-{run['id']}-attempt-{run.get('run_attempt',1)}-artifact-{artifact['id']}.zip")
                        destination=Path(tmp)/filename
                        data=gh("api",f"repos/{repo}/actions/artifacts/{artifact['id']}/zip",binary=True)
                        # gh api returns the redirected ZIP bytes; validate before uploading.
                        if not data.startswith(b"PK\x03\x04"):
                            raise ValueError(f"Unexpected artifact content for {artifact['id']}")
                        destination.write_bytes(data)
                        rec["sha256"]=hashlib.sha256(data).hexdigest()
                        rec["summary"] = summarize_zip(data)
                        rec["archive_filename"]=filename
                        rec["status"]="downloaded"
                        if not args.no_release:
                            month=(run.get("created_at") or datetime.now(timezone.utc).isoformat())[:7]
                            tag=f"major-archive-{month}"
                            exists=subprocess.run(["gh","release","view",tag,"--repo",repo],
                                                  stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
                            if not exists:
                                gh("release","create",tag,"--repo",repo,"--title",tag,
                                   "--notes","Immutable historical major validation artifacts")
                            sidecar=Path(tmp)/(filename + ".json")
                            sidecar.write_text(json.dumps(rec, indent=2) + "\n")
                            existing=json.loads(gh("release","view",tag,"--repo",repo,
                                                   "--json","assets"))["assets"]
                            existing_names={asset["name"] for asset in existing}
                            if filename not in existing_names:
                                gh("release","upload",tag,str(destination),"--repo",repo)
                                rec["status"]="archived"
                            else:
                                rec["status"]="already_archived"
                            if sidecar.name not in existing_names:
                                gh("release","upload",tag,str(sidecar),"--repo",repo)
                            rec["release_url"]=f"https://github.com/{repo}/releases/tag/{tag}"
                        destination.unlink(missing_ok=True)
                        sidecar_path=Path(tmp)/(filename + ".json")
                        sidecar_path.unlink(missing_ok=True)
                    records.append(rec)
    payload={"schema_version":1,"source_repo":repo,"target_repo":repo,
             "generated_at":datetime.now(timezone.utc).isoformat(),"dry_run":args.dry_run,
             "records":records}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(payload,indent=2)+"\n")
    print(json.dumps({"runs_or_artifacts":len(records),"status_counts":
                      {k:sum(r['status']==k for r in records) for k in sorted({r['status'] for r in records})},
                      "inventory":str(args.output)},indent=2))

if __name__=="__main__":
    main()
