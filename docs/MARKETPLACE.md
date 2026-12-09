# Marketplace listing

**Listing:** https://omarchyplugins.com/plugin.html?id=moazbaghdadi.omnitiler-plus
(published 2026-12-09 from 0.4.2, maintainer-reviewed;
[submission](https://github.com/omacom/omarchy-plugin-marketplace/issues/17682))

**Name:** OmniTiler+ — Ultrawide Window Tiler for Omarchy

**Repository:** https://github.com/moazbaghdadi/OmniTiler-Plus

**ID:** `moazbaghdadi.omnitiler-plus`

**Version:** 0.4.0

**Author:** Moaz Baghdadi, based on OmniTiler by Fredrick Thorsen

**License:** MIT

**Category:** Productivity

**Tags:** hyprland, workspaces, bar

## Short description

Center-first column tiling for ultrawide Omarchy desktops: per-workspace column
presets, optional and stacked columns, and tiling that survives monitor sleep.

## Listing copy

Put your main app where your attention is: in the center. OmniTiler+ arranges
each enabled workspace into up to three columns — 30 / 40 / 30 by default — and
fills center, left, then right. Extra windows stack within the columns, or move
to the next empty workspace if you prefer.

Pick or edit column presets from the bar icon, per workspace; set a column to
0% for two-column or single-column layouts. Enabled workspaces are remembered
across restarts and keep their layout when a monitor sleeps or disconnects.
Super+Shift+Left/Right moves windows between columns. No root access or
Hyprland configuration edits are required.

OmniTiler+ continues [OmniTiler](https://github.com/PixDevsApps/OmniTiler) by
Fredrick Thorsen as a separate plugin. Remove the original before installing.

## Submission checks

- Public GitHub repository root with one root `manifest.json`, README with
  install and removal instructions, and MIT `LICENSE`.
- No external dependencies beyond Python 3's standard library.
- ID `moazbaghdadi.omnitiler-plus` was not in the marketplace registry on
  2026-12-09 (the original is listed as `theboxer71.omnitiler`).
- Supported baseline: Omarchy 4.6.0 / Hyprland 0.57.2; also tested on
  Omarchy 4.0.4 / Hyprland 0.56.2.
- Capabilities: local compositor IPC, window placement and workspace control,
  a window rule that hides Omarchy titlebars on tiled windows, session-local
  recovery files, and a local Python child process. No network requests,
  privileged operations, downloaded executables, or telemetry.

## Preview

- Root `preview.png`: workspace 3 tiled 25 / 50 / 25 (terminal, Neovim,
  Omawrite) with the column layouts panel open, captured on 2026-12-09 on a
  5120×1440 monitor. The mouse pointer was painted out of the bar.
- `docs/workspace.png`: the same workspace without the panel.
- `docs/presets-panel.png`: the column layouts panel alone.

## Submission

Follow the marketplace's
[submission guide](https://github.com/omacom/omarchy-plugin-marketplace/blob/main/SUBMISSION.md):
create an issue titled `[Plugin]: OmniTiler+` on `omacom/omarchy-plugin-marketplace`
with the repository URL, category, and tags above, and confirm each checklist
statement.
