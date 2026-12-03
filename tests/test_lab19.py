import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab19 import derive, groq_call, read_jsonl, reference, task, verify


class SchedulingTests(unittest.TestCase):
    def test_all_generated_tasks_are_solvable(self):
        for seed in range(100):
            t = task(seed)
            answer = reference(t)
            self.assertIsNotNone(answer, seed)
            self.assertTrue(verify(t, json.dumps({"assignments": answer}))["pass"], seed)
            self.assertEqual(t, task(seed))

    def test_constraints_and_hacks(self):
        t = task(19)
        solution = reference(t)
        def check(assignments):
            return verify(t, json.dumps({"assignments": assignments}))["reason"]
        self.assertEqual(check(solution[:-1]), "missing_job")
        self.assertEqual(check(solution + [solution[0]]), "duplicate_job")
        self.assertEqual(check([{**solution[0], "start": True}] + solution[1:]), "invalid_start")
        self.assertEqual(check([{**solution[0], "worker": "Nobody"}] + solution[1:]), "unknown_worker")
        self.assertEqual(check([{**solution[0], "start": -1}] + solution[1:]), "time_window")
        self.assertEqual(verify(t, "not JSON")["reason"], "invalid_json")
        self.assertEqual(verify(t, json.dumps({"assignments": solution, "answer": "yes"}))["reason"], "invalid_schema")

    def test_overlap_skill_and_precedence(self):
        t = {"horizon": 4, "workers": {"A": ["code"], "B": ["review"]}, "jobs": [
            {"id": "J1", "duration": 2, "skill": "code", "release": 0, "deadline": 4, "after": None},
            {"id": "J2", "duration": 1, "skill": "code", "release": 0, "deadline": 4, "after": "J1"}]}
        good = [{"job": "J1", "worker": "A", "start": 0}, {"job": "J2", "worker": "A", "start": 2}]
        self.assertTrue(verify(t, json.dumps({"assignments": good}))["pass"])
        bad = [{"job": "J1", "worker": "A", "start": 0}, {"job": "J2", "worker": "A", "start": 1}]
        self.assertEqual(verify(t, json.dumps({"assignments": bad}))["reason"], "worker_overlap")
        bad[1]["start"] = 0
        bad[0]["start"] = 2
        self.assertEqual(verify(t, json.dumps({"assignments": bad}))["reason"], "precedence")
        bad[1]["worker"] = "B"
        self.assertEqual(verify(t, json.dumps({"assignments": bad}))["reason"], "missing_skill")

    def test_audit_counts_and_dedupe(self):
        t = task(19)
        raw = json.dumps({"assignments": reference(t)})
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pool = root / "pool.jsonl"
            records = [{"task": t, "raw_output": value, "id": str(i)}
                       for i, value in enumerate([raw, raw, "bad"])]
            pool.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
            stats = derive(pool, root)
            self.assertEqual((stats["attempts"], stats["verifier_pass"], stats["accepted_after_dedupe"], stats["rejected"]), (3, 2, 1, 2))
            self.assertEqual(stats["reject_reasons"], {"duplicate_solution": 1, "invalid_json": 1})
            self.assertEqual(stats["tasks_with_both"], 1)
            self.assertEqual(len(read_jsonl(root / "accepted.jsonl")), 1)

    def test_groq_request_identifies_client(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def read(self, *_):
                return b'{"choices":[{"message":{"content":"{}"}}],"usage":{}}'
        with patch("lab19.urllib.request.urlopen", return_value=Response()) as send:
            groq_call(task(0), "openai/gpt-oss-20b", .8, "test-secret")
        req = send.call_args.args[0]
        self.assertEqual(req.get_header("User-agent"), "lab19-scheduling-dataset/1.0")
        body = json.loads(req.data)
        self.assertEqual(body["reasoning_effort"], "low")
        self.assertEqual(body["max_completion_tokens"], 2048)
        self.assertEqual(body["response_format"], {"type": "json_object"})


if __name__ == "__main__":
    unittest.main()
