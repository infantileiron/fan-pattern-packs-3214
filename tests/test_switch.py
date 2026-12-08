import threading
import time

from app.errors import BusinessError, Conflict
from tests.support import CatalogCase, PUBLISHER, VIEWER

QUARTZ_ALIAS = {"command": "approve_alias",
                "payload": {"term": "reserved-edge", "alias": "quartz"}}
QUERY = {"text": "团花 quartz"}


class LexiconSwitchTests(CatalogCase):
    def switch(self, generation, key):
        return self.edit("operate", {**QUARTZ_ALIAS, "expected_generation": generation}, key)

    def test_failed_switch_keeps_old_words(self):
        generation = self.seed()
        before = self.catalog.search(VIEWER, QUERY)
        self.assertEqual(before["uncovered"], ["quartz"])
        self.assertEqual(before["coverage"], 0.5)
        with self.assertRaises(Conflict):
            self.switch(generation + 1, "stale-switch")
        with self.assertRaises(BusinessError):
            self.edit("operate", {"command": "approve_alias",
                                  "payload": {"term": "reserved-edge", "alias": "ab"},
                                  "expected_generation": generation}, "short-alias")
        self.assertEqual(self.catalog.search(VIEWER, QUERY), before)
        self.assertEqual(self.catalog.status()["generation"], generation)

    def test_switch_recognizes_quartz_as_reserved_edge(self):
        generation = self.seed()
        result = self.switch(generation, "quartz-switch")
        self.assertGreater(result["generation"], generation)
        after = self.catalog.search(VIEWER, QUERY)
        self.assertEqual(after["revision"], result["revision"])
        self.assertEqual(after["generation"], result["generation"])
        self.assertEqual(after["uncovered"], [])
        self.assertEqual(after["coverage"], 1.0)
        self.assertEqual({entry["term"] for entry in after["recognized"]},
                         {"round-floral", "reserved-edge"})
        ids = [item["id"] for item in after["items"]]
        self.assertEqual(ids[0], "FS-100")
        self.assertIn("FS-180", ids)

    def test_switch_retry_does_not_swap_twice(self):
        generation = self.seed()
        first = self.switch(generation, "quartz-switch")
        replay = self.switch(generation, "quartz-switch")
        self.assertEqual(replay, first)
        with self.assertRaises(Conflict):
            self.switch(generation, "quartz-switch-again")
        releases = self.catalog.info(PUBLISHER)["releases"]
        self.assertEqual([row["generation"] for row in releases], [first["generation"], generation])
        self.assertEqual(self.catalog.status()["generation"], first["generation"])

    def test_reads_never_mix_old_and_new_words(self):
        generation = self.seed()
        old_revision = self.catalog.search(VIEWER, QUERY)["revision"]
        gate = threading.Barrier(5)
        stop = threading.Event()
        results, errors = [], []
        lock = threading.Lock()

        def searcher():
            gate.wait(timeout=5)
            while not stop.is_set():
                result = self.catalog.search(VIEWER, QUERY)
                with lock:
                    results.append(result)

        def switcher():
            gate.wait(timeout=5)
            time.sleep(0.05)
            try:
                self.switch(generation, "quartz-switch")
            except Exception as error:  # noqa: BLE001 - surfaced to the main thread below
                errors.append(error)
            finally:
                stop.set()

        threads = [threading.Thread(target=searcher) for _ in range(4)]
        threads.append(threading.Thread(target=switcher))
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(15)
        self.assertFalse(errors)
        after = self.catalog.search(VIEWER, QUERY)
        self.assertNotEqual(after["revision"], old_revision)
        self.assertTrue(results)
        seen = set()
        for result in results:
            seen.add(result["revision"])
            if result["revision"] == old_revision:
                self.assertEqual(result["generation"], generation)
                self.assertEqual(result["uncovered"], ["quartz"])
            else:
                self.assertEqual(result["revision"], after["revision"])
                self.assertEqual(result["generation"], after["generation"])
                self.assertEqual(result["uncovered"], [])
        self.assertEqual(seen, {old_revision, after["revision"]})
