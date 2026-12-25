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
from collections.abc import Callable
from datetime import datetime, timezone
from tkinter import font as tkfont

from PIL import Image, ImageTk

from gh_desk_widget import art, windows
from gh_desk_widget.github import GitHubError, PullRequest, Snapshot, ago, fetch
from gh_desk_widget.settings import Settings

DEFAULT_USER = "jimjamscott22"

# The look of the Claude Changelog widget
GROUND = "#FFFFFF"
HOVER = "#F6F3F1"
PEACH = "#FCE8DF"
PEACH_HOVER = "#FADFD3"
TERRA = "#B04427"
INK = "#12131A"
GRAY = "#5F6575"
FAINT = "#B9BCC4"
PILL = "#D9D9D9"
PILL_HOVER = "#CCCCCC"

# Sizes at 100% display scaling
WIDTH = 360
EDGE = 12
CARD = 112
BAR = 40
ROW = 42
FOOTER = 30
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


def shorten(text: str, measure: Callable[[str], int], room: int) -> str:
    if measure(text) <= room:
        return text
    while text and measure(text + "\u2026") > room:
        text = text[:-1]
    return text.rstrip() + "\u2026"


def wrap(text: str, measure: Callable[[str], int], room: int, lines: int) -> str:
    """Break the text into at most this many lines, with an ellipsis if it doesn't fit."""
    done: list[str] = []
    words = text.split()
    while words and len(done) < lines - 1:
        count = 1
        while count < len(words) and measure(" ".join(words[: count + 1])) <= room:
            count += 1
        done.append(shorten(" ".join(words[:count]), measure, room))
        words = words[count:]
    if words:
        done.append(shorten(" ".join(words), measure, room))
    return "\n".join(done)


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

        self.regions: list[tuple[str, tuple[int, int, int, int], Callable[[], None]]] = []
        self.hover = ""
        self.images: dict[tuple, ImageTk.PhotoImage] = {}
        self.layer = windows.DesktopLayer(root)

        self.scale = root.winfo_fpixels("1i") / 96
        semibold = "Segoe UI Semibold" in tkfont.families(root)
        self.brand_font = self.font(15, family="Segoe UI", weight="bold")
        self.lead_font = self.font(17, family="Segoe UI", weight="bold")
        self.row_font = self.font(14, family="Segoe UI Semibold") if semibold else self.font(14, weight="bold")
        self.small_bold = self.font(13, family="Segoe UI", weight="bold")
        self.small_font = self.font(13, family="Segoe UI")

        root.title("GitHub widget")
        root.configure(bg=GROUND)
        root.overrideredirect(True)
        root.attributes("-topmost", self.settings.topmost)
        self.canvas = tk.Canvas(root, width=self.px(WIDTH), bg=GROUND, highlightthickness=0)
        self.canvas.pack()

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

        self.canvas.bind("<ButtonPress-1>", self.start_drag)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.end_drag)
        self.canvas.bind("<Button-3>", self.show_menu)
        self.canvas.bind("<Motion>", lambda event: self.set_hover(self.region_at(event.x, event.y)))
        self.canvas.bind("<Leave>", lambda _event: self.set_hover(""))
        root.bind("<F5>", lambda _event: self.refresh())

        self.draw()
        self.place()
        windows.round_corners(root)
        self.refresh()
        self.poll_events()
        root.after(REDRAW_MS, self.redraw_tick)

    def px(self, size: float) -> int:
        return round(size * self.scale)

    def font(self, size: int, **options: str) -> tkfont.Font:
        return tkfont.Font(root=self.root, size=-self.px(size), **options)  # negative means pixels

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
        if not self.settings.topmost:
            self.layer.update()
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

    def image(self, draw: Callable[..., Image.Image], *args: object) -> ImageTk.PhotoImage:
        key = (draw.__name__, *args)
        if key not in self.images:
            self.images[key] = ImageTk.PhotoImage(draw(*args), master=self.root)
        return self.images[key]

    def draw(self) -> None:
        self.canvas.delete("all")
        self.regions = []
        now = datetime.now(timezone.utc)
        self.draw_card(now)
        y = EDGE + CARD
        if self.snapshot:
            y = self.draw_commits(self.snapshot, y, now)
            y = self.draw_prs(self.snapshot, y, now)
            y = self.draw_footer(self.snapshot, y, now)
        else:
            y += EDGE
        self.canvas.configure(height=self.px(y))

    def draw_card(self, now: datetime) -> None:
        """The newest commit, or how the first fetch is going."""
        commit = self.snapshot.commits[0] if self.snapshot and self.snapshot.commits else None
        url = commit.url if commit else f"https://github.com/{self.user}"
        x, y, width, height = self.px(EDGE), self.px(EDGE), self.px(WIDTH - 2 * EDGE), self.px(CARD)
        color = PEACH_HOVER if self.hover == "card" else PEACH
        self.canvas.create_image(x, y, image=self.image(art.rounded, width, height, self.px(14), color), anchor="nw")
        self.regions.append(("card", (x, y, x + width, y + height), lambda: self.open(url)))

        pad, middle, mark = self.px(12), y + self.px(20), self.px(18)
        self.canvas.create_image(x + pad, middle, image=self.image(art.commit, mark, TERRA), anchor="w")
        self.text(x + pad + mark + self.px(6), middle, "Latest commit", self.brand_font, TERRA, "w")
        room = width - 2 * pad
        if commit:
            self.text(x + width - pad, middle, ago(commit.at, now), self.brand_font, GRAY, "e")
            title = commit.message
            detail = shorten(f"{commit.repo}  {commit.sha}", self.small_font.measure, room)
            self.text(x + pad, y + height - self.px(8), detail, self.small_font, GRAY, "sw")
        elif self.snapshot:
            title = "No commits found"
        else:
            title = self.error or "Getting your commits and PRs\u2026"
        self.text(x + pad, y + self.px(33), wrap(title, self.lead_font.measure, room, 2), self.lead_font, INK, "nw")

    def draw_commits(self, snapshot: Snapshot, y: int, now: datetime) -> int:
        middle = self.px(y + BAR / 2)
        self.text(self.px(EDGE + 2), middle, "Earlier commits", self.brand_font, TERRA, "w")
        size, center = self.px(30), self.px(WIDTH - EDGE - 15)
        if self.hover == "refresh":
            self.canvas.create_image(center, middle, image=self.image(art.rounded, size, size, self.px(8), HOVER))
        arrow = self.image(art.refresh, self.px(20), FAINT if self.loading else GRAY)
        self.canvas.create_image(center, middle, image=arrow)
        half = size // 2
        self.regions.append(("refresh", (center - half, middle - half, center + half, middle + half), self.refresh))
        y += BAR
        for commit in snapshot.commits[1:]:
            self.draw_row(y, commit.message, ago(commit.at, now), f"{commit.repo}  {commit.sha}", TERRA, commit.url)
            y += ROW
        return y

    def draw_prs(self, snapshot: Snapshot, y: int, now: datetime) -> int:
        prs, total = self.shown_prs(snapshot)
        middle = self.px(y + BAR / 2)
        heading = f"{total} open PR{'' if total == 1 else 's'}" if total else "No open PRs"
        self.text(self.px(EDGE + 2), middle, heading, self.brand_font, TERRA, "w")

        width, height = self.px(116), self.px(30)
        left, top = self.px(WIDTH - EDGE) - width, middle - height // 2
        color = PILL_HOVER if self.hover == "filter" else PILL
        pill = self.image(art.rounded, width, height, height // 2, color)
        self.canvas.create_image(left, top, image=pill, anchor="nw")
        label = "No bots" if self.settings.hide_bots else "All PRs"
        self.text(left + width // 2, middle, label, self.brand_font, INK, "center")
        self.regions.append(("filter", (left, top, left + width, top + height), self.toggle_bots))
        y += BAR
        for pr in prs[: self.pr_rows]:
            detail = f"{'Draft  ' if pr.draft else ''}{pr.repo} #{pr.number}  {pr.author}"
            self.draw_row(y, pr.title, ago(pr.updated, now), detail, FAINT if pr.draft else TERRA, pr.url)
            y += ROW
        return y

    def shown_prs(self, snapshot: Snapshot) -> tuple[list[PullRequest], int]:
        """The PRs that pass the filter, and how many of those exist on GitHub."""
        if not self.settings.hide_bots:
            return snapshot.prs, snapshot.pr_total
        people = [pr for pr in snapshot.prs if not pr.is_bot]
        return people, snapshot.pr_total - (len(snapshot.prs) - len(people))

    def draw_footer(self, snapshot: Snapshot, y: int, now: datetime) -> int:
        middle, right = self.px(y + FOOTER / 2), self.px(WIDTH - EDGE)
        prs, total = self.shown_prs(snapshot)
        hidden = total - min(len(prs), self.pr_rows)
        if hidden > 0 and not self.error:
            text = f"+{hidden} more"
            width = self.small_bold.measure(text)
            self.text(right, middle, text, self.small_bold, TERRA, "e")
            query = urllib.parse.urlencode({"q": f"is:open is:pr archived:false user:{self.user} sort:updated-desc"})
            box = (right - width - self.px(4), self.px(y), right, self.px(y + FOOTER))
            self.regions.append(("more", box, lambda: self.open(f"https://github.com/pulls?{query}")))
        if self.loading:
            text, color = "Updating\u2026", GRAY
        elif self.error:
            text, color = self.error, TERRA
        else:
            text, color = f"Updated {ago(snapshot.fetched, now)}", GRAY
            if not snapshot.signed_in:
                text += "  \u00b7  public repos only"
        self.text(self.px(EDGE + 2), middle, text, self.small_font, color, "w")
        return y + FOOTER

    def draw_row(self, y: int, title: str, when: str, detail: str, dot_color: str, url: str) -> None:
        top, left, width, height = self.px(y), self.px(EDGE // 2), self.px(WIDTH - EDGE), self.px(ROW)
        name = f"row {url}"
        if self.hover == name:
            back = self.image(art.rounded, width, height, self.px(8), HOVER)
            self.canvas.create_image(left, top, image=back, anchor="nw")
        self.regions.append((name, (left, top, left + width, top + height), lambda: self.open(url)))

        x, right = self.px(EDGE + 14), self.px(WIDTH - EDGE)
        line = self.row_font.metrics("linespace")
        self.canvas.create_image(self.px(EDGE + 4), top + self.px(2) + line // 2 + 1,
                                 image=self.image(art.dot, self.px(5), dot_color))
        self.text(x, top + self.px(2), shorten(title, self.row_font.measure, right - x), self.row_font, INK, "nw")
        below = top + self.px(2) + line
        self.text(x, below, when, self.small_bold, GRAY, "nw")
        x += self.small_bold.measure(when) + self.px(8)
        self.text(x, below, shorten(detail, self.small_font.measure, right - x), self.small_font, GRAY, "nw")

    def text(self, x: int, y: int, text: str, font: tkfont.Font, color: str, anchor: str) -> None:
        self.canvas.create_text(x, y, text=text, font=font, fill=color, anchor=anchor)

    # Window -------------------------------------------------------------

    def place(self) -> None:
        self.root.update_idletasks()
        left, top = self.root.winfo_vrootx(), self.root.winfo_vrooty()
        width = self.root.winfo_vrootwidth() or self.root.winfo_screenwidth()
        height = self.root.winfo_vrootheight() or self.root.winfo_screenheight()
        x, y = self.settings.x, self.settings.y
        if x is None or y is None:
            # Leaves the corner free for the Claude Changelog widget, which is just as wide.
            x = self.root.winfo_screenwidth() - self.px(2 * WIDTH + 24 + 16)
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
        self.layer.reset()
        self.draw()

    def toggle_bots(self) -> None:
        self.hide_bots.set(not self.hide_bots.get())
        self.apply_menu()

    def region_at(self, x: int, y: int) -> str:
        for name, (left, top, right, bottom), _action in self.regions:
            if left <= x < right and top <= y < bottom:
                return name
        return ""

    def set_hover(self, name: str) -> None:
        if name != self.hover:
            self.hover = name
            self.canvas.configure(cursor="hand2" if name else "")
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
        name = self.region_at(event.x, event.y)
        for region, _box, action in self.regions:
            if region == name:
                action()
                return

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
