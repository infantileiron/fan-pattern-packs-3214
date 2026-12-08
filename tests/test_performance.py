import threading
import time

from tests.support import CatalogCase, VIEWER

IMAGES = 1024
WORKERS = 4
ROUNDS = 25
P95_BUDGET_MS = 60.0
QUERIES = [
    {"text": "团花 留边"},
    {"text": "tuán huā"},
    {"text": "流水", "paper": "cotton"},
    {"text": "团花 quartz"},
]


class SearchPerformanceTests(CatalogCase):
    def test_lookup_p95_within_budget(self):
        generation = self.seed()
        events = []
        for index in range(IMAGES):
            motif = ["round-floral", "reserved-edge", "flowing-water"][index % 3]
            events.append({"id": f"FS-{5000 + index}", "sequence": 1,
                           "record": {"id": f"FS-{5000 + index}", "type": "image",
                                      "title": f"课堂样稿{index} 团花 留边 流水",
                                      "image": f"REF-{index:04d}", "motifs": [motif],
                                      "paper": ["gauze", "cotton", "coated"][index % 3],
                                      "status": "teaching"}})
        self.edit("ingest", {"events": events}, "bulk-images")
        released = self.edit("publish", {"revision": 1, "expected_generation": generation},
                             "release-images")["generation"]
        for query in QUERIES:  # 预热快照缓存与词表
            self.catalog.search(VIEWER, query)
        latencies = []
        lock = threading.Lock()

        def worker(offset):
            local = []
            for round_no in range(ROUNDS):
                query = QUERIES[(offset + round_no) % len(QUERIES)]
                start = time.perf_counter()
                result = self.catalog.search(VIEWER, query)
                local.append((time.perf_counter() - start) * 1000)
                assert result["generation"] == released
            with lock:
                latencies.extend(local)

        threads = [threading.Thread(target=worker, args=(worker_no,)) for worker_no in range(WORKERS)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        latencies.sort()
        self.assertEqual(len(latencies), WORKERS * ROUNDS)
        p95 = latencies[int(len(latencies) * 0.95) - 1]
        self.assertLessEqual(p95, P95_BUDGET_MS,
                             f"寻图 P95 {p95:.1f}ms 超过 {P95_BUDGET_MS:.0f}ms 预算")
