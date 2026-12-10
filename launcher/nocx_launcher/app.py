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

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import diag, prepare, profiles, saves, sixm, systeminfo  # noqa: E402
from .config import EnvFile, IniFile  # noqa: E402
from .prereq_page import PrereqPage  # noqa: E402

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
        self.game_row: Adw.ActionRow | None = None
        self.game_error: Gtk.Label | None = None
        self.tier_note: Gtk.Label | None = None
        self.console_note: Gtk.Label | None = None
        self._chooser: Gtk.FileChooserNative | None = None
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
        self.connect("activate", self.on_activate)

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
        window.set_title("Nocx")
        window.set_default_size(1080, 760)
        window.set_content(self.build(window))
        window.present()

    def build(self, window: Adw.ApplicationWindow) -> Gtk.Widget:
        self.window = window
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="Nocx", subtitle="Pre-launch settings"))
        toolbar.add_top_bar(header)

        stack = Adw.ViewStack()
        stack.add_titled_with_icon(self.graphics_page(), "graphics", "Graphics", "video-display-symbolic")
        stack.add_titled_with_icon(self.system_page(), "system", "System", "preferences-system-symbolic")
        stack.add_titled_with_icon(
            self.prereq_page.build(), "prereqs", "Pre-Requirements", "emblem-default-symbolic"
        )
        stack.add_titled_with_icon(self.saves_page(), "saves", "Saves", "document-save-symbolic")
        stack.add_titled_with_icon(self.about_page(), "about", "About", "help-about-symbolic")

        switcher = Adw.ViewSwitcher()
        switcher.set_stack(stack)
        switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)

        stack.add_css_class("glass")
        stack.set_overflow(Gtk.Overflow.HIDDEN)

        bottom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        bottom.append(self.prepare_widget())

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.add_css_class("play-row")
        bottom.append(row)

        self.status = Gtk.Label(xalign=0.0, hexpand=True)
        self.status.set_wrap(True)
        self.status.add_css_class("dim-label")
        self.status.set_text(self.launch_summary())
        row.append(self.status)

        reset = Gtk.Button(label="Reset to recommended")
        reset.add_css_class("flat")
        reset.set_valign(Gtk.Align.CENTER)
        reset.connect("clicked", self.on_reset)
        row.append(reset)

        self.prepare_button = Gtk.Button(label="Prepare")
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
        self.update_play()
        row.append(self.play_button)

        toolbar.set_content(stack)
        toolbar.add_bottom_bar(bottom)
        return toolbar

    def prepare_widget(self) -> Gtk.Widget:
        """The Prepare card: hidden until a prepare runs."""
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("prepare-card")
        card.set_visible(False)
        self.prepare_card = card

        self.prepare_bar = Gtk.ProgressBar()
        card.append(self.prepare_bar)

        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        card.append(line)
        self.prepare_label = Gtk.Label(xalign=0.0, hexpand=True)
        self.prepare_label.set_wrap(True)
        line.append(self.prepare_label)

        self.prepare_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.prepare_actions.set_visible(False)
        retry = Gtk.Button(label="Retry")
        retry.connect("clicked", lambda _b: self.start_game(prepare_mode="exit" if not self.prepare_then_play else "play"))
        anyway = Gtk.Button(label="Play anyway")
        anyway.add_css_class("suggested-action")
        anyway.connect("clicked", lambda _b: self.start_game(prepare_mode=None))
        self.prepare_actions.append(retry)
        self.prepare_actions.append(anyway)
        line.append(self.prepare_actions)
        return card

    # --- pages -------------------------------------------------------------

    def graphics_page(self) -> Gtk.Widget:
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
        tier_group.add(self.tier_note)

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
        console_group.add(self.console_note)

        group = Adw.PreferencesGroup()
        group.set_title("Graphics")
        group.set_description("On top of the card preset. Change any of these after picking one above.")
        page.add(group)

        quality = Adw.ComboRow()
        quality.set_title("Quality")
        quality.set_subtitle("The trade between picture and speed")
        quality.set_model(Gtk.StringList.new([profiles.QUALITY[k]["label"] for k in profiles.QUALITY]))
        group.add(quality)
        self.rows["quality"] = quality
        self.set_combo(quality, list(profiles.QUALITY), self.env.get("NOCX_UPSCALER_SCALE"), "0.5")

        resolution = Adw.ComboRow()
        resolution.set_model(Gtk.StringList.new(list(profiles.RESOLUTIONS.values())))
        group.add(resolution)
        self.rows["resolution"] = resolution
        self.set_combo(resolution, list(profiles.RESOLUTIONS), self.env.get("NOCX_RESOLUTION"), "default")

        upscaler = Adw.ComboRow()
        upscaler.set_model(Gtk.StringList.new(list(profiles.UPSCALERS.values())))
        group.add(upscaler)
        self.rows["upscaler"] = upscaler
        self.set_combo(upscaler, list(profiles.UPSCALERS), self.env.get("NOCX_UPSCALER"), "fsr")

        mode = Adw.ComboRow()
        mode.set_model(Gtk.StringList.new(list(profiles.UPSCALE_MODES.values())))
        group.add(mode)
        self.rows["mode"] = mode
        self.set_combo(mode, list(profiles.UPSCALE_MODES), self.env.get("NOCX_UPSCALER_SCALE"), "0.5")

        framegen = Adw.ComboRow()
        framegen.set_model(Gtk.StringList.new(list(profiles.FRAME_GEN.values())))
        group.add(framegen)
        self.rows["framegen"] = framegen
        self.set_combo(framegen, list(profiles.FRAME_GEN), self.env.get("NOCX_XESS_FG"), "2")

        cap = Adw.ComboRow()
        cap.set_model(Gtk.StringList.new(list(profiles.FRAME_RATES.values())))
        group.add(cap)
        self.rows["cap"] = cap
        self.set_combo(cap, list(profiles.FRAME_RATES), self.env.get("NOCX_FRAME_RATE"), "default")

        for name in ("resolution", "upscaler", "mode", "framegen", "cap"):
            row = self.rows[name]
            row.connect("notify::selected", self.on_combo_changed, name)
        quality.connect("notify::selected", self.on_quality_changed)

        overlay = Adw.SwitchRow()
        overlay.set_title("Performance overlay")
        overlay.set_subtitle("Show frame rate and frame time in the corner")
        overlay.set_active(self.env.get("NOCX_PERF_OVERLAY") == "1")
        group.add(overlay)
        self.rows["overlay"] = overlay

        intro = Adw.SwitchRow()
        intro.set_title("Skip the intro movie")
        intro.set_subtitle("Go straight to the menu. The other movies still play.")
        intro.set_active(self.env.get("NOCX_SKIP_INTRO") == "1")
        group.add(intro)
        self.rows["intro"] = intro

        antilag = Adw.SwitchRow()
        antilag.set_title("Anti-Lag 2")
        antilag.set_subtitle(
            "AMD only. Shortens the delay from a key press to the frame showing it. "
            "Needs frame generation off."
        )
        antilag.set_active(self.env.get("NOCX_ANTILAG2") == "1")
        group.add(antilag)
        self.rows["antilag"] = antilag

        page.add(self.advanced_group())
        self.update_tier_note()
        self.update_console_note()
        return page

    def advanced_group(self) -> Adw.PreferencesGroup:
        """Settings nobody measured. Kept out of the way but reachable.

        Texture detail is the real VRAM lever and is set by the card preset;
        it is here so a user can trade memory for sharpness themselves. Frame
        generation 3x/4x and the 30/40/60 caps were not measured on any card.
        """
        group = Adw.PreferencesGroup()
        group.set_title("Advanced")
        group.set_description(
            "Not measured. These change memory and frame pacing in ways that were "
            "not tested, so the recommended settings above are the ones with numbers "
            "behind them."
        )

        detail = Adw.ComboRow()
        detail.set_title("Texture detail")
        detail.set_model(Gtk.StringList.new(list(profiles.TEXTURE_DETAIL.values())))
        group.add(detail)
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
        versions = systeminfo.probe_versions()
        if versions.get("upscaler"):
            hardware.add(self.info_row("Upscalers offered", versions["upscaler"]))
        if versions.get("frame_generation"):
            hardware.add(self.info_row("Frame generation offered", versions["frame_generation"]))

        startup = Adw.PreferencesGroup()
        startup.set_title("Startup")
        startup.set_description("How the game prepares before the first frame.")
        page.add(startup)

        threads = Adw.ComboRow()
        threads.set_model(Gtk.StringList.new(list(profiles.PRELOAD_THREADS.values())))
        startup.add(threads)
        self.rows["threads"] = threads
        current = self.env.get("NOCX_PRELOAD_THREADS") or systeminfo.recommended_preload_threads()
        self.set_combo(threads, list(profiles.PRELOAD_THREADS), current, "6")
        threads.connect("notify::selected", self.on_combo_changed, "threads")

        language = Adw.ComboRow()
        language.set_model(Gtk.StringList.new(list(profiles.LANGUAGES.values())))
        startup.add(language)
        self.rows["language"] = language
        self.set_combo(language, list(profiles.LANGUAGES), self.env.get("NOCX_LANGUAGE"), "default")
        language.connect("notify::selected", self.on_combo_changed, "language")

        fsr4 = Adw.SwitchRow()
        fsr4.set_title("FSR 4 upscaling")
        fsr4.set_subtitle("Uses AMD's newer upscaler when the driver offers it")
        fsr4.set_active(self.env.get("FSR4_UPGRADE") == "1")
        startup.add(fsr4)
        self.rows["fsr4"] = fsr4

        audio = Adw.SwitchRow()
        audio.set_title("Audio thread priority")
        audio.set_subtitle("Asks the layer to raise the audio thread. Windows only.")
        audio.set_active(self.env.get("NOCX_XMA_PRIORITY") == "1")
        startup.add(audio)
        self.rows["audio"] = audio

        # The layer reads NOCX_PROMPTS at startup and has no "draw nothing"
        # mode: `xbox` keeps the title's own button icons, which is what
        # turning the keyboard hints off means here.
        hints = Adw.SwitchRow()
        hints.set_title("Keyboard button hints")
        hints.set_subtitle(
            "Show keyboard keys on the game's button prompts. "
            "Turn off to keep the title's own controller icons."
        )
        hints.set_active(self.env.get("NOCX_PROMPTS", "auto") in ("auto", "keyboard"))
        startup.add(hints)
        self.rows["hints"] = hints

        online = Adw.PreferencesGroup()
        online.set_title("Multiplayer")
        online.set_description(
            "sixm adds online play with servers and a server browser (F7 in game). "
            "It is a separate GPL-3.0 project, downloaded from github.com/traidy2222/sixm "
            "on first use and checked against its release checksums."
        )
        page.add(online)
        self.sixm_row = Adw.SwitchRow()
        self.sixm_row.set_title("Online multiplayer (sixm)")
        self.sixm_row.set_active(sixm.enabled(self.install.root))
        self.sixm_row.set_subtitle(self.sixm_subtitle())
        online.add(self.sixm_row)
        update = Adw.ActionRow()
        update.set_title("Update sixm")
        update.set_subtitle("sixm also updates itself in game with F8.")
        update_button = Gtk.Button(label="Check now")
        update_button.set_valign(Gtk.Align.CENTER)
        update_button.connect("clicked", self.on_sixm_update)
        update.add_suffix(update_button)
        online.add(update)

        files = Adw.PreferencesGroup()
        files.set_title("Files")
        files.set_description("Where the game is. Change this if the game is not in the default place.")
        page.add(files)
        page.add(self.game_folder_group())
        files.add(self.info_row("Settings", str(systeminfo.ENV_FILE)))
        if self.install.settings_ini:
            files.add(self.info_row("Game settings", str(self.install.settings_ini)))
        if self.install.root:
            files.add(self.info_row("Layer", str(self.install.root)))
        if self.install.exe:
            files.add(self.info_row("Game", str(self.install.exe)))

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
        group.add(
            self.info_row(
                "What this window is",
                "Settings for before the game starts. The F10 menu inside the game changes "
                "the same settings while it runs.",
            )
        )
        group.add(
            self.info_row(
                "Frame generation",
                "XeSS only. AMD's FSR frame generation is not offered on Linux: the provider "
                "withholds it without an AMD Windows driver, and mixing it with FSR 4 "
                "upscaling ghosts and breaks textures.",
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
        dialog = Gtk.FileChooserNative(
            title="Pick the folder that holds the game's files",
            action=Gtk.FileChooserAction.SELECT_FOLDER,
            transient_for=self.props.active_window,
            modal=True,
        )
        if self.install.exe is not None:
            dialog.set_current_folder(str(self.install.exe.parent))
        dialog.connect("response", self.on_folder_chosen)
        dialog.show()
        # Keep a reference: a FileChooserNative is freed when its last
        # reference goes, which would drop the dialog before it is answered.
        self._chooser = dialog

    def on_folder_chosen(self, dialog: Gtk.FileChooserNative, response: int) -> None:
        self._chooser = None
        if response != Gtk.ResponseType.ACCEPT:
            return
        folder = Path(dialog.get_file().get_path())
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
        """Show the chosen option in the row's title.

        A ComboRow only shows its selected text while the popover is open, so
        without this the row reads as an empty box and the user cannot tell
        what is set.
        """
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
        """Keep the explanatory subtitle, but append the current choice so the
        row always states what it is set to."""
        base = {
            "resolution": "Output size. Series X builds need 4K to stay stable.",
            "upscaler": "What sharpens the picture to your screen size",
            "mode": "How much of the output size the game actually renders",
            "framegen": "Extra frames drawn between the game's own. XeSS only.",
            "cap": "The game's clock steps in 1/30 s, so above 30 it runs fast.",
            "threads": "One thread pins a single core and makes the start slow.",
            "language": "Menu, overlay and advisor text",
            "texture": "Coarser textures free card memory. Each level down takes about three quarters of it.",
            "console": "What the game believes its hardware is.",
        }
        name = next((n for n, r in self.rows.items() if r is row), "")
        text = base.get(name, "")
        return f"{text}  —  set: {self._label_of(name, key)}" if text else f"set: {self._label_of(name, key)}"

    def _label_of(self, name: str, key: str) -> str:
        mapping = {
            "quality": profiles.QUALITY,
            "resolution": profiles.RESOLUTIONS,
            "upscaler": profiles.UPSCALERS,
            "mode": profiles.UPSCALE_MODES,
            "framegen": profiles.FRAME_GEN,
            "cap": profiles.FRAME_RATES,
            "threads": profiles.PRELOAD_THREADS,
            "language": profiles.LANGUAGES,
            "texture": profiles.TEXTURE_DETAIL,
            "console": profiles.CONSOLE,
        }.get(name, {})
        entry = mapping.get(key)
        if isinstance(entry, dict):
            return entry.get("label", key)
        return entry or key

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
            return "Requirements missing — see the Pre-Requirements tab."
        return f"Ready · {systeminfo.gpu_summary(self.gpu)}"

    # --- play gating -------------------------------------------------------

    def update_play(self) -> None:
        """Play is enabled only when both the game files and every blocking
        requirement are present."""
        enabled = self.install.ok and self.prereqs_ready
        # Recorded on every change, not once at startup: the page pushes
        # readiness asynchronously, so the final verdict is only known after
        # the checks have run.
        diag.record_gate(self.install.ok, self.prereqs_ready, enabled, self.launch_summary())
        busy = self.game is not None
        if self.play_button is not None:
            self.play_button.set_sensitive(enabled and not busy)
        if self.prepare_button is not None:
            self.prepare_button.set_sensitive(enabled and not busy)
        if self.status is not None and not self.status.get_text().startswith("Starting"):
            self.status.set_text(self.launch_summary())

    def on_prereqs_ready(self, ready: bool) -> None:
        """Called by the Pre-Requirements page after every check run."""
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
            # `xbox` is the layer's off state for prompts; `auto` lets it pick
            # keycaps when mouse and keyboard is on.
            "NOCX_PROMPTS": "auto" if self._switch("hints") else "xbox",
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
            dialog = Adw.MessageDialog(
                transient_for=self.window,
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

            def answered(dialog: Adw.MessageDialog, response: str) -> None:
                dialog.close()
                if response == "install":
                    self._run_install(data)

            dialog.connect("response", answered)
            dialog.present()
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
        if self.status:
            self.status.set_text(
                "First start of this build: making the game's pipelines, then it plays."
                if self.prepare_then_play
                else "Preparing: the game closes itself when its pipelines are made."
            )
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
        if self.prepare_label:
            self.prepare_label.set_text(
                prepare.describe(progress, elapsed, self.prepare_tracker.left_s(progress) if progress else (None, True))
            )

        exited = self.game.poll() is not None
        if progress is not None and progress.state == "done":
            prepare.mark(self.prepare_ident)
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
