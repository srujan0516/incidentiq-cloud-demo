"""Run a trusted checkout's tests in a temporary workspace, out of the API process."""

import json
import sys
import unittest
from pathlib import Path


def run(runner, directory, file, report):
    root = Path.cwd()
    sys.path.insert(0, str(root))
    target = str(root / file)
    seen = set()
    outcomes = {}
    reached = {}

    def trace(frame, event, arg):
        if frame.f_code.co_filename != target:
            return None
        if event == "line":
            seen.add(frame.f_lineno)
        return trace

    def record(name, outcome):
        if name in outcomes:
            raise RuntimeError("Ambiguous duplicate test ID")
        outcomes[name] = outcome
        reached[name] = sorted(seen)

    class Results(unittest.TestResult):
        def startTest(self, test):
            super().startTest(test)
            seen.clear()
            self.state = "error"
            sys.settrace(trace)

        def stopTest(self, test):
            sys.settrace(None)
            record(test.id(), self.state)
            super().stopTest(test)

        def addSuccess(self, test):
            self.state = "pass"

        def addFailure(self, test, err):
            self.state = "fail"

        def addError(self, test, err):
            self.state = "error"
            super().addError(test, err)

        def addSkip(self, test, reason):
            self.state = "skip"

    class Collect:
        def pytest_runtest_call(self, item):
            seen.clear()
            sys.settrace(trace)

        def pytest_runtest_logreport(self, report):
            sys.settrace(None)
            if report.when == "call":
                outcome = {"passed": "pass", "failed": "fail", "skipped": "skip"}[report.outcome]
                if hasattr(report, "wasxfail"):
                    outcome = "skip"
                record(report.nodeid, outcome)
            elif report.failed:
                outcomes[report.nodeid] = "error"
            elif report.skipped:
                outcomes[report.nodeid] = "skip"

    if runner == "pytest":
        import pytest

        code = pytest.main(
            ["-q", "--tb=no", "-p", "no:cacheprovider", "-o", "addopts=", "--rootdir=.", directory],
            plugins=[Collect()],
        )
        if code not in (0, 1):
            raise RuntimeError("Test collection failed")
    else:
        suite = unittest.defaultTestLoader.discover(directory)
        result = Results()
        suite.run(result)
        if result.errors or result.unexpectedSuccesses or result.expectedFailures:
            raise RuntimeError("Test suite has errors or ambiguous outcomes")
    if len(outcomes) > 10000:
        raise RuntimeError("Too many tests for local repair")
    Path(report).write_text(json.dumps({"outcomes": outcomes, "reached": reached}), encoding="utf8")


if __name__ == "__main__":
    run(*sys.argv[1:])
