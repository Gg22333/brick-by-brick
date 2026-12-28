import sys, os, unittest
PKG_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PKG_ROOT, "runtime"))
from model_adapter import MockAdapter

class TestPortability(unittest.TestCase):
    def test_mock_adapter(self):
        ad = MockAdapter()
        self.assertGreater(ad.count_tokens([{"content": "hello world"}]), 0)
        self.assertIn("MOCK_OUTPUT", ad.generate({"ACTIVE": "T01"}))

if __name__ == "__main__":
    unittest.main()
