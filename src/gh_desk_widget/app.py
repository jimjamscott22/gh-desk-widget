"""Desktop widget that lists your latest GitHub commits and open pull requests.

Click a row to open it on GitHub. Drag to move. Right-click for the menu.
"""

from __future__ import annotations

import argparse
import queue
import socket
import threading
import tkinter as tk
import urllib.parse
import webbrowser
from datetime import datetime, timezone
from tkinter import font as tkfont

from gh_desk_widget import windows
from gh_desk_widget.github import Commit, GitHubError, Snapshot, ago, fetch
from gh_desk_widget.settings import Settings

DEFAULT_USER = "jimjamscott22"

BG = "#202020"
HOVER = "#2d2d2d"
LINE = "#383838"
FG = "#f3f3f3"
MUTED = "#a0a0a0"
BLUE = "#6cb6ff"
GREEN = "#57ab5a"
AMBER = "#e0a33e"

WIDTH = 380  # at 100% display scaling
DRAG_THRESHOLD = 4
RETRY_MS = 60_000  # after a failed fetch, such as at sign-in before Wi-Fi connects
REDRAW_MS = 60_000  # keeps "5m ago" honest between fetches
INSTANCE_PORT = 47613  # loopback only; lets a second launch find the running widget


def claim_instance() -> socket.socket | None:
    """Return a listening socket, or None after asking the running widget to show itself."""
    server = socket.socket()
    try:
        server.bind(("127.0.0.1", INSTANCE_PORT))
        server.listen()
    except OSError:
        server.close()
        try:
            socket.create_connection(("127.0.0.1", INSTANCE_PORT), timeout=2).close()
        except OSError:
            pass
        return None
    return server


class Widget:
    def __init__(self, root: tk.Tk, user: str, commit_rows: int, pr_rows: int, minutes: float) -> None:
        self.root = root
        self.user = user
        self.commit_rows = commit_rows
        self.pr_rows = pr_rows
        self.refresh_ms = int(minutes * 60_000)
        self.settings = Settings.load()
        self.snapshot: Snapshot | None = None
        self.error = ""
        self.loading = False
        self.events: queue.Queue[Snapshot | str | None] = queue.Queue()
        self.press = (0, 0, 0, 0)
        self.dragged = False
        self.refresh_job: str | None = None

        # Fonts are in points and scale by themselves; pixel sizes need this factor.
        self.scale = root.winfo_fpixels("1i") / 96
        self.title_font = tkfont.Font(family="Segoe UI", size=10, weight="bold")
        self.row_font = tkfont.Font(family="Segoe UI", size=10)
        self.small_font = tkfont.Font(family="Segoe UI", size=8)
        self.mono_font = tkfont.Font(family="Consolas", size=9)

        root.title("GitHub widget")
        root.configure(bg=LINE)
        root.overrideredirect(True)
        root.attributes("-topmost", self.settings.topmost)

        pad = self.px(14)
        self.body = tk.Frame(root, bg=BG, padx=pad, pady=self.px(10))
        self.body.pack(padx=1, pady=1)  # the 1px gap shows the root colour as a border
        self.inner_width = self.px(WIDTH) - 2 * pad

        self.topmost = tk.BooleanVar(value=self.settings.topmost)
        self.hide_bots = tk.BooleanVar(value=self.settings.hide_bots)
        self.menu = tk.Menu(root, tearoff=False)
        self.menu.add_command(label="Refresh now", command=self.refresh)
        self.menu.add_command(label="Open GitHub profile", command=lambda: self.open(f"https://github.com/{user}"))
        self.menu.add_separator()
        self.menu.add_checkbutton(label="Always on top", variable=self.topmost, command=self.apply_menu)
        self.menu.add_checkbutton(label="Hide bot PRs", variable=self.hide_bots, command=self.apply_menu)
        self.menu.add_separator()
        self.menu.add_command(label="Quit", command=root.destroy)

        # Bound once on the root: Tk sends every child's mouse events here too.
        root.bind("<ButtonPress-1>", self.start_drag)
        root.bind("<B1-Motion>", self.drag)
        root.bind("<ButtonRelease-1>", self.end_drag)
        root.bind("<Button-3>", self.show_menu)
        root.bind("<F5>", lambda _event: self.refresh())

        self.draw()
        self.place()
        windows.round_corners(root)
        self.refresh()
        self.poll_events()
        root.after(REDRAW_MS, self.redraw_tick)

    def px(self, size: int) -> int:
        return round(size * self.scale)

    # Data ---------------------------------------------------------------

    def refresh(self) -> None:
        self.schedule_refresh(self.refresh_ms)
        if self.loading:
            return
        self.loading = True
        self.draw()
        threading.Thread(target=self.fetch_in_background, daemon=True).start()

    def schedule_refresh(self, delay_ms: int) -> None:
        if self.refresh_job:
            self.root.after_cancel(self.refresh_job)
        self.refresh_job = self.root.after(delay_ms, self.refresh)

    def fetch_in_background(self) -> None:
        # Tk isn't thread-safe, so results go through a queue.
        try:
            self.events.put(fetch(self.user, self.commit_rows))
        except GitHubError as error:
            self.events.put(str(error))
        except Exception as error:  # an unexpected reply must not leave the widget stuck on "Updating"
            self.events.put(f"Unexpected reply from GitHub ({type(error).__name__})")

    def poll_events(self) -> None:
        while not self.events.empty():
            event = self.events.get()
            if event is None:
                self.come_forward()
                continue
            self.loading = False
            if isinstance(event, Snapshot):
                self.snapshot, self.error = event, ""
            else:
                self.error = event  # the last good lists stay on screen
                self.schedule_refresh(RETRY_MS)
            self.draw()
        self.root.after(200, self.poll_events)

    def listen_for_launches(self, server: socket.socket) -> None:
        def loop() -> None:
            while True:
                connection, _address = server.accept()
                connection.close()
                self.events.put(None)

        threading.Thread(target=loop, daemon=True).start()

    # Drawing ------------------------------------------------------------

    def redraw_tick(self) -> None:
        self.draw()
        self.root.after(REDRAW_MS, self.redraw_tick)

    def draw(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        # Fixes the width, so the widget doesn't resize with its longest title.
        tk.Frame(self.body, bg=BG, width=self.inner_width, height=1).pack()

        header = self.line(self.body)
        self.label(header, f"@{self.user}", self.title_font, FG).pack(side="left")
        button = self.label(header, "\u21bb", self.title_font, MUTED)
        button.configure(cursor="hand2")
        button.pack(side="right")
        button.on_click = self.refresh

        now = datetime.now(timezone.utc)
        if self.snapshot:
            self.draw_commits(self.snapshot.commits, now)
            self.draw_prs(self.snapshot, now)
        self.draw_footer(now)

    def draw_commits(self, commits: list[Commit], now: datetime) -> None:
        self.heading("Latest commits")
        for commit in commits:
            self.row(commit.message, f"{commit.repo}  \u00b7  {ago(commit.at, now)}", commit.sha, BLUE, commit.url)
        if not commits:
            self.label(self.body, "No commits found", self.row_font, MUTED).pack(anchor="w")

    def draw_prs(self, snapshot: Snapshot, now: datetime) -> None:
        prs, total = snapshot.prs, snapshot.pr_total
        if self.hide_bots.get():
            people = [pr for pr in prs if not pr.is_bot]
            total -= len(prs) - len(people)
            prs = people
        self.heading(f"Open PRs  {total}")
        for pr in prs[: self.pr_rows]:
            detail = f"{pr.repo}  \u00b7  {pr.author}  \u00b7  {ago(pr.updated, now)}"
            self.row(pr.title, detail, f"Draft #{pr.number}" if pr.draft else f"#{pr.number}",
                     MUTED if pr.draft else GREEN, pr.url)
        hidden = total - min(len(prs), self.pr_rows)
        if hidden > 0:
            more = self.label(self.body, f"+{hidden} more on GitHub", self.small_font, BLUE)
            more.configure(cursor="hand2")
            more.pack(anchor="w", pady=(self.px(2), 0))
            query = urllib.parse.urlencode({"q": f"is:open is:pr archived:false user:{self.user} sort:updated-desc"})
            more.on_click = lambda: self.open(f"https://github.com/pulls?{query}")
        if total == 0:
            self.label(self.body, "Nothing open", self.row_font, MUTED).pack(anchor="w")

    def draw_footer(self, now: datetime) -> None:
        if self.loading:
            text, color = "Updating\u2026", MUTED
        elif self.error:
            text, color = self.error, AMBER
        elif self.snapshot:
            text, color = f"Updated {ago(self.snapshot.fetched, now)}", MUTED
            if not self.snapshot.signed_in:
                text += "  \u00b7  public repos only"
        else:
            text, color = "", MUTED
        self.label(self.body, text, self.small_font, color).pack(anchor="w", pady=(self.px(8), 0))

    def heading(self, text: str) -> None:
        tk.Frame(self.body, bg=LINE, height=1).pack(fill="x", pady=self.px(8))
        self.label(self.body, text, self.title_font, MUTED).pack(anchor="w", pady=(0, self.px(2)))

    def row(self, title: str, detail: str, tag: str, tag_color: str, url: str) -> None:
        row = tk.Frame(self.body, bg=BG, cursor="hand2", pady=self.px(3))
        row.pack(fill="x")
        top = self.line(row)
        self.label(top, tag, self.mono_font, tag_color).pack(side="right")
        room = self.inner_width - self.mono_font.measure(tag) - self.px(12)
        self.label(top, self.shorten(title, self.row_font, room), self.row_font, FG).pack(side="left")
        self.label(row, self.shorten(detail, self.small_font, self.inner_width), self.small_font, MUTED).pack(anchor="w")
        row.on_click = lambda: self.open(url)
        row.bind("<Enter>", lambda _event: self.tint(row, HOVER))
        row.bind("<Leave>", lambda _event: self.tint(row, BG))

    def line(self, parent: tk.Widget) -> tk.Frame:
        frame = tk.Frame(parent, bg=BG)
        frame.pack(fill="x")
        return frame

    def label(self, parent: tk.Widget, text: str, font: tkfont.Font, color: str) -> tk.Label:
        return tk.Label(parent, text=text, font=font, fg=color, bg=BG, bd=0, padx=0, pady=0)

    def tint(self, widget: tk.Widget, color: str) -> None:
        widget.configure(bg=color)
        for child in widget.winfo_children():
            self.tint(child, color)

    @staticmethod
    def shorten(text: str, font: tkfont.Font, room: int) -> str:
        if font.measure(text) <= room:
            return text
        while text and font.measure(text + "\u2026") > room:
            text = text[:-1]
        return text.rstrip() + "\u2026"

    # Window -------------------------------------------------------------

    def place(self) -> None:
        self.root.update_idletasks()
        left, top = self.root.winfo_vrootx(), self.root.winfo_vrooty()
        width = self.root.winfo_vrootwidth() or self.root.winfo_screenwidth()
        height = self.root.winfo_vrootheight() or self.root.winfo_screenheight()
        x, y = self.settings.x, self.settings.y
        if x is None or y is None:
            x = self.root.winfo_screenwidth() - self.px(WIDTH) - self.px(24)
            y = self.px(24)
        # A saved spot may be on a monitor that's no longer connected.
        x = min(max(x, left), left + width - self.px(WIDTH))
        y = min(max(y, top), top + height - self.px(80))
        self.root.geometry(f"+{x}+{y}")

    def come_forward(self) -> None:
        self.root.attributes("-topmost", True)
        self.root.lift()
        self.root.after(300, lambda: self.root.attributes("-topmost", self.settings.topmost))

    def apply_menu(self) -> None:
        self.settings.topmost = self.topmost.get()
        self.settings.hide_bots = self.hide_bots.get()
        self.settings.save()
        self.root.attributes("-topmost", self.settings.topmost)
        self.draw()

    def start_drag(self, event: tk.Event) -> None:
        self.press = (event.x_root, event.y_root, self.root.winfo_x(), self.root.winfo_y())
        self.dragged = False

    def drag(self, event: tk.Event) -> None:
        dx, dy = event.x_root - self.press[0], event.y_root - self.press[1]
        if self.dragged or max(abs(dx), abs(dy)) > self.px(DRAG_THRESHOLD):
            self.dragged = True
            # Kept here because winfo_x() can still report the old spot when the button is released.
            self.settings.x, self.settings.y = self.press[2] + dx, self.press[3] + dy
            self.root.geometry(f"+{self.settings.x}+{self.settings.y}")

    def end_drag(self, event: tk.Event) -> None:
        if self.dragged:
            self.settings.save()
            return
        widget = event.widget
        while isinstance(widget, tk.Misc):
            if action := getattr(widget, "on_click", None):
                action()
                return
            widget = widget.master

    def show_menu(self, event: tk.Event) -> None:
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    @staticmethod
    def open(url: str) -> None:
        if url.startswith("https://github.com/"):
            webbrowser.open(url)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="gh-widget", description="GitHub commits and open PRs on your desktop.")
    parser.add_argument("-u", "--user", default=DEFAULT_USER, help=f"GitHub username (default {DEFAULT_USER})")
    parser.add_argument("-c", "--commits", type=int, default=5, help="commits to show (default 5)")
    parser.add_argument("-p", "--prs", type=int, default=5, help="open PRs to show (default 5)")
    parser.add_argument("-m", "--minutes", type=float, default=10, help="minutes between refreshes (default 10)")
    args = parser.parse_args(argv)
    if not (1 <= args.commits <= 20 and 1 <= args.prs <= 20):
        parser.error("--commits and --prs must be between 1 and 20")
    if args.minutes < 1:
        parser.error("--minutes must be at least 1")
    return args


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    server = claim_instance()
    if server is None:
        return
    windows.enable_dpi_awareness()
    root = tk.Tk()
    widget = Widget(root, args.user, args.commits, args.prs, args.minutes)
    widget.listen_for_launches(server)
    root.mainloop()


if __name__ == "__main__":
    main()
