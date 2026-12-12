"""The Progress page: the 100% checklist as tiles, the achievements under it.

Everything shown comes from `progress.read`, which only reads the saves. They
are read again, off the UI thread, each time the page is opened, so a save
made since the last look is in it.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk, Pango  # noqa: E402

from . import progress  # noqa: E402

ICONS = Path(__file__).resolve().parent / "icons"

# 36 tiles: four full rows in the default window, fewer per row when narrow.
TILES_PER_ROW = 9


# The badge's colour by gamerscore: the more an achievement gives, the warmer.
def _points_class(points: int) -> str:
    if points >= 40:
        return "points-high"
    return "points-mid" if points >= 20 else "points-low"


def _icon(name: str, size: int) -> Gtk.Image:
    image = Gtk.Image.new_from_file(str(ICONS / f"{name}.svg"))
    image.set_pixel_size(size)
    return image


def _label(text: str, *classes: str) -> Gtk.Label:
    label = Gtk.Label(label=text, xalign=0.0)
    for name in classes:
        label.add_css_class(name)
    return label


def _bar(share: float | None) -> Gtk.ProgressBar:
    bar = Gtk.ProgressBar()
    bar.set_fraction(min(max((share or 0.0) / 100, 0.0), 1.0))
    return bar


class ProgressPage:
    """Builds the page and owns its state. `title_id` is asked for on every
    read, because the game folder can be chosen while the window is open."""

    def __init__(self, data_dir: Path, title_id: Callable[[], str | None]) -> None:
        self.data_dir = data_dir
        self.title_id = title_id
        self.report: progress.Report | None = None
        self.shown: tuple[str | None, progress.Report] | None = None
        self.reading = False
        # The checklist line the card describes; None is the total.
        self.chosen: progress.Goal | None = None

    def build(self) -> Gtk.Widget:
        self.empty = Adw.StatusPage(icon_name="starred-symbolic", title="Reading your saves")

        self.tiles = Gtk.FlowBox()
        self.tiles.add_css_class("goal-tiles")
        self.tiles.set_homogeneous(True)
        self.tiles.set_min_children_per_line(3)
        self.tiles.set_max_children_per_line(TILES_PER_ROW)
        self.tiles.set_row_spacing(8)
        self.tiles.set_column_spacing(8)
        self.tiles.set_selection_mode(Gtk.SelectionMode.BROWSE)
        self.tiles.connect("selected-children-changed", self._on_tile_chosen)

        self.source = _label("", "dim-label")
        self.source.set_wrap(True)
        self.achievements = Adw.PreferencesGroup()
        self.achievements.set_title("Achievements")
        self.achievement_rows: list[Gtk.Widget] = []

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        column.add_css_class("progress-page")
        column.append(_label("Road to 100%", "heading"))
        column.append(self.source)
        column.append(self.tiles)
        column.append(self._goal_card())
        column.append(self.achievements)

        clamp = Adw.Clamp(maximum_size=1100, tightening_threshold=900)
        clamp.set_child(column)
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(clamp)

        self.stack = Gtk.Stack()
        self.stack.add_named(self.empty, "empty")
        self.stack.add_named(scroller, "progress")
        self.stack.connect("map", lambda _stack: self.refresh())
        return self.stack

    # --- reading -----------------------------------------------------------

    def refresh(self) -> None:
        if self.reading:
            return
        self.reading = True
        title_id = self.title_id()

        def work() -> None:
            report = progress.read(self.data_dir, title_id)
            GLib.idle_add(self._show, report, title_id)

        threading.Thread(target=work, daemon=True).start()

    def _show(self, report: progress.Report, title_id: str | None) -> bool:
        self.reading = False
        if (title_id, report) == self.shown:
            return False
        self.shown = (title_id, report)
        self.report = report
        save = report.newest
        if save is None:
            self._show_empty(report, title_id)
            return False

        when = datetime.fromtimestamp(save.when)
        text = f"From your newest save, {save.name}, {when:%Y-%m-%d %H:%M}."
        if report.problems:
            text += f" {len(report.problems)} could not be read: {'; '.join(report.problems)}."
        self.source.set_text(text)
        self._fill_tiles(save)
        self._fill_achievements(report, save)
        self.stack.set_visible_child_name("progress")
        return False

    def _show_empty(self, report: progress.Report, title_id: str | None) -> None:
        if not title_id:
            title, text = "Game not found", "Pick the game folder first: its save location is not known yet."
        elif report.problems:
            title, text = "Your saves could not be read", "\n".join(report.problems)
        else:
            title, text = "No story save yet", "Your progress shows here once the game has saved."
        self.empty.set_title(title)
        self.empty.set_description(GLib.markup_escape_text(text))
        self.stack.set_visible_child_name("empty")

    # --- the checklist -----------------------------------------------------

    def _fill_tiles(self, save: progress.Save) -> None:
        chosen = self.chosen
        self.tiles.remove_all()
        self._add_tile(None, "total", "Total", save.shares.get(0), chosen)
        for goal in progress.CHECKLIST:
            self._add_tile(goal, goal.icon, goal.label, save.shares.get(goal.row), chosen)

    def _add_tile(
        self,
        goal: progress.Goal | None,
        icon: str,
        label: str,
        share: float | None,
        chosen: progress.Goal | None,
    ) -> None:
        tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        tile.add_css_class("goal-tile")
        if share is not None and share >= 100:
            tile.add_css_class("goal-done")
        elif not share:
            tile.add_css_class("goal-untouched")
        tile.append(_icon(icon, 26))
        count = _label(self._count(goal, share, short=True), "goal-count")
        count.set_xalign(0.5)
        tile.append(count)
        name = _label(label, "goal-label")
        name.set_xalign(0.5)
        # Takes the tile's width instead of widening every tile to the longest.
        name.set_max_width_chars(1)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        tile.append(name)
        tile.append(_bar(share))

        child = Gtk.FlowBoxChild()
        child.goal = goal
        child.set_child(tile)
        full = goal.name if goal else "Total"
        child.update_property(
            [Gtk.AccessibleProperty.LABEL], [f"{full}: {self._count(goal, share, short=False)}"]
        )
        self.tiles.append(child)
        if goal is chosen:
            self.tiles.select_child(child)

    @staticmethod
    def _count(goal: progress.Goal | None, share: float | None, *, short: bool) -> str:
        if goal is not None:
            return progress.goal_count(goal, share, short=short)
        return "?" if share is None else progress.percent(share)

    def _goal_card(self) -> Gtk.Widget:
        """What the chosen tile is, in the same card Prepare uses."""
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.add_css_class("prepare-card")
        cells = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=24)
        self.goal_cells: dict[str, Gtk.Label] = {}
        for key, caption in (("name", "Goal"), ("count", "Done"), ("worth", "Worth"), ("earned", "Earned")):
            cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=key == "name")
            cell.append(_label(caption.upper(), "cell-caption"))
            value = _label("", "cell-value")
            if key == "name":
                value.set_ellipsize(Pango.EllipsizeMode.END)
            cell.append(value)
            cells.append(cell)
            self.goal_cells[key] = value
        card.append(cells)
        self.goal_bar = Gtk.ProgressBar()
        card.append(self.goal_bar)
        return card

    def _on_tile_chosen(self, tiles: Gtk.FlowBox) -> None:
        chosen = tiles.get_selected_children()
        if not chosen or self.report is None or self.report.newest is None:
            return
        goal = self.chosen = chosen[0].goal
        share = self.report.newest.shares.get(goal.row if goal else 0)
        worth = goal.worth if goal else 100
        self.goal_cells["name"].set_text(goal.name if goal else "The whole game")
        self.goal_cells["count"].set_text(self._count(goal, share, short=False))
        self.goal_cells["worth"].set_text(f"{worth}%")
        self.goal_cells["earned"].set_text("?" if share is None else progress.percent(worth * share / 100))
        self.goal_bar.set_fraction(min((share or 0.0) / 100, 1.0))

    # --- the achievements --------------------------------------------------

    def _fill_achievements(self, report: progress.Report, save: progress.Save) -> None:
        for row in self.achievement_rows:
            self.achievements.remove(row)
        done = sorted(report.unlocked, key=lambda index: (-report.unlocked[index], index))
        locked = [index for index in range(len(progress.ACHIEVEMENTS)) if index not in report.unlocked]
        points = sum(progress.ACHIEVEMENTS[index].points for index in done)
        self.achievements.set_description(f"{len(done)} of {len(progress.ACHIEVEMENTS)} · {points} of 1000 G")
        self.achievement_rows = [
            self._achievement_row(index, save, report.unlocked.get(index)) for index in done + locked
        ]
        for row in self.achievement_rows:
            self.achievements.add(row)

    def _achievement_row(self, index: int, save: progress.Save, when: int | None) -> Adw.ActionRow:
        item = progress.ACHIEVEMENTS[index]
        secret = item.hidden and when is None

        row = Adw.ActionRow()
        row.set_use_markup(False)
        row.set_title("Hidden achievement" if secret else item.title)
        row.set_subtitle("Its details show once you unlock it." if secret else item.text)
        row.set_subtitle_lines(0)
        badge = Gtk.Box(css_classes=["achievement-badge", _points_class(item.points)])
        badge.set_valign(Gtk.Align.CENTER)
        badge.append(_icon("locked" if secret else "trophy", 24))
        row.add_prefix(badge)
        if when is None:
            row.add_css_class("achievement-locked")
            # A hidden one's count would say what it asks for.
            state = "" if secret else progress.achievement_count(index, save)
        else:
            # The save that has it, not the moment: the title stores no date.
            state = f"{datetime.fromtimestamp(when):%Y-%m-%d}"
        if state:
            chip = _label(state, "chip")
            if when is not None:
                chip.add_css_class("chip-ok")
            chip.set_valign(Gtk.Align.CENTER)
            row.add_suffix(chip)
        points = _label(f"{item.points} G", "dim-label", "achievement-points")
        points.set_xalign(1.0)
        row.add_suffix(points)
        return row
