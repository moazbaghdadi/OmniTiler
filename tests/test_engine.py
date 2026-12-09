import copy
import json
from pathlib import Path
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import Controller, Hyprland, Journal, NoMonitor, css_gaps, geometry, identity, workspace_id
from settings import Settings


MONITOR = {"id": 0, "name": "DP-2", "width": 3440, "height": 1440, "scale": 1,
           "x": 0, "y": 0, "reserved": [0, 26, 0, 0], "focused": True,
           "activeWorkspace": {"id": 1, "name": "1"}}


def window(n, workspace=1, **kwargs):
    return dict(address=hex(n), stableId=format(n + 1000, "x"), pid=n,
                mapped=True, hidden=False, acceptsInput=True, floating=False,
                pinned=False, grouped=[], fullscreen=0, monitor=0,
                workspace={"id": workspace, "name": str(workspace)},
                at=[0, 0], size=[100, 100], focusHistoryID=n, **kwargs)


class FakeHypr:
    def __init__(self, windows=()):
        self.clients = list(windows)
        self.monitors = [copy.deepcopy(MONITOR)]
        self.extra_workspaces = []
        self.calls = []
        self.fail = False
        self.no_monitor = False
        self.stubborn = False
        self.workspace_rules = []

    def query(self, name):
        if name == "clients":
            return copy.deepcopy(self.clients)
        if name == "activewindow":
            return copy.deepcopy(self.clients[0]) if self.clients else {}
        raise ValueError(name)

    def enable_hotkeys(self):
        self.hotkeys = True

    def sync_hotkeys(self, records):
        self.hotkey_windows = [r["identity"] for r in records]

    def clear_hotkeys(self):
        self.hotkeys = False

    def snapshot(self):
        names = {m["id"]: m["name"] for m in self.monitors}
        assignments = {workspace_id(c["workspace"]): names.get(c["monitor"], "DP-2") for c in self.clients}
        # extra_workspaces override client-derived assignments with the same ID.
        assignments.update({w["id"]: w["monitor"] for w in self.extra_workspaces})
        workspaces = [{"id": n, "monitor": name} for n, name in assignments.items()]
        return copy.deepcopy(dict(clients=self.clients, monitors=self.monitors,
                                  workspaces=workspaces))

    def rules(self):
        return self.workspace_rules

    def dimensions(self, m, percentages=(30, 40, 30)):
        return geometry(m, [10]*4, [5]*4, 1, percentages)

    def row_gap(self):
        return 12

    def live(self, c):
        return next((w for w in self.clients if identity(c) == identity(w)), None)

    def float(self, c, enabled):
        self.calls.append(("float", c["address"], enabled))
        if self.fail:
            raise RuntimeError("compositor unavailable")
        if self.no_monitor:
            raise NoMonitor("The window has no live monitor")
        if self.live(c):
            self.live(c)["floating"] = enabled

    def place(self, c, rect):
        self.float(c, True)
        if not self.stubborn and self.live(c):
            self.live(c).update(at=list(rect[:2]), size=list(rect[2:]))

    def move(self, c, ws, monitor):
        if self.live(c):
            self.live(c)["workspace"] = {"id": ws, "name": str(ws)}
        self.calls.append(("move", c["address"], ws))

    def focus(self, c):
        self.calls.append(("focus", c["address"]))


class GeometryTests(unittest.TestCase):
    def test_current_monitor(self):
        g = geometry(MONITOR, [10]*4, [5]*4, 1)
        self.assertEqual(g["left"], (11, 37, 1018, 1392))
        self.assertEqual(g["center"], (1041, 37, 1358, 1392))
        self.assertEqual(g["right"], (2411, 37, 1018, 1392))
        self.assertEqual(g["center"][0] + g["center"][2] / 2, 1720)

    def test_fractional_offset_and_reservations(self):
        m = dict(MONITOR, scale=1.25, x=-2752, reserved=[12, 32, 18, 48])
        g = geometry(m, [8, 9, 10, 11], [2, 3, 4, 5], 2)
        self.assertEqual(g["left"][0], -2727)
        self.assertEqual(g["left"][1], 42)
        self.assertEqual(g["left"][2], g["right"][2])
        self.assertEqual(g["right"][0] + g["right"][2] + 2 + 9 + 18, 0)

    def test_rotated_monitor(self):
        g = geometry(dict(MONITOR, transform=1), [0]*4, [0]*4, 0)
        self.assertEqual(sum(r[2] for r in g.values()), 1440)
        self.assertEqual(g["left"][3], 3414)

    def test_css(self):
        self.assertEqual(css_gaps("3"), [3]*4)
        self.assertEqual(css_gaps("3 7"), [3, 7, 3, 7])
        self.assertEqual(css_gaps("3 7 9"), [3, 7, 9, 7])


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.journal = Journal(Path(self.temp.name) / "windows.json")
        self.hypr = FakeHypr()
        self.now = 10
        self.c = Controller(self.hypr, self.journal, lambda: self.now)

    def tick(self):
        self.now += 2
        self.c.reconcile()

    def test_focus_first_and_initial_overflow(self):
        self.c.settings.update(1, overflow="workspace")
        self.hypr.clients = [window(n) for n in range(1, 8)]
        self.hypr.clients[4]["focusHistoryID"] = 0
        self.c.activate()
        records = self.c.records
        self.assertEqual(records[identity(self.hypr.clients[4])]["slot"], "center")
        self.assertEqual([sum(r["workspace"] == n for r in records.values())
                          for n in (1, 2, 3)], [3, 3, 1])
        self.assertEqual(self.hypr.calls[-1], ("focus", "0x5"))

    def test_open_order_and_vacancy(self):
        self.c.activate()
        for n in (1, 2, 3):
            self.hypr.clients.append(window(n))
            self.tick()
        self.assertEqual([r["slot"] for r in self.c.records.values()], ["center", "left", "right"])
        self.hypr.clients.pop(1)
        self.tick()
        self.hypr.clients.append(window(4))
        self.tick()
        self.assertEqual(self.c.records[identity(self.hypr.clients[-1])]["slot"], "left")
        self.assertEqual(self.c.records[identity(self.hypr.clients[1])]["slot"], "right")

    def test_burst_and_skip_occupied_or_other_monitor(self):
        self.c.settings.update(1, overflow="workspace")
        self.hypr.clients = [window(99, 2)]
        self.hypr.extra_workspaces = [{"id": 3, "monitor": "HDMI-A-1"}]
        self.hypr.workspace_rules = [{"workspaceString": "4", "monitor": "HDMI-A-1"}]
        self.c.activate()
        self.hypr.clients += [window(n) for n in range(1, 8)]
        self.c.pending_opens = [hex(n) for n in range(7, 0, -1)]
        self.tick()
        self.assertEqual(sorted(self.c.workspaces), [1, 5, 6])
        self.assertEqual(self.c.records[identity(self.hypr.clients[-1])]["slot"], "center")
        self.assertFalse(self.hypr.clients[0]["floating"])

    def test_hyprland_057_special_workspace_without_id(self):
        # Hyprland 0.57 omits "id" for special workspaces in clients/monitors.
        special = {"address": "special:qconsole", "type": "special", "name": "special:qconsole"}
        self.hypr.clients = [dict(window(9), workspace=dict(special))]
        self.hypr.monitors[0]["specialWorkspace"] = {"address": "", "type": "", "name": ""}
        self.c.activate()
        self.hypr.clients.append(window(1))
        self.tick()
        self.assertEqual([r["slot"] for r in self.c.records.values()], ["center"])
        self.assertEqual(self.c.error, "")
        self.hypr.monitors[0]["specialWorkspace"] = dict(special)
        self.assertEqual(self.c.current_workspace(), (None, None))

    def test_release_restores_windows_but_keeps_remembered_workspaces(self):
        self.hypr.clients = [window(1), window(2)]
        self.c.activate()
        self.assertEqual(self.c.settings.enabled, {1})
        self.c.command({"command": "release"})
        self.assertFalse(self.c.active)
        self.assertFalse(any(c["floating"] for c in self.hypr.clients))
        self.assertEqual(self.c.settings.enabled, {1})
        self.tick()  # Held: remembered workspaces are not re-tiled.
        self.assertFalse(self.c.active)
        self.c.command({"command": "toggle"})
        self.assertTrue(self.c.active)

    def test_exclusions_and_unmanaged_workspace(self):
        self.hypr.clients = [window(n) for n in range(1, 6)]
        for c, prop in zip(self.hypr.clients, ("floating", "pinned", "grouped", "hidden")):
            c[prop] = True
        self.hypr.clients[-1]["workspace"]["id"] = -99
        self.c.activate()
        self.hypr.clients += [window(6, 2), dict(window(7), monitor=1)]
        self.tick()
        self.assertEqual(self.c.records, {})

    def test_fullscreen_and_deliberate_move(self):
        self.hypr.clients = [window(1)]
        self.c.activate()
        c = self.hypr.clients[0]
        c.update(fullscreen=2, size=[3440, 1440], at=[0, 0])
        self.tick()
        self.assertEqual(c["size"], [3440, 1440])
        c["fullscreen"] = 0
        self.tick()
        self.assertEqual(c["size"], [1358, 1392])
        c["workspace"]["id"] = 9
        self.tick()
        self.assertFalse(c["floating"])
        self.assertFalse(self.c.records)

    def test_geometry_change_and_disconnect(self):
        self.hypr.clients = [window(1)]
        self.c.activate()
        self.hypr.monitors[0]["scale"] = 1.25
        self.tick()
        self.assertEqual(self.hypr.clients[0]["size"][0], self.c.rectangles["center"][2])
        other = dict(copy.deepcopy(MONITOR), id=1, name="HDMI-A-1", focused=False,
                     activeWorkspace={"id": 5, "name": "5"})
        self.hypr.monitors.append(other)
        del self.hypr.monitors[0]
        self.tick()
        # The workspace is suspended, not released, while its monitor is gone.
        self.assertTrue(self.c.active)
        self.assertEqual(self.c.suspended, {1})
        self.assertTrue(self.hypr.clients[0]["floating"])
        # Hyprland moves it to the remaining monitor: it resumes there.
        self.hypr.clients[0]["monitor"] = 1
        self.tick()
        self.assertEqual(self.c.suspended, set())
        self.assertEqual(self.c.workspace_monitors[1], "HDMI-A-1")
        self.assertIn(identity(self.hypr.clients[0]), self.c.records)

    def test_monitor_hotplug_keeps_workspace_enabled(self):
        # An HDMI monitor that sleeps disconnects; on wake, Hyprland can report
        # it again while the workspace still sits on its fallback output.
        self.hypr.clients = [window(1)]
        self.c.activate()
        self.hypr.monitors.clear()
        self.tick()
        self.hypr.monitors.append(copy.deepcopy(MONITOR))
        self.hypr.extra_workspaces = []
        self.hypr.extra_workspaces = [{"id": 1, "monitor": "FALLBACK"}]
        self.hypr.calls.clear()
        self.tick()
        self.assertEqual(self.hypr.calls, [])
        self.assertEqual(self.c.workspaces, {1})
        self.assertEqual(self.c.suspended, {1})
        self.hypr.extra_workspaces = []
        self.tick()
        self.assertEqual(self.c.suspended, set())
        self.assertEqual(self.hypr.clients[0]["size"][0], self.c.rectangles["center"][2])

    def test_no_outputs_pauses_without_touching_windows(self):
        # Locking can power every display off; Hyprland then has no outputs
        # and crashes if a window's floating state changes (0.56.2).
        self.hypr.clients = [window(1)]
        self.c.activate()
        layout = dict(self.c.layouts)
        self.hypr.monitors.clear()
        self.hypr.calls.clear()
        self.tick()
        self.assertEqual(self.hypr.calls, [])
        self.assertTrue(self.c.active)
        self.assertEqual(self.c.layouts, layout)
        self.hypr.monitors.append(copy.deepcopy(MONITOR))
        self.tick()
        self.assertTrue(self.hypr.clients[0]["floating"])
        self.assertIn(identity(self.hypr.clients[0]), self.c.records)

    def test_release_without_monitor_is_deferred(self):
        self.hypr.clients = [window(1)]
        self.c.activate()
        self.hypr.no_monitor = True
        self.c.deactivate(forget=True)
        self.assertFalse(self.c.active)
        self.assertTrue(self.hypr.clients[0]["floating"])
        self.assertEqual([tuple(r["identity"]) for r in self.journal.load()],
                         [identity(self.hypr.clients[0])])
        self.hypr.no_monitor = False
        self.tick()
        self.assertFalse(self.hypr.clients[0]["floating"])
        self.assertEqual(self.journal.load(), [])

    def test_startup_recovery_without_monitor_waits(self):
        self.hypr.clients = [window(1)]
        self.c.activate()
        self.c.deactivate = None  # Simulate a controller killed mid-session.
        self.hypr.no_monitor = True
        replacement = Controller(self.hypr, self.journal, lambda: self.now)
        self.assertTrue(self.hypr.clients[0]["floating"])
        self.assertTrue(self.journal.load())
        self.hypr.no_monitor = False
        self.now += 2
        replacement.reconcile()
        self.assertFalse(self.hypr.clients[0]["floating"])
        self.assertEqual(self.journal.load(), [])

    def test_failure_preserves_journal_for_retry(self):
        self.hypr.clients = [window(1)]
        self.c.activate()
        self.hypr.fail = True
        self.c.deactivate()
        self.assertTrue(self.journal.load())
        self.hypr.fail = False
        self.c.deactivate()
        self.assertEqual(self.journal.load(), [])
        self.assertFalse(self.hypr.clients[0]["floating"])

    def test_stubborn_window_released_without_loop(self):
        self.hypr.clients = [window(1)]
        self.hypr.stubborn = True
        self.c.activate()
        for _ in range(7):
            self.tick()
        count = len(self.hypr.calls)
        for _ in range(5):
            self.tick()
        self.assertEqual(len(self.hypr.calls), count)
        self.assertFalse(self.hypr.clients[0]["floating"])
        self.assertIn("could not fit", self.c.error)

    def test_recovery_and_address_reuse(self):
        self.hypr.clients = [window(1), window(2)]
        self.c.activate()
        self.hypr.clients[1]["stableId"] = "badbeef"
        self.hypr.clients[1]["floating"] = False
        self.hypr.calls.clear()
        restored = Controller(self.hypr, self.journal)
        self.assertFalse(restored.active)
        self.assertEqual(self.hypr.calls, [("float", "0x1", False)])
        self.assertEqual(self.journal.load(), [])

    def test_closed_before_reconcile_and_repeated_toggle(self):
        for _ in range(3):
            self.hypr.clients = [window(1)]
            self.c.activate()
            self.hypr.clients.clear()
            self.tick()
            self.c.deactivate()
        self.assertEqual(self.journal.load(), [])

    def test_hotkeys_swap_sizes_and_stay_swapped(self):
        self.hypr.clients = [window(n) for n in (1, 2, 3)]
        self.c.activate()
        center, left, right = self.hypr.clients
        self.c.move_slot("l", center["address"], center["stableId"])
        self.assertEqual(center["size"][0], 1018)
        self.assertEqual(left["size"][0], 1358)
        self.tick()
        self.tick()
        self.assertEqual(self.c.records[identity(center)]["slot"], "left")
        self.assertEqual(self.c.records[identity(left)]["slot"], "center")
        self.assertEqual(self.c.records[identity(right)]["slot"], "right")
        self.c.move_slot("r", center["address"], center["stableId"])
        self.assertEqual(center["size"][0], 1358)

    def test_hotkey_empty_slot_edges_and_stale_window(self):
        self.hypr.clients = [window(1)]
        self.c.activate()
        c = self.hypr.clients[0]
        self.c.move_slot("r", c["address"], c["stableId"])
        self.assertEqual(self.c.records[identity(c)]["slot"], "right")
        self.c.move_slot("r", c["address"], c["stableId"])
        self.assertEqual(self.c.records[identity(c)]["slot"], "right")
        self.c.move_slot("l", c["address"], "deadbeef")
        self.assertEqual(self.c.records[identity(c)]["slot"], "right")
        c["fullscreen"] = 2
        self.c.move_slot("l", c["address"], c["stableId"])
        self.assertEqual(self.c.records[identity(c)]["slot"], "right")
        self.c.deactivate()
        self.assertFalse(self.hypr.hotkeys)

    def test_move_existing_window_into_managed_workspace(self):
        self.hypr.clients = [window(1), window(2, 9)]
        self.c.activate()
        self.hypr.clients[1]["workspace"]["id"] = 1
        self.tick()
        self.assertEqual(self.c.records[identity(self.hypr.clients[1])]["slot"], "left")
        self.assertTrue(self.hypr.clients[1]["floating"])

    def test_hotkey_does_not_move_unmanaged_window(self):
        self.hypr.clients = [window(1), window(2, 9)]
        self.c.activate()
        c = self.hypr.clients[1]
        self.c.move_slot("l", c["address"], c["stableId"])
        self.assertFalse(c["floating"])
        self.assertEqual(c["workspace"]["id"], 9)
        self.assertNotIn(identity(c), self.c.records)


if __name__ == "__main__":
    unittest.main()


class DispatchGuardTests(unittest.TestCase):
    def backend(self, reply):
        hypr = Hyprland.__new__(Hyprland)
        hypr.sent = []
        hypr.request = lambda command: (hypr.sent.append(command), reply)[1]
        return hypr

    def test_dispatch_guard_compares_normalized_stable_id_string(self):
        # Hyprland 0.57 exposes stable_id as a string in Lua, equal to JSON.
        hypr = self.backend("ok")
        hypr.float(dict(window(1), stableId="18000006"), False)
        self.assertIn('(w) == "18000006"', hypr.sent[0])
        self.assertIn('type(s) == "number"', hypr.sent[0])

    def test_window_dispatch_checks_live_monitor_in_compositor(self):
        hypr = self.backend("ok")
        hypr.float(window(1), False)
        code = hypr.sent[0]
        self.assertIn("hl.get_monitors()", code)
        self.assertLess(code.index("omnitiler:no-monitor"), code.index("hl.dsp.window.float"))

    def test_managed_windows_are_tagged_to_hide_titlebars(self):
        hypr = self.backend("ok")
        hypr.place(window(1), (10, 38, 500, 900))
        code = hypr.sent[0]
        self.assertIn('["hyprbars:no_bar"] = true', code)
        self.assertLess(code.index('tag="+omnitiler"'), code.index("hl.dsp.window.float"))
        hypr.float(window(1), False)
        self.assertLess(hypr.sent[1].index('tag="-omnitiler"'), hypr.sent[1].index("hl.dsp.window.float"))

    def test_no_monitor_reply_raises(self):
        hypr = self.backend('error: [string "local w = ..."]:1: omnitiler:no-monitor')
        with self.assertRaises(NoMonitor):
            hypr.float(window(1), False)
