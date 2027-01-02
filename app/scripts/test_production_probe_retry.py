from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).with_name("production_browser_selenium_smoke.py")


class FakeTimeout(Exception):
    pass


def load_smoke_module():
    selenium = types.ModuleType("selenium")
    webdriver = types.ModuleType("selenium.webdriver")
    selenium.webdriver = webdriver
    common = types.ModuleType("selenium.common")
    exceptions = types.ModuleType("selenium.common.exceptions")
    exceptions.TimeoutException = FakeTimeout
    chrome = types.ModuleType("selenium.webdriver.chrome")
    options = types.ModuleType("selenium.webdriver.chrome.options")
    options.Options = object
    support = types.ModuleType("selenium.webdriver.support")
    ui = types.ModuleType("selenium.webdriver.support.ui")
    ui.WebDriverWait = object
    stubs = {
        "selenium": selenium,
        "selenium.webdriver": webdriver,
        "selenium.common": common,
        "selenium.common.exceptions": exceptions,
        "selenium.webdriver.chrome": chrome,
        "selenium.webdriver.chrome.options": options,
        "selenium.webdriver.support": support,
        "selenium.webdriver.support.ui": ui,
    }
    spec = importlib.util.spec_from_file_location("production_browser_retry_under_test", SCRIPT)
    if spec is None or spec.loader is None:
        raise AssertionError("unable to load browser smoke module")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, stubs):
        spec.loader.exec_module(module)
    return module


class ProductionProbeRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = load_smoke_module()

    def test_transient_declared_failure_is_retried_once(self) -> None:
        calls = []

        def load(*_args) -> str:
            calls.append("call")
            if len(calls) == 1:
                raise FakeTimeout("transient")
            return "ready"

        with patch.object(self.module, "load_dom", side_effect=load), patch.object(
            self.module.time, "sleep", return_value=None
        ):
            result = self.module.load_roundtrip_dom(
                object(), "https://example.invalid/", "valparaiso", 390, 844, 253
            )

        self.assertEqual(result, "ready")
        self.assertEqual(len(calls), 2)

    def test_persistent_declared_failure_remains_terminal(self) -> None:
        calls = []

        def load(*_args) -> None:
            calls.append("call")
            raise FakeTimeout("persistent")

        with patch.object(self.module, "load_dom", side_effect=load), patch.object(
            self.module.time, "sleep", return_value=None
        ), self.assertRaisesRegex(FakeTimeout, "persistent"):
            self.module.load_roundtrip_dom(
                object(), "https://example.invalid/", "valparaiso", 390, 844, 253
            )
        self.assertEqual(len(calls), 2)

    def test_undeclared_failure_is_not_retried(self) -> None:
        calls = []

        def load(*_args) -> None:
            calls.append("call")
            raise RuntimeError("not transient")

        with patch.object(self.module, "load_dom", side_effect=load), self.assertRaisesRegex(
            RuntimeError, "not transient"
        ):
            self.module.load_roundtrip_dom(
                object(), "https://example.invalid/", "valparaiso", 390, 844, 253
            )
        self.assertEqual(len(calls), 1)


    def _render_fixture(self, rows):
        module = self.module
        event_id = "agenda_gijon_7c6a8a011acc419d"

        class Driver:
            def __init__(self):
                self.rows = iter(rows)
                self.calls = 0

            def execute_script(self, script, target, forbidden):
                assert target == event_id
                assert "data-grouped-event-id" in script
                assert forbidden == module.GIJON_FORBIDDEN_TITLE_FRAGMENT
                self.calls += 1
                return next(self.rows)

        class Wait:
            def __init__(self, driver, timeout, poll_frequency):
                self.driver = driver
                assert timeout == module.READY_TIMEOUT_SECONDS
                assert poll_frequency == 0.05

            def until(self, condition):
                for _ in range(3):
                    result = condition(self.driver)
                    if result:
                        return result
                raise FakeTimeout("fixture timeout")

        driver = Driver()
        with patch.object(module, "WebDriverWait", Wait):
            evidence = module.wait_for_gijon_semantic_evidence(driver, event_id)
        return evidence, driver.calls

    def test_grouped_exhibition_arrives_after_ready_flag(self):
        empty = {"matches": [], "forbiddenHits": [], "safeMode": ""}
        ready = {"matches": [{"id": "agenda_gijon_7c6a8a011acc419d",
                              "category": "exposiciones", "heading": "Cosiquines de La Campa"}],
                 "forbiddenHits": [], "safeMode": ""}
        evidence, calls = self._render_fixture([empty, empty, ready])
        self.assertEqual(evidence, ready)
        self.assertEqual(calls, 3)

    def test_true_absence_remains_failure_evidence(self):
        empty = {"matches": [], "forbiddenHits": [], "safeMode": ""}
        evidence, calls = self._render_fixture([empty, empty, empty])
        self.assertEqual(evidence, empty)
        self.assertEqual(calls, 3)

    def test_bad_evidence_is_never_retried_away(self):
        target = {"id": "agenda_gijon_7c6a8a011acc419d", "category": "exposiciones",
                  "heading": "Cosiquines de La Campa"}
        ready = {"matches": [target], "safeMode": "", "forbiddenHits": []}
        for bad in (
            {"matches": [target, target], "safeMode": "", "forbiddenHits": []},
            {"matches": [{**target, "category": "musica"}], "safeMode": "", "forbiddenHits": []},
            {"matches": [{**target, "heading": "Other title"}], "safeMode": "", "forbiddenHits": []},
            {"matches": [], "safeMode": "active", "forbiddenHits": []},
            {"matches": [], "safeMode": "", "forbiddenHits": [{"heading": "Malformed caption"}]},
        ):
            with self.subTest(bad=bad):
                evidence, calls = self._render_fixture([bad, ready])
                self.assertEqual(evidence, bad)
                self.assertEqual(calls, 1)


def run_contract() -> dict[str, object]:
    result = unittest.TextTestRunner(verbosity=1).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(ProductionProbeRetryTests)
    )
    if not result.wasSuccessful():
        raise SystemExit(1)
    return {"tests": result.testsRun, "successful": True}


if __name__ == "__main__":
    run_contract()
