"""The Pre-Requirements page: what is missing, what will be installed, and the
terminal that shows it happening.

The page never installs anything on its own. Pressing Install first fills a
review panel with the exact commands; only the second press runs them, and
their output streams into the embedded terminal. Play stays disabled until
every blocking check passes.
"""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, GLib, Gtk, Pango  # noqa: E402

from . import diag, prereqs  # noqa: E402

# Vte is the GTK 4 terminal widget. It is used only to show command output and
# to let `sudo` prompt for a password in place. It is NOT a hard requirement:
# several distributions do not ship the 3.91 typelib, and requiring it made the
# whole launcher fail to import on a correctly installed system (a Bazzite user
# followed the README and could not start the launcher at all). Without Vte the
# page falls back to a plain text view and the install commands are shown for
# the user to run in their own terminal.
try:
    gi.require_version("Vte", "3.91")
    from gi.repository import Vte  # noqa: E402

    HAVE_VTE = True
except (ValueError, ImportError):
    Vte = None  # type: ignore[assignment]
    HAVE_VTE = False

# What the page tells the user when Vte is missing, so the missing output pane
# is explained rather than looking broken.
NO_VTE_NOTE = (
    "This system does not have the VTE terminal library (vte-3.91), so command "
    "output cannot be shown here. Everything else works: press 'Install packages' "
    "to see the exact commands, then run them in your own terminal."
)

# The terminal sits in a plain card, so without this the first column of
# output touches the card's edge and the last column hides under the
# scrollbar. Padding and a matching dark background are the whole fix.
TERMINAL_CSS = b"""
.nocx-prereq-terminal {
    padding: 10px 12px;
    background-color: #1e1e1e;
    color: #e6e6e6;
}
.nocx-prereq-hint {
    padding: 10px 12px;
    color: #e6e6e6;
}
"""

# The longest a check line may be before it is shortened. The terminal's text
# never re-wraps, so a line wider than the widget is clipped instead of
# broken. The real width depends on the window, so this is only the fallback
# used before the terminal has been allocated; `width` below reads the live
# column count once there is one.
LINE_WIDTH = 76

# The indentation a detail line carries before its text, so the shortened
# text has to leave room for it.
INDENT = 10


def shorten(text: str, width: int = LINE_WIDTH) -> str:
    """Cut the middle out of a long path so both ends stay readable.

    `/home/zac/.steam/steam/steamapps/common/Proton - Experimental/proton`
    becomes `/home/zac/.steam/…/Proton - Experimental/proton`.

    An ellipsis costs one column, so `width` counts it.
    """
    if len(text) <= width:
        return text
    if width <= 1:
        return "…"
    keep = width - 1
    head = keep // 2
    tail = keep - head
    return f"{text[:head]}…{text[-tail:]}"


# What the Output box shows before anything runs, so the page never looks
# dead. It is a plain label rather than terminal text: Vte places its own
# grid, and in a live window its row width and its drawn width disagreed, so
# this text came out split mid-word and shifted right. A label wraps on the
# widget's own width and cannot do that.
#
# Kept to three short lines. The box is 260px tall, and the blank lines that
# separated these paragraphs made the label 462px, so the bottom half was
# clipped. A label's height follows its text, so the text has to stay short.
TERMINAL_HINT = (
    "Nothing has run yet. Press 'Check again' to see what this machine needs.\n"
    "If something is missing, press 'Install packages'. The exact commands\n"
    "appear here for review before anything runs."
)


class PrereqPage:
    """Builds the page and owns its state. `on_ready` is called with True when
    every blocking check passes and Play may be enabled.

    `root` is the layer's directory: commands such as `bash linux/setup.sh`
    are relative to it, so they are run from there.
    """

    def __init__(self, on_ready, root: Path | None = None, install_missing=()) -> None:
        self.on_ready = on_ready
        self.root = root
        # Why the install itself is unusable, if it is. This page only checks
        # packages, so without these it reports all-green while Play is off.
        self.install_missing: tuple[str, ...] = tuple(install_missing)
        self.checks: list[prereqs.Check] = []
        self.rows: dict[str, Adw.ActionRow] = {}
        self.icons: dict[str, Gtk.Image] = {}
        self.terminal: "Vte.Terminal | None" = None
        # The plain-text stand-in used when Vte is missing. Either this or
        # `terminal` holds the output; the other stays None.
        self.fallback: Gtk.TextView | None = None
        self.fallback_buffer: Gtk.TextBuffer | None = None
        self.review: Gtk.Box | None = None
        self.review_body: Gtk.Box | None = None
        self.install_button: Gtk.Button | None = None
        self.summary: Gtk.Label | None = None
        self.hint_label: Gtk.Label | None = None
        self.armed = False
        self.running = False
        self._install_css()

    # --- build -------------------------------------------------------------

    @staticmethod
    def _install_css() -> None:
        """Load the terminal's padding/colour once per display.

        Adding the same provider on every page build would stack duplicate
        rules, so a display that has already been styled is left alone.
        """
        display = Gdk.Display.get_default()
        if display is None:
            return
        if getattr(PrereqPage, "_css_display", None) is display:
            return
        provider = Gtk.CssProvider()
        provider.load_from_data(TERMINAL_CSS)
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        PrereqPage._css_display = display

    def build(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()

        status = Adw.PreferencesGroup()
        status.set_title("What this machine needs")
        status.set_description(
            "The game needs these before it can start. Nothing is installed until you "
            "review the commands and press Install."
        )
        page.add(status)

        for check in prereqs.run_all():
            row = Adw.ActionRow()
            row.set_title(check.title)
            # The title must never wrap: a long path in the suffix used to
            # squeeze it to one letter per line.
            row.set_title_lines(1)
            row.set_subtitle(check.why)
            row.set_subtitle_lines(0)
            icon = Gtk.Image()
            icon.set_pixel_size(20)
            if not check.passed:
                icon.add_css_class("warning")
            row.add_prefix(icon)
            if check.detail:
                # The detail goes in the subtitle rather than a suffix label,
                # so it gets the row's full width and its own ellipsis.
                row.set_subtitle(f"{check.why}\n{check.detail}")
            status.add(row)
            self.rows[check.key] = row
            # `row.get_first_child()` is the row's own Box, not the prefix,
            # so the icon is kept here to be reachable on refresh.
            self.icons[check.key] = icon

        self.summary = Gtk.Label(xalign=0.0)
        self.summary.set_wrap(True)
        self.summary.add_css_class("dim-label")
        status.add(self.summary)

        buttons = Adw.PreferencesGroup()
        buttons.set_title("Actions")
        page.add(buttons)

        row = Adw.ActionRow()
        row.set_title("Check again")
        row.set_subtitle("Re-read this machine. Safe to press at any time.")
        again = Gtk.Button(label="Check again")
        again.set_valign(Gtk.Align.CENTER)
        again.connect("clicked", self.on_check)
        row.add_suffix(again)
        buttons.add(row)

        row = Adw.ActionRow()
        row.set_title("Install packages")
        if HAVE_VTE:
            row.set_subtitle("Shows the exact commands first. Press twice to run them.")
        else:
            # No terminal to run them in, so the button only ever shows the
            # commands. Saying "press twice to run them" would be false.
            row.set_subtitle("Shows the exact commands to run in your own terminal.")
        self.install_button = Gtk.Button(label="Install packages")
        self.install_button.set_valign(Gtk.Align.CENTER)
        self.install_button.add_css_class("suggested-action")
        self.install_button.connect("clicked", self.on_install)
        row.add_suffix(self.install_button)
        buttons.add(row)

        # The review panel: hidden until Install is pressed once.
        self.review = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.review.set_margin_top(8)
        self.review.set_visible(False)
        review_group = Adw.PreferencesGroup()
        review_group.set_title("Review before running")
        if HAVE_VTE:
            review_group.set_description("These commands will run in the terminal below.")
        else:
            review_group.set_description("Run these in your own terminal, then press 'Check again'.")
        review_group.add(self.review)
        page.add(review_group)
        self.review_body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.review.append(self.review_body)

        terminal_group = Adw.PreferencesGroup()
        terminal_group.set_title("Output")
        if HAVE_VTE:
            terminal_group.set_description("What the commands print, as they run.")
        else:
            terminal_group.set_description(NO_VTE_NOTE)
        page.add(terminal_group)

        if HAVE_VTE:
            self.terminal = Vte.Terminal()
            self.terminal.set_scrollback_lines(5000)
            # An explicit monospace size: `set_font(None)` leaves a proportional
            # ~14.7px font, which made command output wrap unevenly.
            self.terminal.set_font(Pango.FontDescription("monospace 11"))
            self.terminal.set_input_enabled(False)
            self.terminal.set_cursor_blink_mode(Vte.CursorBlinkMode.OFF)
            self.terminal.set_hexpand(True)
            self.terminal.set_vexpand(True)
            # Re-wrapping stays ON. Turning it off looks tidier while the window
            # keeps one size, but every line then keeps the wrap point it was fed
            # at, so a resize leaves a mix of differently broken lines. With it
            # on, all of the output reflows to the current width together.
            # The dark background comes from the CSS class; the padding is left to
            # the stylesheet too, so the two do not stack into double spacing.
            self.terminal.add_css_class("nocx-prereq-terminal")
            output = self.terminal
        else:
            # A read-only monospace text view: the same dark card, no terminal
            # emulation and no in-place `sudo` prompt. It keeps the page usable
            # so the checks and the review panel still work.
            self.fallback = Gtk.TextView()
            self.fallback.set_editable(False)
            self.fallback.set_cursor_visible(False)
            self.fallback.set_monospace(True)
            self.fallback.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            self.fallback.set_hexpand(True)
            self.fallback.set_vexpand(True)
            self.fallback.add_css_class("nocx-prereq-terminal")
            self.fallback_buffer = self.fallback.get_buffer()
            output = self.fallback

        scroller = Gtk.ScrolledWindow()
        scroller.set_child(output)
        # No horizontal scrollbar: nothing can exceed the width now, and a
        # permanent bar on the right is what made the output look uneven.
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_size_request(-1, 260)
        scroller.set_propagate_natural_height(True)
        scroller.add_css_class("card")

        # The idle hint sits over the terminal and is hidden the moment real
        # output arrives, so the two are never on screen together.
        self.hint_label = Gtk.Label(label=TERMINAL_HINT)
        self.hint_label.set_xalign(0.0)
        self.hint_label.set_yalign(0.0)
        self.hint_label.set_wrap(True)
        self.hint_label.set_selectable(False)
        self.hint_label.add_css_class("nocx-prereq-hint")
        # Top-aligned, not filled: an overlay stretches a FILL child to its own
        # height, which made this 74px label claim 409px and push the page
        # around. START keeps it at the height its text actually needs.
        self.hint_label.set_valign(Gtk.Align.START)
        self.hint_label.set_halign(Gtk.Align.FILL)

        overlay = Gtk.Overlay()
        overlay.set_child(scroller)
        overlay.add_overlay(self.hint_label)
        terminal_group.add(overlay)

        self.refresh()
        return page

    # --- terminal ----------------------------------------------------------

    def hide_hint(self) -> None:
        """Clear the idle hint. Called as soon as anything is written."""
        if self.hint_label is not None:
            self.hint_label.set_visible(False)

    def width(self) -> int:
        """How many columns a detail line may use.

        Read from the terminal once it has been allocated, minus the indent
        the line is written with, so a path is shortened to fit the window
        instead of being clipped by it. The text-view fallback has no column
        grid, so it keeps the fixed fallback width.
        """
        if self.terminal is None:
            return LINE_WIDTH - INDENT
        columns = self.terminal.get_column_count()
        if columns <= INDENT + 8:
            return LINE_WIDTH - INDENT
        return columns - INDENT

    def write(self, text: str) -> None:
        # Real output replaces the idle hint, so the two never overlap.
        self.hide_hint()
        if self.terminal is not None:
            self.terminal.feed(text.encode("utf-8"))
            return
        if self.fallback_buffer is not None:
            self.fallback_buffer.insert(self.fallback_buffer.get_end_iter(), text)

    def run_in_terminal(self, command: str, on_done) -> None:
        """Run `command` through the shell so `sudo` can prompt in the
        terminal. Output goes to the terminal as it is produced.

        `spawn_async`'s callback receives (terminal, pid, error, status,
        user_data); the exit status is the fourth argument. A failure to
        start arrives as `error`, and a command that could not be started
        must not be reported as having run.

        Without Vte there is no terminal to prompt in, so the command is not
        run here: it is written out for the user to run themselves. Reporting
        success would be a lie, so `on_done` gets a non-zero status.
        """
        if self.terminal is None:
            self.write(
                f"\nThis system has no VTE terminal, so this was not run here:\n"
                f"    $ {command}\n"
                "Run it in your own terminal, then press 'Check again'.\n"
            )
            on_done(1)
            return
        argv = ["/bin/sh", "-lc", command]
        envv = [f"{k}={v}" for k, v in _clean_env().items()]
        self.terminal.set_input_enabled(True)

        def finished(_terminal, _pid, error, status, _data) -> None:
            if error is not None:
                self.write(f"\n[could not start: {error.message}]\n")
                self.terminal.set_input_enabled(False)
                on_done(127)
                return
            self.terminal.set_input_enabled(False)
            # Vte reports the raw wait status; a signal is a failure either way.
            on_done(status)

        try:
            self.terminal.spawn_async(
                Vte.PtyFlags.DEFAULT,
                str(self.root) if self.root else None,
                argv,
                envv,
                GLib.SpawnFlags.DO_NOT_REAP_CHILD,
                None,
                -1,
                None,
                finished,
                None,
            )
        except (GLib.Error, TypeError) as error:
            self.write(f"\n[could not start: {error}]\n")
            self.terminal.set_input_enabled(False)
            on_done(127)

    # --- state -------------------------------------------------------------

    def refresh(self) -> None:
        self.checks = prereqs.run_all()
        # Written before the gate is evaluated, so the log shows the checks
        # that produced the decision rather than the decision alone.
        diag.record_checks(self.checks)
        for check in self.checks:
            row = self.rows.get(check.key)
            if row is not None:
                row.set_subtitle(self.row_subtitle(check))
        self.update_icons()
        self.update_summary()
        self.on_ready(not prereqs.blocking(self.checks))

    @staticmethod
    def row_subtitle(check: prereqs.Check) -> str:
        """The reason, then the path/detail on its own line."""
        return f"{check.why}\n{check.detail}" if check.detail else check.why

    def update_icons(self) -> None:
        for check in self.checks:
            icon = self.icons.get(check.key)
            if icon is None:
                continue
            icon.set_from_icon_name("emblem-ok-symbolic" if check.passed else "dialog-warning-symbolic")
            if check.passed:
                icon.remove_css_class("warning")
            else:
                icon.add_css_class("warning")

    def update_summary(self) -> None:
        if self.summary is None:
            return
        blocking = prereqs.blocking(self.checks)
        if not blocking:
            optional = [c.title for c in self.checks if not c.blocks_play and not c.passed]
            text = "Everything the game needs is present."
            if optional:
                text += f" Optional, not installed: {', '.join(optional)}."
            self.summary.set_text(text)
            if self.install_button:
                self.install_button.set_sensitive(False)
                self.install_button.set_label("Nothing to install")
            return
        names = ", ".join(c.title for c in blocking)
        self.summary.set_text(f"Missing: {names}. The game cannot start until these are fixed.")
        if self.install_button and not self.running:
            # Install can only run what it can build a command for. When the
            # missing items are all manual steps the button would open a
            # review panel with nothing to run, so say so instead of implying
            # a fix is one press away.
            runnable = prereqs.install_plan(self.checks)
            self.install_button.set_sensitive(True)
            self.install_button.set_label("Install packages" if runnable else "See what to do")

    # --- actions -----------------------------------------------------------

    def on_check(self, _button: Gtk.Button) -> None:
        self.armed = False
        if self.review:
            self.review.set_visible(False)
        if self.install_button:
            self.install_button.set_label("Install packages")
        self.write("\n--- checking this machine ---\n")
        self.refresh()
        width = self.width()
        for check in self.checks:
            mark = "ok  " if check.passed else "MISS"
            # The header is `  [ok  ] ` plus the title, which on a narrow
            # window can leave no room for the reason. The title is what
            # identifies the row, so the reason gives way first.
            head = f"  [{mark}] {check.title}: "
            room = max(width + INDENT - len(head), 8)
            self.write(f"{head}{shorten(check.why, room)}\n")
            if check.detail:
                self.write(f"          {shorten(check.detail, width)}\n")
            if not check.passed and check.manual:
                self.write(f"          to do by hand: {shorten(check.manual, width)}\n")
        blocking = prereqs.blocking(self.checks)
        if blocking:
            self.write(f"\n{len(blocking)} requirement(s) still missing.\n")
        elif self.install_missing:
            # Every package is present but Play is still off, because the
            # layer or the game was not found. Saying "Play is enabled" here
            # is what made this undiagnosable.
            self.write("\nAll packages are present, but Play is still disabled:\n")
            for item in self.install_missing:
                self.write(f"  - {item}\n")
        else:
            self.write("\nAll requirements are met. Play is enabled.\n")

    def on_install(self, _button: Gtk.Button) -> None:
        if self.running:
            return
        if not self.armed:
            self.show_review()
            return
        self.run_plan()

    def show_review(self) -> None:
        if self.review is None or self.review_body is None or self.install_button is None:
            return
        while self.review_body.get_first_child():
            self.review_body.remove(self.review_body.get_first_child())

        plan = prereqs.install_plan(self.checks)
        manual = [c for c in self.checks if not c.passed and not c.fix and c.manual]

        if not plan and not manual:
            self.write("\nNothing to install automatically. See the manual steps above.\n")
            return

        for what, command, sudo in plan:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            title = Gtk.Label(label=what, xalign=0.0)
            title.add_css_class("heading")
            box.append(title)
            code = Gtk.Label(label=command, xalign=0.0)
            code.set_selectable(True)
            code.set_wrap(True)
            code.add_css_class("monospace")
            box.append(code)
            if sudo:
                note = Gtk.Label(label="Needs your password (sudo).", xalign=0.0)
                note.add_css_class("dim-label")
                box.append(note)
            self.review_body.append(box)

        for check in manual:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            title = Gtk.Label(label=f"{check.title} — do this by hand", xalign=0.0)
            title.add_css_class("heading")
            box.append(title)
            text = Gtk.Label(label=check.manual or "", xalign=0.0)
            text.set_wrap(True)
            box.append(text)
            self.review_body.append(box)

        self.review.set_visible(True)
        if HAVE_VTE:
            self.armed = True
            self.install_button.set_label("Run these commands")
            self.install_button.add_css_class("destructive-action")
        else:
            # Never armed: there is nothing to run them in. The button keeps
            # its label so a second press just re-shows this panel.
            self.armed = False
            self.install_button.set_label("Install packages")
        self.write("\n--- review ---\n")
        for what, command, sudo in plan:
            self.write(f"  {what}\n    $ {command}\n")
        for check in manual:
            self.write(f"  {check.title}: {check.manual}\n")
        if HAVE_VTE:
            self.write("\nPress 'Run these commands' to run them, or 'Check again' to cancel.\n")
        else:
            self.write("\nRun these in your own terminal, then press 'Check again'.\n")

    def run_plan(self) -> None:
        plan = prereqs.install_plan(self.checks)
        if not plan:
            self.write("\nNothing to run.\n")
            return
        self.running = True
        if self.install_button:
            self.install_button.set_sensitive(False)
            self.install_button.set_label("Running...")
        if self.review:
            self.review.set_visible(False)
        self.armed = False
        self.write("\n--- running ---\n")

        steps = [command for _what, command, _sudo in plan]

        def next_step(index: int) -> None:
            if index >= len(steps):
                self.running = False
                self.write("\n--- finished ---\n")
                if self.install_button:
                    self.install_button.remove_css_class("destructive-action")
                self.on_check(None)
                return
            command = steps[index]
            self.write(f"\n$ {command}\n")

            def done(status: int) -> None:
                GLib.idle_add(self.after_step, index, status, next_step)

            self.run_in_terminal(command, done)

        next_step(0)

    def after_step(self, index: int, status: int, next_step) -> bool:
        self.write(f"[exit {status}]\n")
        if status != 0:
            self.write("This step did not finish cleanly. Fix it and press 'Check again'.\n")
            # A failed step means the rest of the plan is guesswork: a package
            # list refresh that failed would make the install step install
            # from a stale index.
            self.write("Stopped here; the steps after this one were not run.\n")
            self.running = False
            if self.install_button:
                self.install_button.set_sensitive(True)
                self.install_button.set_label("Install packages")
                self.install_button.remove_css_class("destructive-action")
            self.on_check(None)
            return False
        next_step(index + 1)
        return False


def _clean_env() -> dict[str, str]:
    """The terminal needs a real environment: Vte passes it as a list, and a
    variable without a value would be dropped."""
    import os

    return {k: v for k, v in os.environ.items() if v is not None}
