#!/usr/bin/env python3
"""Local developer installation. Marketplace installs use `omarchy plugin add`."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

ID = "moazbaghdadi.omnitiler-plus"
# The original plugin's ID, which this fork used before it was renamed.
LEGACY_ID = "theboxer71.omnitiler"
SOURCE = Path(__file__).resolve().parent
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "omarchy"
TARGET = CONFIG / "plugins" / ID
LEGACY_TARGET = CONFIG / "plugins" / LEGACY_ID


def run(*args, check=True, timeout=20):
    return subprocess.run(args, check=check, text=True, capture_output=True, timeout=timeout)


SETTINGS = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "omnitiler/settings.json"


def status():
    """The running service's state, or None when it cannot be read."""
    result = run("omarchy-shell", "omnitiler", "status", check=False)
    if result.returncode:
        return None
    try:
        state = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    return state if isinstance(state, dict) and "active" in state else None


def enabled_in_shell(plugin_id):
    """Whether Omarchy has the plugin enabled; None when that cannot be told."""
    result = run("omarchy", "plugin", "list", "--json", check=False)
    if result.returncode:
        return None
    try:
        plugins = json.loads(result.stdout)
        return next((bool(p["enabled"]) for p in plugins if p["id"] == plugin_id), False)
    except (ValueError, TypeError, KeyError):
        return None


def remembered():
    try:
        return json.loads(SETTINGS.read_text()).get("enabled")
    except (OSError, ValueError, AttributeError):
        return None


def remember(enabled):
    """Put back workspaces a legacy deactivate forgot; the helper is stopped now."""
    if enabled is None or remembered() == enabled:
        return
    data = json.loads(SETTINGS.read_text())
    data["enabled"] = enabled
    SETTINGS.write_text(json.dumps(data, indent=2))


def stop(plugin_id):
    """Restore every window before files change; return workspaces to remember.

    `release` keeps the remembered workspaces. Installations older than it only
    offer `deactivate`, which forgets them, so they are put back afterwards.
    An unreadable status counts as stopped only when Omarchy confirms the
    plugin is disabled: otherwise it may still manage windows.
    """
    before = status()
    if before is None:
        if enabled_in_shell(plugin_id) is False:
            return None
        raise RuntimeError(f"Could not read the state of {plugin_id}, which may still manage "
                           "windows; refusing to remove its recovery code. Start the Omarchy "
                           "shell (or disable the plugin) and retry.")
    enabled = None
    if run("omarchy-shell", "omnitiler", "release", check=False).returncode:
        enabled = remembered()
        if run("omarchy-shell", "omnitiler", "deactivate", check=False).returncode:
            raise RuntimeError("OmniTiler did not accept release or deactivate; "
                               "refusing to remove its recovery code")
    for _ in range(40):
        state = status()
        if state and not state["active"]:
            # An error the helper already reported is not a failed stop.
            if state.get("error") and state["error"] != before.get("error"):
                raise RuntimeError(state["error"])
            return enabled
        time.sleep(0.1)
    raise RuntimeError("OmniTiler did not stop; refusing to remove its recovery code")


def backup():
    config = CONFIG / "shell.json"
    if config.exists():
        directory = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "omnitiler/backups"
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / ("shell-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
        shutil.copy2(config, target)
        print("Shell configuration backup:", target)


def owned_target():
    if TARGET.is_symlink():
        raise RuntimeError("Refusing to replace a symlink installation")
    if TARGET.exists() and json.loads((TARGET / "manifest.json").read_text())["id"] != ID:
        raise RuntimeError("Installation path belongs to another plugin")


def remove_legacy():
    """Replace an OmniTiler installed under the original ID.

    Both share the IPC target and settings, so they must never run together.
    Its windows are restored first and the remembered workspaces carry over.
    The original is kept unless it stopped and Omarchy removed it normally:
    its code is what restores windows it still manages.
    """
    if LEGACY_TARGET.is_symlink() or not LEGACY_TARGET.is_dir():
        return None
    try:
        if json.loads((LEGACY_TARGET / "manifest.json").read_text())["id"] != LEGACY_ID:
            return None
    except (OSError, ValueError, KeyError):
        return None
    enabled = stop(LEGACY_ID)
    disabled = run("omarchy", "plugin", "disable", LEGACY_ID, check=False)
    remember(enabled)
    if disabled.returncode:
        raise RuntimeError(f"Could not disable {LEGACY_ID}; it was left installed. "
                           f"Remove it with `omarchy plugin remove {LEGACY_ID}`, then retry.")
    removed = run("omarchy", "plugin", "remove", LEGACY_ID, "--yes", check=False)
    if removed.returncode or LEGACY_TARGET.exists():
        raise RuntimeError(f"Could not remove {LEGACY_ID}; it was left installed and disabled. "
                           f"Remove it with `omarchy plugin remove {LEGACY_ID}`, then retry.")
    print("Replaced the OmniTiler installation", LEGACY_ID)
    return enabled


def install():
    if SOURCE == TARGET:
        raise RuntimeError("Run the installer from the source repository")
    run("omarchy", "plugin", "validate", str(SOURCE))
    owned_target()
    backup()
    remove_legacy()
    enabled = None
    if TARGET.exists():
        enabled = stop(ID)
        run("omarchy", "plugin", "disable", ID)
        remember(enabled)
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="omnitiler-install-", dir=CONFIG) as directory:
        staged = Path(directory) / ID
        shutil.copytree(SOURCE, staged, ignore=shutil.ignore_patterns(
            ".git", "__pycache__", "*.pyc", "test-results", ".pytest_cache"))
        run("omarchy", "plugin", "validate", str(staged))
        if TARGET.exists():
            TARGET.rename(Path(directory) / "previous")
        staged.rename(TARGET)
    run("omarchy-shell", "shell", "rescanPlugins")
    # CLI performs a targeted, persisted layout change; clock anchor is untouched.
    config = json.loads((CONFIG / "shell.json").read_text())
    center = config.get("bar", {}).get("layout", {}).get("center", [])
    args = ["omarchy", "plugin", "enable", ID, "--section", "center"]
    if any(e.get("id") == "omarchy.clock" for e in center):
        args += ["--after", "omarchy.clock"]
    run(*args)
    # Rescanning can retain cached QML types at the same plugin URL: the new
    # Python helper runs, but old widget handlers and IPC methods remain live.
    # Restart only after the enabled bar entry has been persisted.
    run("omarchy", "restart", "shell", timeout=60)
    print("Installed OmniTiler+ beside the clock. Remembered workspaces are re-tiled.")


def remove():
    owned_target()
    if not TARGET.exists():
        print("OmniTiler is not installed")
        return
    backup()
    remember_after = stop(ID)
    run("omarchy", "plugin", "disable", ID)
    remember(remember_after)
    shutil.rmtree(TARGET)
    run("omarchy-shell", "shell", "rescanPlugins")
    print("Removed OmniTiler. Other plugins and settings were preserved.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", "remove"])
    args = parser.parse_args()
    {"install": install, "remove": remove}[args.action]()
