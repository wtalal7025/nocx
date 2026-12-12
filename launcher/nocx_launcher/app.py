"""The pre-launch settings window.

A user who came from Windows expects a window before the game starts, not a
config file to edit. This is that window: pick a profile, adjust what you
care about, press Play.

It is separate from the in-game F10 menu on purpose. The F10 menu changes
things while the title runs; this window decides how the title starts. The
two write the same two files, so a change made here is what F10 shows.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import diag, prepare, profiles, running, saves, sixm, systeminfo  # noqa: E402
from .config import EnvFile, IniFile  # noqa: E402
from .prereq_page import PrereqPage  # noqa: E402
from .progress_page import ProgressPage  # noqa: E402

APP_ID = "dev.nocx.Launcher"


class Launcher(Adw.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID,
            # One instance: a second launch is forwarded to the running one,
            # which then raises its existing window instead of opening another.
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )
        self.install = systeminfo.find_install()
        diag.run_start()
        diag.record_install(self.install)
        self.gpu = systeminfo.detect_gpu()
        self.env = EnvFile(systeminfo.ENV_FILE)
        self.ini = IniFile(self.install.settings_ini) if self.install.settings_ini else None
        self.rows: dict[str, object] = {}
        self.status: Gtk.Label | None = None
        self.play_button: Gtk.Button | None = None
        # Play needs two things: the game files found, and every blocking
        # requirement present. `prereqs_ready` is pushed by the page.
        self.prereqs_ready = False
        self.prereq_page = PrereqPage(
            self.on_prereqs_ready,
            root=self.install.root,
            install_missing=self.install.missing,
        )
        self.progress_page = ProgressPage(
            systeminfo.DATA_DIR / "data",
            lambda: systeminfo.title_id_from_manifest(self.install.exe) or self.install.title_id,
        )
        self.game_row: Adw.ActionRow | None = None
        self.game_error: Gtk.Label | None = None
        self.tier_note: Gtk.Label | None = None
        self.console_note: Gtk.Label | None = None
        # Set in build(): the window the dialogs hang off, and the Saves tab's
        # widgets. Declared here so the handlers never see an undefined name.
        self.window: Adw.ApplicationWindow | None = None
        self.saves_title_id: str | None = None
        self.saves_state_row: Adw.ActionRow | None = None
        self.saves_button: Gtk.Button | None = None
        # Prepare: the card under the pages, the started game, and its timer.
        self.prepare_button: Gtk.Button | None = None
        self.prepare_card: Gtk.Box | None = None
        self.prepare_bar: Gtk.ProgressBar | None = None
        self.prepare_label: Gtk.Label | None = None
        self.prepare_actions: Gtk.Box | None = None
        self.game: subprocess.Popen | None = None
        self.prepare_ident: str | None = None
        self.prepare_tracker = prepare.Tracker()
        self.prepare_began = 0.0
        self.prepare_changed = 0.0
        self.prepare_seen: str | None = None
        self.prepare_then_play = False
        self.sixm_row: Adw.SwitchRow | None = None
        self.stop_button: Gtk.Button | None = None
        # Whether this build and driver were prepared: None until the exe's
        # hash is read off the UI thread.
        self.prepare_known: bool | None = None
        self.running_pids: list[int] = running.game_pids()
        threading.Thread(target=self._read_identity, daemon=True).start()
        self.connect("activate", self.on_activate)

    def _read_identity(self) -> None:
        ident = prepare.identity(self.install.root)
        GLib.idle_add(self._identity_read, ident)

    def _identity_read(self, ident: str | None) -> bool:
        self.prepare_ident = ident
        self.prepare_known = prepare.prepared(ident)
        self.refresh_chips()
        return False

    # --- window ------------------------------------------------------------

    def on_activate(self, _app: Adw.Application) -> None:
        # A second launch is handed to the running process over D-Bus, which
        # fires `activate` again. Building unconditionally opened a second
        # window every time the launcher was started while already running.
        existing = self.get_windows()
        if existing:
            window = existing[0]
            window.present()
            return
        css = Gtk.CssProvider()
        css.load_from_path(str(Path(__file__).with_name("style.css")))
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        # The sky behind the card is dark in either system theme.
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        window = Adw.ApplicationWindow(application=self)
        window.add_css_class("nocx")
        window.set_title("Dragon")
        window.set_default_size(1180, 780)
        window.set_content(self.build(window))
        window.present()

    def build(self, window: Adw.ApplicationWindow) -> Gtk.Widget:
        """A sidebar of categories beside one content pane, with Home first
        and the PLAY bar under every page."""
        self.window = window
        # Every page is built before the notes and chips are filled in: the
        # card preset and console handlers read rows from several pages.
        pages = [
            ("home", "Home", "go-home-symbolic", self.home_page()),
            ("display", "Display", "video-display-symbolic", self.display_page()),
            ("performance", "Performance", "power-profile-performance-symbolic", self.performance_page()),
            ("upscaling", "Upscaling", "zoom-in-symbolic", self.upscaling_page()),
            ("multiplayer", "Multiplayer", "network-workgroup-symbolic", self.multiplayer_page()),
            ("saves", "Saves", "document-save-symbolic", self.saves_page()),
            ("progress", "Progress", "starred-symbolic", self.progress_page.build()),
            ("requirements", "Requirements", "emblem-default-symbolic", self.prereq_page.build()),
            ("system", "System and Logs", "utilities-terminal-symbolic", self.system_page()),
            ("about", "About", "help-about-symbolic", self.about_page()),
        ]
        self.update_tier_note()
        self.update_console_note()

        self.pages = Gtk.Stack()
        self.pages.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.pages.add_css_class("glass")
        self.pages.set_overflow(Gtk.Overflow.HIDDEN)
        for name, _title, _icon, widget in pages:
            self.pages.add_named(widget, name)

        sidebar_list = Gtk.ListBox()
        sidebar_list.add_css_class("navigation-sidebar")
        self.page_titles = {}
        for name, title, icon, _widget in pages:
            row = Gtk.ListBoxRow()
            row.set_name(name)
            line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            line.append(Gtk.Image.new_from_icon_name(icon))
            label = Gtk.Label(label=title, xalign=0.0, hexpand=True)
            line.append(label)
            row.set_child(line)
            sidebar_list.append(row)
            self.page_titles[name] = title
            if name == "home":
                sidebar_list.select_row(row)
        sidebar_list.connect("row-selected", self.on_page_selected)
        self.sidebar_list = sidebar_list

        brand = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        brand.add_css_class("brand")
        name_label = Gtk.Label(label="Dragon", xalign=0.0)
        name_label.add_css_class("brand-name")
        brand.append(name_label)
        tagline = Gtk.Label(label="Xbox Series layer for Linux", xalign=0.0)
        tagline.add_css_class("brand-tag")
        brand.append(tagline)

        side_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        side_box.append(brand)
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(sidebar_list)
        side_box.append(scroller)
        foot = Gtk.Label(xalign=0.0, label=systeminfo.layer_version(self.install.root))
        foot.add_css_class("side-foot")
        side_box.append(foot)

        side_view = Adw.ToolbarView()
        side_header = Adw.HeaderBar()
        side_header.set_show_title(False)
        side_view.add_top_bar(side_header)
        side_view.set_content(side_box)
        sidebar = Adw.NavigationPage.new(side_view, "Dragon")
        sidebar.add_css_class("sidebar-pane")

        content_view = Adw.ToolbarView()
        content_header = Adw.HeaderBar()
        self.content_title = Adw.WindowTitle(title="Home", subtitle="")
        content_header.set_title_widget(self.content_title)
        content_view.add_top_bar(content_header)
        content_view.set_content(self.pages)
        content_view.add_bottom_bar(self.play_bar())
        self.content_page = Adw.NavigationPage.new(content_view, "Home")

        split = Adw.NavigationSplitView()
        split.set_sidebar(sidebar)
        split.set_content(self.content_page)
        split.set_min_sidebar_width(220)
        split.set_max_sidebar_width(260)
        self.split = split

        # Narrow windows fold the sidebar away; its button comes back in the header.
        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 760sp"))
        breakpoint.add_setter(split, "collapsed", True)
        window.add_breakpoint(breakpoint)

        self.refresh_chips()
        self.update_play()
        GLib.timeout_add_seconds(2, self.poll_running)
        return split

    def on_page_selected(self, _list: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None:
            return
        name = row.get_name()
        self.pages.set_visible_child_name(name)
        self.content_title.set_title(self.page_titles.get(name, ""))
        self.content_page.set_title(self.page_titles.get(name, ""))
        if self.split.get_collapsed():
            self.split.set_show_content(True)

    def show_page(self, name: str) -> None:
        row = self.sidebar_list.get_first_child()
        while row is not None:
            if isinstance(row, Gtk.ListBoxRow) and row.get_name() == name:
                self.sidebar_list.select_row(row)
                return
            row = row.get_next_sibling()

    def play_bar(self) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.add_css_class("play-row")

        self.status = Gtk.Label(xalign=0.0, hexpand=True)
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        self.status.add_css_class("dim-label")
        self.status.set_text(self.launch_summary())
        row.append(self.status)

        self.stop_button = Gtk.Button(label="Stop game")
        self.stop_button.add_css_class("destructive-action")
        self.stop_button.set_valign(Gtk.Align.CENTER)
        self.stop_button.set_visible(False)
        self.stop_button.connect("clicked", self.on_stop_game)
        row.append(self.stop_button)

        self.prepare_button = Gtk.Button(label="Prepare")
        self.prepare_button.add_css_class("pill-button")
        self.prepare_button.set_tooltip_text(
            "Make every pipeline the game has used before, then close it. "
            "PLAY does this by itself the first time a new build or driver starts."
        )
        self.prepare_button.set_valign(Gtk.Align.CENTER)
        self.prepare_button.connect("clicked", self.on_prepare)
        row.append(self.prepare_button)

        self.play_button = Gtk.Button(label="PLAY")
        self.play_button.add_css_class("play-bar")
        self.play_button.connect("clicked", self.on_play)
        row.append(self.play_button)
        return row

    # --- pages -------------------------------------------------------------

    def home_page(self) -> Gtk.Widget:
        """The game's own splash art with its state over it, then the
        Prepare timer when one runs."""
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        self.banner = Adw.Banner()
        self.banner.connect("button-clicked", self.on_banner)
        outer.append(self.banner)

        hero = Gtk.Overlay()
        hero.add_css_class("hero")
        hero.set_vexpand(True)
        art = systeminfo.game_art(self.install.exe)
        if art is not None:
            picture = Gtk.Picture.new_for_filename(str(art))
            picture.set_content_fit(Gtk.ContentFit.COVER)
            picture.set_can_shrink(True)
            hero.set_child(picture)
        else:
            hero.set_child(Gtk.Box(css_classes=["hero-empty"]))
        shade = Gtk.Box(css_classes=["hero-shade"])
        hero.add_overlay(shade)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        info.set_valign(Gtk.Align.END)
        info.set_halign(Gtk.Align.FILL)
        info.add_css_class("hero-info")
        title = Gtk.Label(label=systeminfo.game_title(self.install.exe), xalign=0.0)
        title.add_css_class("hero-title")
        title.set_wrap(True)
        info.append(title)
        self.chips = Adw.WrapBox()
        self.chips.set_child_spacing(8)
        self.chips.set_line_spacing(8)
        info.append(self.chips)
        info.append(self.prepare_widget())
        hero.add_overlay(info)
        outer.append(hero)
        return outer

    def chip(self, text: str, state: str) -> Gtk.Widget:
        """`state` is `ok`, `warn`, `bad` or `info`."""
        label = Gtk.Label(label=text)
        label.add_css_class("chip")
        label.add_css_class(f"chip-{state}")
        return label

    def refresh_chips(self) -> None:
        """The state a player wants before pressing PLAY, in one row."""
        chips = getattr(self, "chips", None)
        if chips is None:
            return
        chips.remove_all()
        tier = profiles.VRAM_TIERS.get(profiles.vram_tier(self.gpu.vram_mb), {})
        console = profiles.CONSOLE.get(self.selected_console() or "", {})
        items = [
            (systeminfo.gpu_summary(self.gpu).split(" · ")[0], "info"),
            (tier.get("label", "Card memory unknown"), "info"),
            (console.get("label", "Console not set"), "info"),
        ]
        if self.prepare_known is None:
            items.append(("Pipelines: checking", "info"))
        elif self.prepare_known:
            items.append(("Pipelines prepared", "ok"))
        else:
            items.append(("First start: prepares on PLAY", "warn"))
        sixm_on = bool(self.sixm_row and self.sixm_row.get_active())
        items.append(("Multiplayer on" if sixm_on else "Multiplayer off", "ok" if sixm_on else "info"))
        if not self.install.ok:
            items.append(("Game not found", "bad"))
        elif self.prereqs_ready:
            items.append(("Requirements met", "ok"))
        else:
            items.append(("Requirements missing", "bad"))
        for text, state in items:
            chips.append(self.chip(text, state))

        banner = getattr(self, "banner", None)
        if banner is None:
            return
        if not self.install.ok:
            banner.set_title("The game was not found. " + "; ".join(self.install.missing))
            banner.set_button_label("Choose folder")
            banner.set_revealed(True)
        elif not self.prereqs_ready:
            banner.set_title("Something the game needs is missing.")
            banner.set_button_label("Open Requirements")
            banner.set_revealed(True)
        else:
            banner.set_revealed(False)

    def on_banner(self, _banner: Adw.Banner) -> None:
        if not self.install.ok:
            self.on_browse(None)
        else:
            self.show_page("requirements")

    def prepare_widget(self) -> Gtk.Widget:
        """The Prepare card: hidden until a prepare runs."""
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.add_css_class("prepare-card")
        card.set_visible(False)
        self.prepare_card = card

        cells = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=24, homogeneous=True)
        self.prepare_cells = {}
        for key, caption in (("phase", "Phase"), ("count", "Pipelines"), ("elapsed", "Elapsed"), ("left", "Time left")):
            cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            head = Gtk.Label(label=caption.upper(), xalign=0.0)
            head.add_css_class("cell-caption")
            value = Gtk.Label(label="—", xalign=0.0)
            value.add_css_class("cell-value")
            value.set_ellipsize(Pango.EllipsizeMode.END)
            cell.append(head)
            cell.append(value)
            cells.append(cell)
            self.prepare_cells[key] = value
        card.append(cells)

        self.prepare_bar = Gtk.ProgressBar()
        card.append(self.prepare_bar)

        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        card.append(line)
        self.prepare_label = Gtk.Label(xalign=0.0, hexpand=True)
        self.prepare_label.set_wrap(True)
        self.prepare_label.add_css_class("dim-label")
        line.append(self.prepare_label)

        self.prepare_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.prepare_actions.set_visible(False)
        retry = Gtk.Button(label="Retry")
        retry.connect("clicked", lambda _b: self.start_game(prepare_mode="play" if self.prepare_then_play else "exit"))
        anyway = Gtk.Button(label="Play anyway")
        anyway.add_css_class("suggested-action")
        anyway.connect("clicked", lambda _b: self.start_game(prepare_mode=None))
        self.prepare_actions.append(retry)
        self.prepare_actions.append(anyway)
        line.append(self.prepare_actions)
        return card

    def display_page(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()

        # The console model. `CONSOLE_PROFILES` was defined and never used, and
        # the launcher never passed `--console`, so every machine ran as a
        # Series X and a card that could not hold the 10 GB it is told it has
        # was left with no way out.
        console_group = Adw.PreferencesGroup()
        console_group.set_title("Console model")
        console_group.set_description(
            "Which console the game believes it is running on. This sets the memory "
            "it thinks it has and the size it draws at, not how good the picture looks."
        )
        page.add(console_group)

        console = Adw.ComboRow()
        console.set_title("Model")
        console.set_model(Gtk.StringList.new([profiles.CONSOLE[k]["label"] for k in profiles.CONSOLE]))
        console_group.add(console)
        self.rows["console"] = console
        detected = profiles.console_for_vram(self.gpu.vram_mb)
        # An unreadable card is not a small card. Series X stays the default
        # and the note says the launcher could not tell.
        self.set_combo(console, list(profiles.CONSOLE), self.env.get("NOCX_CONSOLE"), detected or "series_x")
        console.connect("notify::selected", self.on_console_changed)

        self.console_note = Gtk.Label(xalign=0.0)
        self.console_note.set_wrap(True)
        self.console_note.add_css_class("dim-label")
        self.console_note.add_css_class("row-note")
        console_group.add(self.console_note)

        screen = Adw.PreferencesGroup()
        screen.set_title("Screen")
        page.add(screen)

        resolution = Adw.ComboRow()
        resolution.set_model(Gtk.StringList.new(list(profiles.RESOLUTIONS.values())))
        screen.add(resolution)
        self.rows["resolution"] = resolution
        self.set_combo(resolution, list(profiles.RESOLUTIONS), self.env.get("NOCX_RESOLUTION"), "default")
        resolution.connect("notify::selected", self.on_combo_changed, "resolution")

        cap = Adw.ComboRow()
        cap.set_model(Gtk.StringList.new(list(profiles.FRAME_RATES.values())))
        screen.add(cap)
        self.rows["cap"] = cap
        self.set_combo(cap, list(profiles.FRAME_RATES), self.env.get("NOCX_FRAME_RATE"), "default")
        cap.connect("notify::selected", self.on_combo_changed, "cap")

        overlay = Adw.SwitchRow()
        overlay.set_title("Performance overlay")
        overlay.set_subtitle("Show frame rate and frame time in the corner")
        overlay.set_active(self.env.get("NOCX_PERF_OVERLAY") == "1")
        screen.add(overlay)
        self.rows["overlay"] = overlay

        game = Adw.PreferencesGroup()
        game.set_title("Game")
        page.add(game)

        intro = Adw.SwitchRow()
        intro.set_title("Skip the intro movie")
        intro.set_subtitle("Go straight to the menu. The other movies still play.")
        intro.set_active(self.env.get("NOCX_SKIP_INTRO") == "1")
        game.add(intro)
        self.rows["intro"] = intro

        language = Adw.ComboRow()
        language.set_model(Gtk.StringList.new(list(profiles.LANGUAGES.values())))
        game.add(language)
        self.rows["language"] = language
        self.set_combo(language, list(profiles.LANGUAGES), self.env.get("NOCX_LANGUAGE"), "default")
        language.connect("notify::selected", self.on_combo_changed, "language")

        hints = Adw.ComboRow()
        hints.set_model(Gtk.StringList.new(list(profiles.PROMPTS.values())))
        game.add(hints)
        self.rows["hints"] = hints
        prompts = self.env.get("NOCX_PROMPTS", "auto")
        self.set_combo(hints, list(profiles.PROMPTS), "controller" if prompts == "xbox" else prompts, "auto")
        hints.connect("notify::selected", self.on_combo_changed, "hints")
        return page

    def performance_page(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()

        tier_group = Adw.PreferencesGroup()
        tier_group.set_title("Your graphics card")
        tier_group.set_description(
            "Pick the row that matches your card's memory. This sets the settings "
            "measured for that size; anything below can still be changed."
        )
        page.add(tier_group)

        tier = Adw.ComboRow()
        tier.set_title("Card memory")
        tier.set_model(Gtk.StringList.new([profiles.VRAM_TIERS[k]["label"] for k in profiles.VRAM_TIERS]))
        tier_group.add(tier)
        self.rows["tier"] = tier
        detected = profiles.vram_tier(self.gpu.vram_mb)
        self.set_combo(tier, list(profiles.VRAM_TIERS), detected, detected)
        tier.connect("notify::selected", self.on_tier_changed)

        self.tier_note = Gtk.Label(xalign=0.0)
        self.tier_note.set_wrap(True)
        self.tier_note.add_css_class("dim-label")
        self.tier_note.add_css_class("row-note")
        tier_group.add(self.tier_note)

        group = Adw.PreferencesGroup()
        group.set_title("Quality")
        group.set_description("On top of the card preset.")
        page.add(group)

        quality = Adw.ComboRow()
        quality.set_title("Quality")
        quality.set_model(Gtk.StringList.new([profiles.QUALITY[k]["label"] for k in profiles.QUALITY]))
        group.add(quality)
        self.rows["quality"] = quality
        self.set_combo(quality, list(profiles.QUALITY), self.env.get("NOCX_UPSCALER_SCALE"), "0.5")
        quality.connect("notify::selected", self.on_quality_changed)

        antilag = Adw.SwitchRow()
        antilag.set_title("Anti-Lag 2")
        antilag.set_subtitle(
            "AMD only. Shortens the delay from a key press to the frame showing it. "
            "Needs frame generation off."
        )
        antilag.set_active(self.env.get("NOCX_ANTILAG2") == "1")
        group.add(antilag)
        self.rows["antilag"] = antilag

        startup = Adw.PreferencesGroup()
        startup.set_title("Startup and threads")
        startup.set_description("How the game prepares before the first frame.")
        page.add(startup)

        threads = Adw.ComboRow()
        threads.set_model(Gtk.StringList.new(list(profiles.PRELOAD_THREADS.values())))
        startup.add(threads)
        self.rows["threads"] = threads
        current = self.env.get("NOCX_PRELOAD_THREADS") or systeminfo.recommended_preload_threads()
        self.set_combo(threads, list(profiles.PRELOAD_THREADS), current, "6")
        threads.connect("notify::selected", self.on_combo_changed, "threads")

        audio = Adw.SwitchRow()
        audio.set_title("Audio thread priority")
        audio.set_subtitle("Asks the layer to raise the audio thread. Windows only.")
        audio.set_active(self.env.get("NOCX_XMA_PRIORITY") == "1")
        startup.add(audio)
        self.rows["audio"] = audio

        page.add(self.advanced_group())
        return page

    def upscaling_page(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup()
        group.set_title("Upscaling")
        group.set_description("The game renders smaller and an upscaler sharpens it to your screen.")
        page.add(group)

        upscaler = Adw.ComboRow()
        upscaler.set_model(Gtk.StringList.new(list(profiles.UPSCALERS.values())))
        group.add(upscaler)
        self.rows["upscaler"] = upscaler
        self.set_combo(upscaler, list(profiles.UPSCALERS), self.env.get("NOCX_UPSCALER"), "fsr")
        upscaler.connect("notify::selected", self.on_combo_changed, "upscaler")

        mode = Adw.ComboRow()
        mode.set_model(Gtk.StringList.new(list(profiles.UPSCALE_MODES.values())))
        group.add(mode)
        self.rows["mode"] = mode
        self.set_combo(mode, list(profiles.UPSCALE_MODES), self.env.get("NOCX_UPSCALER_SCALE"), "0.5")
        mode.connect("notify::selected", self.on_combo_changed, "mode")

        fsr4 = Adw.SwitchRow()
        fsr4.set_title("FSR 4 upscaling")
        fsr4.set_subtitle("Uses AMD's newer upscaler when the driver offers it")
        fsr4.set_active(self.env.get("FSR4_UPGRADE") == "1")
        group.add(fsr4)
        self.rows["fsr4"] = fsr4

        frames = Adw.PreferencesGroup()
        frames.set_title("Frame generation")
        frames.set_description(
            "XeSS only. AMD's FSR frame generation is not offered on Linux: the provider "
            "withholds it without an AMD Windows driver, and mixing it with FSR 4 "
            "upscaling ghosts and breaks textures."
        )
        page.add(frames)

        framegen = Adw.ComboRow()
        framegen.set_model(Gtk.StringList.new(list(profiles.FRAME_GEN.values())))
        frames.add(framegen)
        self.rows["framegen"] = framegen
        self.set_combo(framegen, list(profiles.FRAME_GEN), self.env.get("NOCX_XESS_FG"), "2")
        framegen.connect("notify::selected", self.on_combo_changed, "framegen")

        versions = systeminfo.probe_versions()
        if versions.get("upscaler") or versions.get("frame_generation"):
            offered = Adw.PreferencesGroup()
            offered.set_title("Offered on this machine")
            page.add(offered)
            if versions.get("upscaler"):
                offered.add(self.info_row("Upscalers", versions["upscaler"]))
            if versions.get("frame_generation"):
                offered.add(self.info_row("Frame generation", versions["frame_generation"]))
        return page

    def multiplayer_page(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()
        online = Adw.PreferencesGroup()
        online.set_title("Online multiplayer")
        online.set_description(
            "sixm adds online play with servers and a server browser (F7 in game). "
            "It is a separate GPL-3.0 project, downloaded from github.com/traidy2222/sixm "
            "on first use and checked against its release checksums."
        )
        page.add(online)
        self.sixm_row = Adw.SwitchRow()
        self.sixm_row.set_title("sixm")
        self.sixm_row.set_active(sixm.enabled(self.install.root))
        self.sixm_row.set_subtitle(self.sixm_subtitle())
        self.sixm_row.connect("notify::active", lambda *_: self.refresh_chips())
        online.add(self.sixm_row)
        update = Adw.ActionRow()
        update.set_title("Update sixm")
        update.set_subtitle("sixm also updates itself in game with F8.")
        update_button = Gtk.Button(label="Check now")
        update_button.set_valign(Gtk.Align.CENTER)
        update_button.connect("clicked", self.on_sixm_update)
        update.add_suffix(update_button)
        online.add(update)

        keys = Adw.PreferencesGroup()
        keys.set_title("In game")
        page.add(keys)
        keys.add(self.info_row("F7", "Server browser"))
        keys.add(self.info_row("F8", "sixm menu and its own updater"))
        return page

    def advanced_group(self) -> Adw.PreferencesGroup:
        """Settings nobody measured. Kept out of the way but reachable.

        Texture detail is the real VRAM lever and is set by the card preset;
        it is here so a user can trade memory for sharpness themselves. Frame
        generation 3x/4x and the 30/40/60 caps were not measured on any card.
        """
        group = Adw.PreferencesGroup()
        expander = Adw.ExpanderRow()
        expander.set_title("Advanced")
        expander.set_subtitle(
            "Not measured. These change memory in ways that were not tested; "
            "the card preset above is the one with numbers behind it."
        )
        group.add(expander)

        detail = Adw.ComboRow()
        detail.set_title("Texture detail")
        detail.set_model(Gtk.StringList.new(list(profiles.TEXTURE_DETAIL.values())))
        expander.add_row(detail)
        self.rows["texture"] = detail
        self.set_combo(detail, list(profiles.TEXTURE_DETAIL), self.env.get("NOCX_TEXTURE_DETAIL"), "0")
        detail.connect("notify::selected", self.on_combo_changed, "texture")
        return group

    def on_tier_changed(self, row: Adw.ComboRow, _param: object) -> None:
        """Apply the chosen card preset to the rows below it."""
        keys = list(profiles.VRAM_TIERS)
        index = row.get_selected()
        if not 0 <= index < len(keys):
            return
        preset = profiles.VRAM_TIERS[keys[index]]
        for name, env_key, mapping in (
            ("resolution", "NOCX_RESOLUTION", profiles.RESOLUTIONS),
            ("upscaler", "NOCX_UPSCALER", profiles.UPSCALERS),
            ("mode", "NOCX_UPSCALER_SCALE", profiles.UPSCALE_MODES),
            ("framegen", "NOCX_XESS_FG", profiles.FRAME_GEN),
            ("texture", "NOCX_TEXTURE_DETAIL", profiles.TEXTURE_DETAIL),
        ):
            # Series S is the point of the console row: it is the model that
            # draws at 1080p. A card preset that put it back to 1440p would
            # undo the reason the user picked it, and the note above the row
            # promises 1080p.
            if name == "resolution" and self.selected_console() == "series_s":
                continue
            target = self.rows.get(name)
            wanted = preset["env"].get(env_key)
            if not isinstance(target, Adw.ComboRow) or wanted not in mapping:
                continue
            target.set_selected(list(mapping).index(wanted))
            self.refresh_combo_title(target, list(mapping))
        self.update_tier_note()

    def selected_console(self) -> str | None:
        """The key of the chosen console model, or None if the row is absent."""
        return self.combo_key("console", profiles.CONSOLE)

    def update_tier_note(self) -> None:
        """Say plainly whether the selected card preset was measured."""
        if self.tier_note is None:
            return
        row = self.rows.get("tier")
        keys = list(profiles.VRAM_TIERS)
        index = row.get_selected() if isinstance(row, Adw.ComboRow) else -1
        if not 0 <= index < len(keys):
            return
        preset = profiles.VRAM_TIERS[keys[index]]
        # The note already opens with "Not measured on ..." for the unmeasured
        # tiers, so no prefix is added: it read "Not measured. Not measured on
        # an 8 GB card." when one was.
        self.tier_note.set_text(preset["note"])

    def on_console_changed(self, row: Adw.ComboRow, _param: object) -> None:
        """Series S draws at 1080p; Series X keeps the game's own 4K.

        The resolution follows the model rather than the other way round: a
        Series S that still reported a 4K display would cost the same as a
        Series X and save nothing.
        """
        keys = list(profiles.CONSOLE)
        index = row.get_selected()
        if not 0 <= index < len(keys):
            return
        self.refresh_combo_title(row, keys)
        wanted = profiles.CONSOLE[keys[index]]["resolution"]
        target = self.rows.get("resolution")
        if isinstance(target, Adw.ComboRow) and wanted in profiles.RESOLUTIONS:
            target.set_selected(list(profiles.RESOLUTIONS).index(wanted))
            self.refresh_combo_title(target, list(profiles.RESOLUTIONS))
        self.update_console_note()

    def update_console_note(self) -> None:
        """Why this model, and whether the launcher could read the card."""
        if self.console_note is None:
            return
        row = self.rows.get("console")
        keys = list(profiles.CONSOLE)
        index = row.get_selected() if isinstance(row, Adw.ComboRow) else -1
        if not 0 <= index < len(keys):
            return
        key = keys[index]
        text = profiles.console_note(key)
        if self.gpu.vram_mb <= 0:
            text = (
                "This card does not report its memory, so the launcher cannot tell "
                "which model suits it. Series X is the default; pick Series S if the "
                "game runs slowly or stalls.\n\n" + text
            )
        elif key == "series_x" and profiles.console_for_vram(self.gpu.vram_mb) == "series_s":
            text = (
                f"This card reports {self.gpu.vram_mb} MB, which is under the "
                f"{profiles.SERIES_X_GPU_OPTIMAL_MB // 1024} GB Series X is told it has. "
                "Series S is the safer choice here.\n\n" + text
            )
        self.console_note.set_text(text)

    def system_page(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()

        hardware = Adw.PreferencesGroup()
        hardware.set_title("This machine")
        page.add(hardware)
        hardware.add(self.info_row("Graphics card", systeminfo.gpu_summary(self.gpu)))
        hardware.add(self.info_row("CPU threads", str(systeminfo.detect_cpu_threads())))

        page.add(self.game_folder_group())

        files = Adw.PreferencesGroup()
        files.set_title("Files")
        page.add(files)
        files.add(self.info_row("Settings", str(systeminfo.ENV_FILE)))
        if self.install.settings_ini:
            files.add(self.info_row("Game settings", str(self.install.settings_ini)))
        if self.install.root:
            files.add(self.info_row("Layer", str(self.install.root)))

        # play.log and launcher.log both land in ~/.local/share/nocx. Users were
        # hunting for that folder by hand to send logs back, so open it for them.
        logs = Adw.ActionRow()
        logs.set_title("Logs")
        logs.set_subtitle(str(systeminfo.DATA_DIR))
        logs.set_subtitle_lines(0)
        open_logs = Gtk.Button(label="Open log folder")
        open_logs.set_valign(Gtk.Align.CENTER)
        open_logs.connect("clicked", self.on_open_logs)
        logs.add_suffix(open_logs)
        files.add(logs)

        reset_group = Adw.PreferencesGroup()
        page.add(reset_group)
        reset = Adw.ButtonRow()
        reset.set_title("Reset to recommended settings")
        reset.add_css_class("destructive-action")
        reset.connect("activated", self.on_reset)
        reset_group.add(reset)

        if self.install.missing:
            problem = Adw.PreferencesGroup()
            problem.set_title("Not found")
            page.add(problem)
            for item in self.install.missing:
                problem.add(self.info_row("Missing", item))
        return page

    def saves_page(self) -> Gtk.Widget:
        """Install a ready-made save so the game can be played at once."""
        page = Adw.PreferencesPage()

        group = Adw.PreferencesGroup()
        group.set_title("Starter save")
        group.set_description(
            "A save with story progress already made, so you can play right away "
            "instead of starting from the beginning."
        )
        page.add(group)

        self.saves_title_id = systeminfo.title_id_from_manifest(self.install.exe) or self.install.title_id
        data = systeminfo.DATA_DIR / "data"

        group.add(self.info_row("What it holds", "3 save slots and the game's own settings"))
        self.saves_state_row = self.info_row("Your save now", saves.describe(data, self.saves_title_id))
        group.add(self.saves_state_row)

        row = Adw.ActionRow()
        row.set_title("Install the starter save")
        row.set_subtitle_lines(0)
        if not self.saves_title_id:
            row.set_subtitle("Pick the game folder first: its save location is not known yet.")
        else:
            row.set_subtitle("Your current save is moved to a backup folder first, never deleted.")
        self.saves_button = Gtk.Button(label="Install")
        self.saves_button.set_valign(Gtk.Align.CENTER)
        self.saves_button.set_sensitive(bool(self.saves_title_id))
        self.saves_button.connect("clicked", self.on_install_save)
        row.add_suffix(self.saves_button)
        group.add(row)

        if not saves.pack_path().is_file():
            note = Adw.PreferencesGroup()
            note.set_title("Not available")
            page.add(note)
            note.add(self.info_row("Pack missing", str(saves.pack_path())))
        return page

    def about_page(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup()
        group.set_title("About")
        page.add(group)
        group.add(self.info_row("Version", systeminfo.layer_version(self.install.root)))
        group.add(
            self.info_row(
                "What this window is",
                "Settings for before the game starts. The F10 menu inside the game changes "
                "the same settings while it runs.",
            )
        )
        group.add(
            self.info_row(
                "Resolution",
                "Series X builds allocate a fixed 4K back buffer. Lowering the output size "
                "does not shrink it and can make the game assert, so 4K is the default "
                "there. A Series S run draws at 1080p instead.",
            )
        )
        group.add(
            self.info_row(
                "Console model",
                "The game sizes its own memory from the console it believes it is running "
                "on. Series X is told it has 10 GB of card memory for its own use, so a "
                "card with less should run as Series S, which is told it has 8 GB and "
                "draws at 1080p.",
            )
        )

        credits = Adw.PreferencesGroup()
        credits.set_title("Built on")
        page.add(credits)
        credits.add(self.info_row("Dragon", "Previously known as Nocx. The program and its settings keep the old names."))
        credits.add(self.info_row("larp", "The layer Dragon is forked from, through Jaxe. GPL-3.0."))
        credits.add(self.info_row("Jaxe, VictoryArch, MiniXS", "Fixes and the Prepare mode taken from their forks, credited in NOTICE."))
        credits.add(self.info_row("sixm", "Online multiplayer, by traidy2222. GPL-3.0, downloaded separately."))
        credits.add(
            self.info_row(
                "Progress page",
                "The save format and its names come from gta6-hash-database, LeonidaSaveEditor and "
                "SumoNoir-Achievements. MIT.",
            )
        )
        credits.add(self.info_row("Support and feedback", "Archie, awoofer, Copper, piner, sil3nt, and withdrawals."))
        return page

    # --- helpers -----------------------------------------------------------

    def game_folder_group(self) -> Adw.PreferencesGroup:
        """The game folder picker. Writes `NOCX_GAME_EXE`, which is the key
        `linux/run.sh` reads."""
        group = Adw.PreferencesGroup()
        group.set_title("Game folder")

        row = Adw.ActionRow()
        row.set_title("Game folder")
        self.game_row = row
        row.set_subtitle_lines(0)
        row.set_subtitle(self.game_subtitle())
        row.add_suffix(self.browse_button())
        row.add_suffix(self.clear_button())
        group.add(row)

        self.game_error = Gtk.Label(xalign=0.0)
        self.game_error.set_wrap(True)
        self.game_error.add_css_class("error")
        self.game_error.set_visible(False)
        group.add(self.game_error)
        return group

    def game_subtitle(self) -> str:
        if self.install.exe is not None:
            return f"Using: {self.install.exe}"
        saved = systeminfo.saved_game_exe()
        if saved is not None:
            return f"Saved folder no longer works: {saved}"
        return "Not set. Pick the folder that holds the game's files."

    def browse_button(self) -> Gtk.Button:
        button = Gtk.Button(label="Choose folder")
        button.set_valign(Gtk.Align.CENTER)
        button.connect("clicked", self.on_browse)
        return button

    def clear_button(self) -> Gtk.Button:
        button = Gtk.Button(label="Reset")
        button.set_valign(Gtk.Align.CENTER)
        button.set_tooltip_text("Forget the chosen folder and look for the game again.")
        button.connect("clicked", self.on_clear_game)
        return button

    def on_browse(self, _button: Gtk.Button) -> None:
        dialog = Gtk.FileDialog(title="Pick the folder that holds the game's files", modal=True)
        if self.install.exe is not None:
            dialog.set_initial_folder(Gio.File.new_for_path(str(self.install.exe.parent)))
        dialog.select_folder(self.window, None, self.on_folder_chosen)

    def on_folder_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            chosen = dialog.select_folder_finish(result)
        except GLib.Error:
            # Cancelled, or the portal refused: nothing was chosen.
            return
        if chosen is None or chosen.get_path() is None:
            return
        folder = Path(chosen.get_path())
        problem = systeminfo.game_folder_problem(folder)
        if problem is not None:
            self.show_game_error(problem)
            return
        self.show_game_error(None)
        self.set_game_exe(str(systeminfo.resolve_game_exe(folder)))

    def on_clear_game(self, _button: Gtk.Button) -> None:
        self.show_game_error(None)
        self.set_game_exe(None)

    def show_game_error(self, message: str | None) -> None:
        if self.game_error is None:
            return
        self.game_error.set_visible(message is not None)
        self.game_error.set_text(message or "")

    def set_game_exe(self, value: str | None) -> None:
        """Write the choice, then re-detect so the rest of the window shows
        what the new folder actually contains."""
        try:
            self.env.set("NOCX_GAME_EXE", value)
            self.env.save()
        except OSError as error:
            self.show_game_error(f"Could not save the choice: {error}")
            return
        self.install = systeminfo.find_install()
        # The page caches why the install is unusable, so it has to be told
        # again or it keeps reporting the previous verdict.
        self.prereq_page.install_missing = tuple(self.install.missing)
        if self.game_row is not None:
            self.game_row.set_subtitle(self.game_subtitle())
        self.update_play()

    def info_row(self, title: str, text: str) -> Adw.ActionRow:
        row = Adw.ActionRow()
        row.set_title(title)
        row.set_subtitle(text)
        row.set_subtitle_lines(0)
        return row

    def set_combo(self, row: Adw.ComboRow, keys: list[str], value: str | None, fallback: str) -> None:
        wanted = value if value in keys else fallback
        if wanted in keys:
            row.set_selected(keys.index(wanted))
        self.refresh_combo_title(row, keys)

    def refresh_combo_title(self, row: Adw.ComboRow, keys: list[str]) -> None:
        """Give the row its title and subtitle; the ComboRow itself shows the
        chosen option on its right."""
        labels = {
            "quality": "Quality",
            "resolution": "Resolution",
            "upscaler": "Upscaler",
            "mode": "Upscale quality",
            "framegen": "Frame generation",
            "cap": "Frame rate cap",
            "threads": "Shader pre-warm threads",
            "language": "Language",
            "texture": "Texture detail",
            "console": "Model",
            "hints": "Button prompts",
        }
        index = row.get_selected()
        if not 0 <= index < len(keys):
            return
        for name, title in labels.items():
            if self.rows.get(name) is row:
                row.set_title(title)
                break
        row.set_subtitle(self._subtitle_for(row, keys[index]))

    def _subtitle_for(self, row: Adw.ComboRow, key: str) -> str:
        """The row's explanatory subtitle."""
        base = {
            "quality": "The trade between picture and speed",
            "resolution": "Output size. Series X builds need 4K to stay stable.",
            "upscaler": "What sharpens the picture to your screen size",
            "mode": "How much of the output size the game actually renders",
            "framegen": "Extra frames drawn between the game's own. XeSS only.",
            "cap": "The game's clock steps in 1/30 s, so above 30 it runs fast.",
            "threads": "One thread pins a single core and makes the start slow.",
            "language": "Menu, overlay and advisor text",
            "texture": "Coarser textures free card memory. Each level down takes about three quarters of it.",
            "console": "What the game believes its hardware is.",
            "hints": "Auto shows keys while you use keyboard and mouse, buttons once you pick up a controller.",
        }
        # The row shows the chosen value on its right already.
        name = next((n for n, r in self.rows.items() if r is row), "")
        return base.get(name, "")

    def combo_key(self, name: str, mapping: dict[str, str]) -> str | None:
        row = self.rows.get(name)
        if not isinstance(row, Adw.ComboRow):
            return None
        keys = list(mapping)
        index = row.get_selected()
        return keys[index] if 0 <= index < len(keys) else None

    def launch_summary(self) -> str:
        if not self.install.ok:
            return "Cannot start: " + "; ".join(self.install.missing)
        if not self.prereqs_ready:
            return "Requirements missing — see Requirements."
        if self.running_pids:
            return "The game is running."
        return "Ready to play."

    # --- play gating -------------------------------------------------------

    def update_play(self) -> None:
        """Play is enabled only when both the game files and every blocking
        requirement are present, and no copy of the game is running."""
        enabled = self.install.ok and self.prereqs_ready
        # Recorded on every change, not once at startup: the page pushes
        # readiness asynchronously, so the final verdict is only known after
        # the checks have run.
        diag.record_gate(self.install.ok, self.prereqs_ready, enabled, self.launch_summary())
        busy = self.game is not None or bool(self.running_pids)
        if self.play_button is not None:
            self.play_button.set_sensitive(enabled and not busy)
            self.play_button.set_label("RUNNING" if self.running_pids else "PLAY")
        if self.prepare_button is not None:
            self.prepare_button.set_sensitive(enabled and not busy)
        if self.stop_button is not None:
            # Stop is for a game this launcher is not timing; a Prepare it
            # started ends on its own.
            self.stop_button.set_visible(bool(self.running_pids) and self.game is None)
        if self.status is not None and not self.status.get_text().startswith("Starting"):
            self.status.set_text(self.launch_summary())
        self.refresh_chips()

    def poll_running(self) -> bool:
        """Every 2 s: whether a game is up, started here or anywhere else."""
        pids = running.game_pids()
        if pids != self.running_pids:
            self.running_pids = pids
            self.update_play()
        return True

    def on_stop_game(self, _button: Gtk.Button) -> None:
        running.stop(self.running_pids)
        if self.status:
            self.status.set_text("Stopping the game...")

    def on_prereqs_ready(self, ready: bool) -> None:
        """Called by the Requirements page after every check run."""
        self.prereqs_ready = ready
        self.update_play()

    # --- actions -----------------------------------------------------------

    def on_combo_changed(self, row: Adw.ComboRow, _param: object, name: str) -> None:
        mapping = {
            "resolution": profiles.RESOLUTIONS,
            "upscaler": profiles.UPSCALERS,
            "mode": profiles.UPSCALE_MODES,
            "framegen": profiles.FRAME_GEN,
            "cap": profiles.FRAME_RATES,
            "threads": profiles.PRELOAD_THREADS,
            "language": profiles.LANGUAGES,
            "hints": profiles.PROMPTS,
        }.get(name)
        if mapping:
            self.refresh_combo_title(row, list(mapping))

    def on_quality_changed(self, row: Adw.ComboRow, _param: object) -> None:
        keys = list(profiles.QUALITY)
        index = row.get_selected()
        if not 0 <= index < len(keys):
            return
        preset = profiles.QUALITY[keys[index]]
        self.refresh_combo_title(row, keys)
        for name, mapping, env_key in (
            ("upscaler", profiles.UPSCALERS, "NOCX_UPSCALER"),
            ("mode", profiles.UPSCALE_MODES, "NOCX_UPSCALER_SCALE"),
            ("framegen", profiles.FRAME_GEN, "NOCX_XESS_FG"),
        ):
            target = self.rows.get(name)
            if not isinstance(target, Adw.ComboRow):
                continue
            wanted = preset["env"].get(env_key)
            if wanted in mapping:
                target.set_selected(list(mapping).index(wanted))
                self.refresh_combo_title(target, list(mapping))
        if self.status:
            self.status.set_text(f"{preset['label']}: {preset['blurb']}")

    def collect(self) -> dict[str, str | None]:
        """Read the widgets into the values that get written. Keys the
        launcher does not own are never touched."""
        values: dict[str, str | None] = {
            "NOCX_UPSCALER": self.combo_key("upscaler", profiles.UPSCALERS),
            "NOCX_UPSCALER_SCALE": self.combo_key("mode", profiles.UPSCALE_MODES),
            "NOCX_XESS_FG": self.combo_key("framegen", profiles.FRAME_GEN),
            "NOCX_RESOLUTION": self.combo_key("resolution", profiles.RESOLUTIONS),
            "NOCX_FRAME_RATE": self.combo_key("cap", profiles.FRAME_RATES),
            "NOCX_PRELOAD_THREADS": self.combo_key("threads", profiles.PRELOAD_THREADS),
            "NOCX_FRAME_GENERATION": "off",
            "NOCX_TEXTURE_DETAIL": self.combo_key("texture", profiles.TEXTURE_DETAIL),
            # `nocx run --console series-s`. Written so a run started without
            # the launcher (setup.sh, a script, the F10 menu) still gets the
            # model the user chose.
            "NOCX_CONSOLE": self.selected_console(),
            "NOCX_PERF_OVERLAY": "1" if self._switch("overlay") else None,
            "FSR4_UPGRADE": "1" if self._switch("fsr4") else None,
            "NOCX_XMA_PRIORITY": "1" if self._switch("audio") else None,
            "NOCX_SKIP_INTRO": "1" if self._switch("intro") else None,
            "NOCX_ANTILAG2": "1" if self._switch("antilag") else None,
            "NOCX_PROMPTS": self.combo_key("hints", profiles.PROMPTS),
        }
        # `default` means "leave the title's own value": unset, not the word.
        for key in ("NOCX_RESOLUTION", "NOCX_FRAME_RATE"):
            if values[key] == "default":
                values[key] = None
        return values

    def _switch(self, name: str) -> bool:
        row = self.rows.get(name)
        return bool(row.get_active()) if isinstance(row, Adw.SwitchRow) else False

    def selected_quality(self) -> str | None:
        """The key of the chosen quality preset, or None if the row is absent."""
        return self.combo_key("quality", profiles.QUALITY)

    def preset_ini(self) -> dict[str, str]:
        """The chosen preset's own `settings.ini` block, minus the keys an env
        var already decides. Empty when no preset is selected."""
        key = self.selected_quality()
        preset = profiles.QUALITY.get(key or "", {})
        return {
            name: value
            for name, value in preset.get("ini", {}).items()
            if name not in profiles.PRESET_INI_SKIP
        }

    def apply(self) -> None:
        values = self.collect()
        for key, value in values.items():
            self.env.set(key, value)
        self.env.save()

        if self.ini is None:
            return
        # The env var wins over settings.ini, so every ini key the launcher
        # owns is set to `default` and the env file is the single source of
        # truth. Writing a value here as well would let the two disagree, and
        # settings.ini does not even use the same vocabulary for the scale
        # (names there, fractions in NOCX_UPSCALER_SCALE).
        for key in profiles.INI_MIRROR:
            self.ini.set(key, "default")
        # The quality preset's own keys: the title's graphics fields the layer
        # exposes under `[untested]`. Before this they were defined in
        # `profiles.QUALITY` and never written, so picking "Performance"
        # reduced nothing. `PRESET_INI_SKIP` holds back the ones an env var
        # already wins over.
        written = self.preset_ini()
        for key, value in written.items():
            self.ini.set(key, value, profiles.PRESET_INI_SECTION)
        self.ini.save()
        if self.status:
            label = profiles.QUALITY.get(self.selected_quality() or "", {}).get("label", "Quality")
            if written:
                pairs = ", ".join(f"{k}={v}" for k, v in sorted(written.items()))
                self.status.set_text(f"{label} preset wrote to settings.ini: {pairs}")
            else:
                self.status.set_text(f"{label} preset has no settings.ini keys of its own.")

    def on_reset(self, _button: Gtk.Button) -> None:
        for name, mapping in (
            ("upscaler", profiles.UPSCALERS),
            ("mode", profiles.UPSCALE_MODES),
            ("framegen", profiles.FRAME_GEN),
            ("resolution", profiles.RESOLUTIONS),
            ("cap", profiles.FRAME_RATES),
            ("threads", profiles.PRELOAD_THREADS),
        ):
            row = self.rows.get(name)
            if not isinstance(row, Adw.ComboRow):
                continue
            fallback = {
                "upscaler": "fsr",
                "mode": "0.5",
                "framegen": "2",
                "resolution": "default",
                "cap": "default",
                "threads": systeminfo.recommended_preload_threads(),
            }[name]
            self.set_combo(row, list(mapping), fallback, fallback)
            self.refresh_combo_title(row, list(mapping))
        for name in ("overlay", "audio", "intro", "antilag"):
            row = self.rows.get(name)
            if isinstance(row, Adw.SwitchRow):
                row.set_active(False)
        fsr4 = self.rows.get("fsr4")
        if isinstance(fsr4, Adw.SwitchRow):
            fsr4.set_active(True)
        if self.status:
            self.status.set_text("Reset to the recommended settings.")

    def on_open_logs(self, _button: Gtk.Button) -> None:
        """Open the folder holding play.log and launcher.log.

        The folder only exists once something has run, so create it first:
        otherwise the first press on a fresh install does nothing and looks
        broken. Never raises: a failure is reported in the status line.
        """
        folder = systeminfo.DATA_DIR
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            if self.status:
                self.status.set_text(f"Could not create {folder}: {error}")
            return

        uri = Gio.File.new_for_path(str(folder)).get_uri()
        try:
            # Gtk.show_uri is the GTK-native path and reuses the session's
            # default file manager.
            Gtk.show_uri(self, uri, GLib.get_current_time())
        except (GLib.Error, TypeError, RuntimeError):
            # No portal and no default handler registered: fall back to
            # xdg-open, which every desktop installs.
            try:
                subprocess.Popen(["xdg-open", str(folder)])
            except OSError as error:
                if self.status:
                    self.status.set_text(f"Could not open {folder}: {error}")
                return
        if self.status:
            self.status.set_text(f"Opened {folder}")

    def on_install_save(self, _button: Gtk.Button) -> None:
        """Install the starter pack, after confirming a replacement.

        The install itself never raises and always backs up what is there, so
        the only thing left to guard here is the user's intent: replacing a
        save they may have played on is not something to do on one click.
        """
        data = systeminfo.DATA_DIR / "data"
        if not self.saves_title_id:
            if self.status:
                self.status.set_text("The game's save folder is not known yet. Pick the game folder first.")
            return

        folder = saves.title_folder(data, self.saves_title_id)
        has_save = (folder / "saves").is_dir()
        if has_save:
            dialog = Adw.AlertDialog(
                heading="Replace your current save?",
                body=(
                    "The save you have now will be moved to a backup folder, not deleted. "
                    f"The starter save is then installed into {folder}."
                ),
            )
            dialog.add_response("cancel", "Cancel")
            dialog.add_response("install", "Install")
            dialog.set_response_appearance("install", Adw.ResponseAppearance.SUGGESTED)
            dialog.set_default_response("cancel")
            dialog.set_close_response("cancel")

            def answered(_dialog: Adw.AlertDialog, response: str) -> None:
                if response == "install":
                    self._run_install(data)

            dialog.connect("response", answered)
            dialog.present(self.window)
            return
        self._run_install(data)

    def _run_install(self, data: Path) -> None:
        result = saves.install(saves.pack_path(), data, self.saves_title_id)
        if self.status:
            self.status.set_text(result.message)
        if self.saves_state_row is not None:
            self.saves_state_row.set_subtitle(saves.describe(data, self.saves_title_id))

    def on_play(self, _button: Gtk.Button) -> None:
        self.begin(prepare_only=False)

    def on_prepare(self, _button: Gtk.Button) -> None:
        self.begin(prepare_only=True)

    def begin(self, prepare_only: bool) -> None:
        """Save the settings, set sixm up, then start the game: prepared first
        when this build and driver have not been, or when asked."""
        if not self.install.ok or self.install.run_script is None:
            if self.status:
                self.status.set_text("Cannot start: " + "; ".join(self.install.missing))
            return
        if not self.prereqs_ready:
            # The button is already insensitive; this covers a press that was
            # queued before the checks finished.
            self.update_play()
            return
        # Checked again here, not only by the 2 s poll: a game started a
        # moment ago must not get a second copy beside it.
        self.running_pids = running.game_pids()
        if self.running_pids:
            self.update_play()
            return
        try:
            self.apply()
        except OSError as error:
            if self.status:
                self.status.set_text(f"Could not save settings: {error}")
            return
        for button in (self.play_button, self.prepare_button):
            if button:
                button.set_sensitive(False)
        if self.status:
            self.status.set_text("Checking the build...")
        want_sixm = bool(self.sixm_row and self.sixm_row.get_active())

        def work() -> None:
            note = self.ready_sixm(want_sixm)
            ident = prepare.identity(self.install.root)
            GLib.idle_add(self.after_checks, prepare_only, ident, note)

        threading.Thread(target=work, daemon=True).start()

    def ready_sixm(self, on: bool) -> str | None:
        """Off the UI thread: sixm fetched if needed and put in or taken out.
        Returns a note when it could not be, and the game starts without it."""
        try:
            if on and not sixm.have():
                GLib.idle_add(self.set_status, "Downloading sixm...")
                sixm.fetch()
            sixm.switch(self.install.root, on and sixm.have())
        except Exception as error:  # noqa: BLE001 (network, disk, GitHub: all mean "without sixm")
            try:
                sixm.switch(self.install.root, False)
            except Exception:  # noqa: BLE001
                pass
            return f"Multiplayer is off this time: {error}"
        return None

    def set_status(self, text: str) -> bool:
        if self.status:
            self.status.set_text(text)
        return False

    def after_checks(self, prepare_only: bool, ident: str | None, note: str | None) -> bool:
        if self.sixm_row is not None:
            self.sixm_row.set_subtitle(note or self.sixm_subtitle())
        self.prepare_ident = ident
        if prepare_only:
            self.start_game(prepare_mode="exit")
        elif not prepare.prepared(ident):
            self.start_game(prepare_mode="play")
        else:
            self.start_game(prepare_mode=None)
        return False

    def start_game(self, prepare_mode: str | None) -> None:
        """Start run.sh. With `prepare_mode` (`exit` or `play`) the launcher
        stays up and times the game's preload; without one it closes as soon
        as the game is started."""
        if self.game is not None and self.game.poll() is None:
            return
        self.game = None
        self.running_pids = running.game_pids()
        if self.running_pids:
            self.update_play()
            return
        if self.prepare_actions:
            self.prepare_actions.set_visible(False)
        for button in (self.play_button, self.prepare_button):
            if button:
                button.set_sensitive(False)
        if self.status:
            self.status.set_text("Starting the game...")

        command = ["bash", str(self.install.run_script), "--no-tail"]
        if self.install.exe:
            command.append(str(self.install.exe))
        # run.sh takes the game path first and passes everything after `--`
        # to nocx.exe, which already has a --console flag the launcher never
        # used. `--console series-s` is the clap value for Series S.
        console = self.selected_console()
        if console:
            command += ["--", "--console", console.replace("_", "-")]

        env = dict(os.environ)
        # run.sh keeps a caller's variables over linux.env's (linux/common.sh).
        if prepare_mode:
            env["NOCX_PRELOAD"] = prepare_mode
            prepare.clear()
        try:
            game = subprocess.Popen(
                command,
                cwd=str(self.install.root),
                env=env,
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as error:
            self.on_launch_failed(str(error))
            return
        if not prepare_mode:
            self.quit()
            return

        self.game = game
        self.prepare_then_play = prepare_mode == "play"
        self.prepare_tracker = prepare.Tracker()
        self.prepare_began = self.prepare_changed = time.monotonic()
        self.prepare_seen = None
        if self.prepare_card:
            self.prepare_card.set_visible(True)
        self.show_page("home")
        note = (
            "First start of this build: the game makes its pipelines, then plays."
            if self.prepare_then_play
            else "Preparing: the game closes itself when its pipelines are made."
        )
        if self.prepare_label:
            self.prepare_label.set_text(note)
        if self.status:
            self.status.set_text("Starting the game...")
        self.tick_prepare()
        GLib.timeout_add(500, self.tick_prepare)

    def tick_prepare(self) -> bool:
        """Every half second while preparing: the bar, the line, the end."""
        if self.game is None:
            return False
        now = time.monotonic()
        progress = prepare.read()
        seen = None if progress is None else f"{progress.state}:{progress.made}:{progress.elapsed_ms}"
        if seen != self.prepare_seen:
            self.prepare_seen = seen
            self.prepare_changed = now
        if progress is not None:
            self.prepare_tracker.push(now, progress)
        elapsed = progress.elapsed_ms / 1000 if progress else now - self.prepare_began
        if self.prepare_bar:
            if progress is None or progress.of == 0:
                self.prepare_bar.pulse()
            else:
                self.prepare_bar.set_fraction(prepare.fraction(progress))
        left = self.prepare_tracker.left_s(progress) if progress else (None, True)
        for key, text in prepare.cells(progress, elapsed, left).items():
            self.prepare_cells[key].set_text(text)

        exited = self.game.poll() is not None
        if progress is not None and progress.state == "done":
            prepare.mark(self.prepare_ident)
            self.prepare_known = True
            if self.prepare_then_play:
                # The game plays on; the launcher's work is done.
                self.quit()
                return False
            if exited:
                self.prepare_finished("Prepared. PLAY starts straight into the game now.")
                return False
            return True
        if exited:
            self.prepare_failed("The game closed before it finished preparing.")
            return False
        if now - self.prepare_changed > prepare.STALL_S:
            if self.prepare_then_play:
                # The game is up and lets the player in by itself after its
                # hold; the launcher stops watching.
                self.quit()
                return False
            self.prepare_failed(f"No progress for {int(prepare.STALL_S)} s.")
            return False
        return True

    def prepare_finished(self, text: str) -> None:
        self.game = None
        if self.prepare_bar:
            self.prepare_bar.set_fraction(1.0)
        if self.prepare_label:
            self.prepare_label.set_text(text)
        self.update_play()
        if self.status:
            self.status.set_text(text)

    def prepare_failed(self, text: str) -> None:
        self.game = None
        if self.prepare_label:
            self.prepare_label.set_text(f"Prepare failed: {text}")
        if self.prepare_actions:
            self.prepare_actions.set_visible(True)
        self.update_play()
        if self.status:
            self.status.set_text("Prepare did not finish.")

    def sixm_subtitle(self) -> str:
        tag = sixm.version()
        if tag:
            return f"Downloaded: {tag}"
        return "Not downloaded yet. Turning this on downloads it at PLAY."

    def on_sixm_update(self, button: Gtk.Button) -> None:
        button.set_sensitive(False)
        if self.sixm_row:
            self.sixm_row.set_subtitle("Checking github.com/traidy2222/sixm...")

        def work() -> None:
            try:
                tag = sixm.fetch(fresh=True)
                if sixm.enabled(self.install.root):
                    sixm.switch(self.install.root, True)
                text = f"Downloaded: {tag}"
            except Exception as error:  # noqa: BLE001
                text = f"Could not update sixm: {error}"
            GLib.idle_add(self.sixm_updated, button, text)

        threading.Thread(target=work, daemon=True).start()

    def sixm_updated(self, button: Gtk.Button, text: str) -> bool:
        button.set_sensitive(True)
        if self.sixm_row:
            self.sixm_row.set_subtitle(text)
        return False

    def on_launch_failed(self, message: str) -> bool:
        if self.status:
            self.status.set_text(f"Could not start the game: {message}")
        self.game = None
        self.update_play()
        return False


def main() -> int:
    return Launcher().run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
