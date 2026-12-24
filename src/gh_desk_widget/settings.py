"""Remember the widget's position and menu choices between runs."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path


def settings_path() -> Path:
    base = os.environ.get("APPDATA") or Path.home() / ".config"
    return Path(base) / "gh-desk-widget" / "settings.json"


@dataclass
class Settings:
    x: int | None = None
    y: int | None = None
    topmost: bool = False
    hide_bots: bool = False

    @classmethod
    def load(cls) -> Settings:
        try:
            data = json.loads(settings_path().read_text(encoding="utf-8"))
            x, y = data.get("x"), data.get("y")
        except (OSError, ValueError, AttributeError):
            return cls()  # first run, or an unreadable file: start from the defaults
        return cls(
            x=x if isinstance(x, int) else None,
            y=y if isinstance(y, int) else None,
            topmost=data.get("topmost") is True,
            hide_bots=data.get("hide_bots") is True,
        )

    def save(self) -> None:
        path = settings_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        except OSError:
            pass  # losing the saved position isn't worth interrupting the widget
