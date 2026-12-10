import copy
import json
import unittest
from unittest.mock import patch

from compare_major import compatible
from major_history import merge_candidates, read_history


class MajorHistoryTests(unittest.TestCase):
    def fixture(self, version="v0.33.0", run_id="major-19-attempt-1"):
        path = f"history/2026-11-06/{run_id}"
        image = f"vllm/vllm-openai-cpu:{version}-x86_64"
        tools = {"source": "github", "repository": "https://github.com/vllm-project/vllm.git",
                 "ref": "main", "commit": "abc", "image": image, "image_id": "sha256:123"}
        row = {"model": "model-a", "hardware": "xeon6", "status": "PASS",
               "recipes_base_url": "https://recipes.vllm.ai",
               "runtime": {"image": image, "image_id": tools["image_id"],
                           "container_env_override_names": []},
               "workload": {"num_prompts": 100, "num_warmups": 3},
               "benchmark_profile": {"backend": "vllm"}, "benchmark_trust_remote_code": False}
        summary = {"run_id": run_id, "history_path": path, "recipe_tools": tools,
                   "models": [row], "tested": 1, "passed": 1, "failed": 0}
        files = {f"{path}/weekly-summary.json": json.dumps(summary),
                 f"{path}/discovery.json": json.dumps({"models": [{"hf_id": "model-a"}]}),
                 f"{path}/system-info.txt": "===== lscpu =====\nCPU(s): 288\n"}
        return path, files

    def load(self, version="v0.33.0", run_id="major-19-attempt-1", mutate=None):
        path, files = self.fixture(version, run_id)
        if mutate:
            mutate(path, files)
        def read(name):
            if name not in files:
                raise FileNotFoundError(name)
            return files[name]
        return read_history(read, path, version, "https://github.com/example/repo/tree/sha/history")

    def test_recover_original_history(self):
        run = self.load()
        self.assertTrue(run["metadata"]["history_inferred"])
        self.assertEqual(run["metadata"]["bench_num_prompts"], "100")
        self.assertEqual(run["metadata"]["bench_num_warmups"], "3")
        self.assertEqual(run["hardware"]["CPU(s)"], "288")

    def test_mixed_artifact_and_history(self):
        old = self.load()
        new = self.load("v0.34.0", "major-20-attempt-1")
        new["metadata"].pop("history_inferred")
        new["metadata"]["recipe_tools_repo"] = ""  # dispatch default may be empty
        self.assertTrue(compatible(old, new))
        new["summary"]["models"][0]["workload"]["num_prompts"] = 99
        self.assertFalse(compatible(old, new))

    def test_reject_unrecorded_environment(self):
        def mutate(path, files):
            key = f"{path}/weekly-summary.json"
            data = json.loads(files[key])
            data["models"][0]["runtime"]["container_env_override_names"] = ["CUSTOM"]
            files[key] = json.dumps(data)
        with self.assertRaisesRegex(ValueError, "environment overrides"):
            self.load(mutate=mutate)

    def test_reject_incomplete_catalog(self):
        def mutate(path, files):
            files[f"{path}/discovery.json"] = json.dumps({"models": [{"hf_id": "other"}]})
        with self.assertRaisesRegex(ValueError, "incomplete history"):
            self.load(mutate=mutate)

    def test_prefer_artifact_and_sort_attempts(self):
        old = self.load()
        newer = self.load(run_id="major-19-attempt-2")
        artifact = copy.deepcopy(old)
        artifact["data_source"] = "Actions artifact"
        self.assertEqual(merge_candidates([artifact], [old, newer]), [newer, artifact])

    def test_branch_discovery_independent_of_actions(self):
        from compare_major import candidates_from_github
        run = self.load()
        with patch("compare_major.candidates_from_artifacts", return_value=[]), \
                patch("major_history.candidates_from_branches", return_value=[run]):
            self.assertEqual(candidates_from_github("example/repo", 60), [run])
