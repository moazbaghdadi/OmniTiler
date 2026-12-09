"""Installer ordering without touching the user's shell or configuration."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import manage


class InstallTests(unittest.TestCase):
    def test_replacement_restarts_shell_after_registration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, config = root / "source", root / "config"
            target = config / "plugins" / manage.ID
            source.mkdir()
            target.mkdir(parents=True)
            manifest = json.dumps({"id": manage.ID})
            (source / "manifest.json").write_text(manifest)
            (target / "manifest.json").write_text(manifest)
            (source / "Service.qml").write_text("new service")
            (target / "Service.qml").write_text("old service")
            (config / "shell.json").write_text(json.dumps({"bar": {"layout": {
                "center": [{"id": "omarchy.clock"}]}}}))
            actions = []

            def run(*args, **kwargs):
                actions.append(args)
                if args == ("omarchy", "restart", "shell"):
                    self.assertEqual((target / "Service.qml").read_text(), "new service")
                    self.assertEqual(kwargs["timeout"], 60)

            # Never let a test reach the real plugins folder.
            with patch.multiple(manage, SOURCE=source, CONFIG=config, TARGET=target,
                                LEGACY_TARGET=config / "plugins" / manage.LEGACY_ID), \
                    patch.object(manage, "run", side_effect=run), \
                    patch.object(manage, "backup"), \
                    patch.object(manage, "stop", side_effect=lambda _id: actions.append(("stop",))), \
                    contextlib.redirect_stdout(io.StringIO()):
                manage.install()
            self.assertLess(actions.index(("stop",)),
                            actions.index(("omarchy", "plugin", "disable", manage.ID)))
            self.assertEqual(actions[-2], ("omarchy", "plugin", "enable", manage.ID,
                                           "--section", "center", "--after", "omarchy.clock"))
            self.assertEqual(actions[-1], ("omarchy", "restart", "shell"))


class StopTests(unittest.TestCase):
    def stop(self, replies, enabled_before=(1, 2)):
        calls = []
        statuses = iter(replies["status"])

        def run(*args, **kwargs):
            calls.append(args[2])
            if args[2] == "status":
                reply = next(statuses)
                if reply is None:  # IPC failed, e.g. no shell or no such target.
                    return Result(1, "")
                return Result(0, reply if isinstance(reply, str) else json.dumps(reply))
            if args[2] == "list":
                listed = replies.get("list", [])
                if listed is None:
                    return Result(1, "")
                if isinstance(listed, str):
                    return Result(0, listed)
                return Result(0, json.dumps([{"id": i, "enabled": on} for i, on in listed]))
            return Result(replies.get(args[2], 0), "")

        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / "settings.json"
            settings.write_text(json.dumps({"enabled": list(enabled_before)}))
            with patch.object(manage, "SETTINGS", settings), \
                    patch.object(manage, "run", side_effect=run), \
                    patch.object(manage.time, "sleep"):
                enabled = manage.stop(manage.LEGACY_ID)
                settings.write_text(json.dumps({"enabled": []}))  # Legacy deactivate forgot them.
                manage.remember(enabled)
                return calls, json.loads(settings.read_text())["enabled"]

    def test_release_keeps_remembered_workspaces(self):
        calls, enabled = self.stop({"status": [{"active": True, "error": ""},
                                               {"active": False, "error": ""}]})
        self.assertNotIn("deactivate", calls)
        self.assertEqual(enabled, [])  # release never touched them; nothing to restore.

    def test_legacy_deactivate_restores_remembered_workspaces(self):
        calls, enabled = self.stop({"release": 1, "status": [
            {"active": True, "error": ""}, {"active": False, "error": ""}]})
        self.assertIn("deactivate", calls)
        self.assertEqual(enabled, [1, 2])

    def test_stale_error_does_not_block_stop_but_new_one_does(self):
        self.stop({"status": [{"active": True, "error": "'id'"}, {"active": False, "error": "'id'"}]})
        with self.assertRaises(RuntimeError):
            self.stop({"status": [{"active": True, "error": ""},
                                  {"active": False, "error": "Placement failed"}]})

    def test_refusing_both_stop_commands_blocks_removal(self):
        with self.assertRaises(RuntimeError):
            self.stop({"release": 1, "deactivate": 1, "status": [{"active": True, "error": ""}]})

    def test_unreadable_status_blocks_removal_unless_confirmed_disabled(self):
        enabled = [(manage.LEGACY_ID, True)]
        for replies in ({"status": [None], "list": enabled},
                        {"status": ["Function not found."], "list": enabled},
                        {"status": ['["not", "a", "state"]'], "list": enabled},
                        {"status": [None], "list": None},
                        {"status": [None], "list": "not json"}):
            with self.subTest(replies=replies), self.assertRaises(RuntimeError):
                self.stop(replies)

    def test_unreadable_status_of_disabled_plugin_is_stopped(self):
        for listed in ([(manage.LEGACY_ID, False)], [("someone.else", True)]):
            with self.subTest(listed=listed):
                calls, _ = self.stop({"status": [None], "list": listed})
                self.assertNotIn("release", calls)
                self.assertNotIn("deactivate", calls)


class Result:
    def __init__(self, returncode, stdout):
        self.returncode, self.stdout = returncode, stdout


class LegacyTests(unittest.TestCase):
    def replace(self, legacy, codes=None, removes=True):
        """Run remove_legacy with `omarchy plugin` exit codes; returns (result, actions)."""
        codes = codes or {}
        actions = []

        def run(*args, **kwargs):
            actions.append(args[:3])
            if args[2] == "remove" and removes and not codes.get("remove"):
                shutil.rmtree(legacy)
            return Result(codes.get(args[2], 0), "")

        with patch.object(manage, "LEGACY_TARGET", legacy), \
                patch.object(manage, "stop", side_effect=lambda _id: actions.append("stop") or [3]), \
                patch.object(manage, "remember", side_effect=lambda e: actions.append(("remember", e))), \
                patch.object(manage, "run", side_effect=run), \
                contextlib.redirect_stdout(io.StringIO()):
            return manage.remove_legacy(), actions

    def legacy(self, directory):
        legacy = Path(directory) / manage.LEGACY_ID
        legacy.mkdir()
        (legacy / "manifest.json").write_text(json.dumps({"id": manage.LEGACY_ID}))
        return legacy

    def test_original_installation_is_replaced_and_workspaces_kept(self):
        with tempfile.TemporaryDirectory() as directory:
            legacy = self.legacy(directory)
            result, actions = self.replace(legacy)
            self.assertEqual(result, [3])
            self.assertEqual(actions[:3], ["stop", ("omarchy", "plugin", "disable"), ("remember", [3])])
            self.assertFalse(legacy.exists())

    def test_original_is_kept_when_it_does_not_stop(self):
        with tempfile.TemporaryDirectory() as directory:
            legacy = self.legacy(directory)
            with patch.object(manage, "LEGACY_TARGET", legacy), \
                    patch.object(manage, "stop", side_effect=RuntimeError("did not stop")), \
                    patch.object(manage, "run") as run:
                with self.assertRaises(RuntimeError):
                    manage.remove_legacy()
            run.assert_not_called()
            self.assertTrue(legacy.exists())

    def test_original_is_kept_when_disable_or_remove_fails(self):
        for codes, removes in (({"disable": 1}, True), ({"remove": 1}, True), ({}, False)):
            with self.subTest(codes=codes, removes=removes), tempfile.TemporaryDirectory() as directory:
                legacy = self.legacy(directory)
                with self.assertRaises(RuntimeError):
                    self.replace(legacy, codes, removes)
                self.assertTrue(legacy.exists())

    def test_unrelated_folder_under_original_id_is_left_alone(self):
        with tempfile.TemporaryDirectory() as directory:
            legacy = Path(directory) / manage.LEGACY_ID
            legacy.mkdir()
            (legacy / "manifest.json").write_text(json.dumps({"id": "someone.else"}))
            with patch.object(manage, "LEGACY_TARGET", legacy), \
                    patch.object(manage, "stop") as stop:
                self.assertIsNone(manage.remove_legacy())
            stop.assert_not_called()
            self.assertTrue(legacy.exists())
