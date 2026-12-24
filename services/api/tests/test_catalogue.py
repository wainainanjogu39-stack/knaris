import json, unittest
from pathlib import Path
from app import capmap, policy, resources

ROOT = Path(__file__).resolve().parents[3]


class Catalogue(unittest.TestCase):
    def test_every_capability_is_mapped_and_every_reference_is_real(self):
        base = {b["id"] for b in json.load(open(Path(capmap.DATA)))}
        mapped = capmap.parse()
        self.assertEqual(base, set(mapped))
        self.assertEqual(len(base), 324)
        patterns = {(r["method"], r["pattern"]) for r in policy.rules()} | set(policy.public())
        for cid, m in mapped.items():
            self.assertIn(m["status"], capmap.LEGEND, cid)
            self.assertTrue(m["where"], cid)
            if m["status"] in ("partial", "sandbox", "infra", "platform", "org"):
                self.assertTrue(m["note"] or m["status"] in ("platform",) or any(w.startswith("doc:") for w in m["where"]), f"{cid} needs an explanatory note")
            for w in m["where"]:
                if w.startswith("reg:"):
                    self.assertIn(w[4:], resources.RES, f"{cid} -> {w}")
                elif w.startswith(("file:", "tool:", "doc:")):
                    self.assertTrue((ROOT / w.split(":", 1)[1]).exists(), f"{cid} -> {w}")
                elif w.startswith("ui:"):
                    pass
                else:
                    method, path = w.split(" ", 1)
                    self.assertIn((method, "/api/v1" + path), patterns, f"{cid} -> {w}")

    def test_summary_is_consistent(self):
        c = capmap.catalogue()
        self.assertEqual(sum(c["summary"].values()), 324)
        self.assertIn("synthetic data", c["statement"])


if __name__ == "__main__":
    unittest.main()
