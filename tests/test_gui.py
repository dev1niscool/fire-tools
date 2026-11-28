"""Headless tests for the desktop operation boundary."""

import importlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import threading
import time
import unittest


class WorkerTests(unittest.TestCase):
    def setUp(self):
        # Importing the module must work without a display or a configured toolkit.
        gui = importlib.import_module("open_fire_toolkit.gui")
        self.worker = gui.Worker()

    def wait_for_result(self):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            self.worker.drain()
            if not self.worker.busy:
                return
            time.sleep(0.001)
        self.fail("Background operation did not complete")

    def test_concurrent_submission_is_rejected_without_running_later(self):
        held = threading.Event()
        unexpected = threading.Event()
        finished = []
        self.assertTrue(self.worker.submit(lambda log: held.wait(2), finished.append, self.fail))
        try:
            self.assertFalse(
                self.worker.submit(lambda log: unexpected.set(), finished.append, self.fail)
            )
        finally:
            held.set()
        self.wait_for_result()
        self.assertEqual(finished, [True])
        self.assertFalse(unexpected.is_set())

    def test_logs_and_success_callbacks_only_run_on_caller_thread(self):
        caller = threading.get_ident()
        observed = []

        def action(log):
            log("read one")
            return threading.get_ident()

        self.assertTrue(self.worker.submit(
            action,
            lambda thread_id: observed.append(("result", thread_id, threading.get_ident())),
            self.fail,
            lambda line: observed.append(("log", line, threading.get_ident())),
        ))
        self.assertEqual(observed, [])
        self.wait_for_result()
        self.assertEqual(observed[0], ("log", "read one", caller))
        self.assertEqual(observed[1][0], "result")
        self.assertNotEqual(observed[1][1], caller)
        self.assertEqual(observed[1][2], caller)

    def test_failure_clears_busy_and_allows_retry(self):
        def action(log):
            raise ValueError("unplugged")

        errors, finished = [], []
        self.assertTrue(self.worker.submit(action, self.fail, errors.append))
        self.wait_for_result()
        self.assertEqual([str(error) for error in errors], ["unplugged"])
        self.assertTrue(self.worker.submit(lambda log: "retry", finished.append, self.fail))
        self.wait_for_result()
        self.assertEqual(finished, ["retry"])


class BundledSelectionTests(unittest.TestCase):
    def test_bundled_selection_clears_old_paths_before_loading_and_preserves_preview(self):
        from open_fire_toolkit.gui import App
        app = App.__new__(App)
        app.apk_paths = [Path("stale.apk")]
        app.bundle_hashes = None
        app.worker = Mock(busy=False)
        app.review = None
        app.apk_table = Mock()
        app.apk_table.get_children.return_value = []
        app._sync_controls = Mock()
        app._append_log = Mock()
        app._start = Mock()
        app._load_bundled_apks()
        self.assertEqual(app.apk_paths, [])
        _, load, complete = app._start.call_args.args
        paths = tuple(map(Path, ["one.apk", "two.apk", "three.apk", "four.apk"]))
        with patch("open_fire_toolkit.gui.bundled_hashes", side_effect=ValueError("checksum")):
            with self.assertRaisesRegex(ValueError, "checksum"):
                load(None)
        self.assertFalse(app.bundle_hashes)
        self.assertFalse(app.apk_paths)
        hashes = dict.fromkeys(paths, "a" * 64)
        with patch("open_fire_toolkit.gui.bundled_hashes", return_value=hashes):
            complete(load(None))
        self.assertTrue(app.bundle_hashes)
        self.assertEqual(tuple(app.apk_paths), paths)
        app._plan = Mock()
        toolkit = Mock()
        app._plan_play()
        app._plan.call_args.args[1](toolkit, "owner")
        toolkit.plan_bundled_google_play.assert_called_once_with("owner", paths, expected_hashes=hashes)
        toolkit.execute.assert_not_called()
        app.files = Mock()
        app.files.askopenfilenames.return_value = ()
        app.root = Mock()
        app._choose_apks()
        self.assertTrue(app.bundle_hashes)
        app.files.askopenfilenames.return_value = ('adapter.apk',)
        app._choose_apks()
        self.assertEqual(app.apk_paths, [Path('adapter.apk')])
        self.assertFalse(app.bundle_hashes)


class WindowsToolFolderTests(unittest.TestCase):
    def test_cancel_or_incomplete_folder_preserves_paths_then_loads_prepared_folder(self):
        from open_fire_toolkit.gui import App

        app = App.__new__(App)
        app.root, app.files, app._show_error = Mock(), Mock(), Mock()
        app.paths = [Mock() for _ in range(4)]
        app.files.askdirectory.return_value = ""
        app._browse_windows_tools()
        app._show_error.assert_not_called()
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "Fire Tools"
            tools = ("platform-tools/adb.exe", "build-tools/aapt.exe",
                     "build-tools/lib/apksigner.jar", "runtime/bin/java.exe")
            for relative in tools:
                path = folder / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            app.files.askdirectory.return_value = str(folder)
            app._browse_windows_tools()
            app._show_error.assert_called_once()
            self.assertIn("Windows tool downloads", str(app._show_error.call_args))
            for variable in app.paths:
                variable.set.assert_not_called()
            for relative in ("platform-tools/AdbWinApi.dll", "platform-tools/AdbWinUsbApi.dll",
                             "runtime/bin/jli.dll", "runtime/bin/server/jvm.dll", "runtime/lib/modules"):
                path = folder / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            app._show_error.reset_mock()
            app._browse_windows_tools()
            app._show_error.assert_not_called()
            for variable, relative in zip(app.paths, tools, strict=True):
                variable.set.assert_called_once_with(str((folder / relative).resolve()))


if __name__ == "__main__":
    unittest.main()
