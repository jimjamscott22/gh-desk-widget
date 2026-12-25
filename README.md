# GitHub desktop widget for Windows 11

A white and terracotta card on your desktop with your latest commits and open pull
requests, styled to match the Claude Changelog widget.
It refreshes every 10 minutes, and clicking a row opens it on GitHub.

![widget](docs/widget.png)

## Install

1. Install [uv](https://docs.astral.sh/uv/), then open a new terminal:

   ```powershell
   winget install --id=astral-sh.uv -e
   ```

2. Unzip this folder somewhere permanent, such as `C:\Tools\gh-desk-widget`. In that folder, run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```

The widget opens near the top right of your main screen, just left of where the Claude
Changelog widget sits. It also gets a Start menu entry and starts when you sign in. No
admin rights are needed. If you move the folder, run the installer again.

### Include private repos

Without a sign-in, the widget shows public repos only. To include private ones,
sign in once with the GitHub CLI:

```powershell
winget install --id GitHub.cli -e
gh auth login
```

Then sign out of Windows and back in, or quit the widget and start it from a new
terminal, so it can find `gh`. The widget asks `gh` for its token at each refresh,
sends it only to `api.github.com`, and never saves it. A `GH_TOKEN` or
`GITHUB_TOKEN` environment variable works too.

## Use it

- **Open a commit or PR:** click its row.
- **Move it:** drag it. It remembers where you put it.
- **Hide bot PRs:** click the gray pill to switch between "All PRs" and "No bots".
- **Refresh:** click the round arrow, or press `F5` after clicking the widget.
- **Menu:** right-click for "Always on top", "Hide bot PRs" and "Quit".
- **Can't see it?** Open "GitHub widget" from the Start menu and it comes to the front.

The widget stays behind your other windows, and Win+D shows it with the desktop.

## What it shows

- **Commits:** the newest ones you authored. GitHub's search covers default
  branches only, so commits on a feature branch appear once merged.
- **Open PRs:** every open PR in your repos, plus PRs you opened in other people's.
  Archived repos are left out.

## Options

| Option | What it does |
| --- | --- |
| `--commits 8` | Commits to show, 1 to 20 (default 5) |
| `--prs 3` | PRs to show, 1 to 20 (default 5) |
| `--minutes 5` | Minutes between refreshes (default 10) |
| `--user name` | Another GitHub user |

Quit the widget, then pass options through the installer to keep them:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -WidgetArgs '--commits 8 --prs 3'
```

`-NoStartup` skips starting at sign-in. `-Uninstall` removes the shortcuts and settings.

## Development

```powershell
uv run pytest
uv run gh-widget
```

It's Python and Tkinter, with Pillow for smooth shapes. Settings are in
`%APPDATA%\gh-desk-widget\settings.json`.
