"""Graphics profiles and the settings each one writes.

Two layers are written on Play:

1. `linux.env`  - the compatibility layer's own options (upscaler, frame
   generation, pre-warm threads). These are environment variables; the layer
   reads them at start.
2. `settings.ini` - the title's graphics settings under `[picture]`. The
   console build has no menu for these, so the layer exposes them.

A value of `default` in settings.ini means "leave the title's own value
alone". An env var that sets the same thing wins over settings.ini, so the
profiles set the env var and clear the ini key where they overlap.
"""

from __future__ import annotations

# --- Console profiles -------------------------------------------------------
# Series X is the reference picture. Series S is the cheaper one. Profile is
# what we measure and recommend for a desktop card: our own upscaler at
# native size with the title's anti-aliasing only, no ray tracing.
#
# The console model is not a quality preset. It is what the title believes its
# hardware is, and the title sizes its own memory from it
# (`crates/nocx-gpu/src/console.rs` `title_memory`, which
# `crates/nocx-hle/src/modules/xmem.rs` turns into the limit it reports).
# A card that cannot back the Series X figure must not be told it has it.

CONSOLE_PROFILES = {
    "profile": "Profile",
    "series_x": "Series X",
    "series_s": "Series S",
}

# What each console model asks of the card, and what it reports to the title.
# Both figures are read from `crates/nocx-gpu/src/console.rs`, not chosen here.
CONSOLE = {
    "series_x": {
        "label": "Xbox Series X",
        # `title_memory()` GPU-optimal, the part of the reported limit that
        # the card's own memory has to back.
        "gpu_optimal_mib": 10 * 1024,
        "blurb": "Full 4K picture. Needs a card with 10 GB of memory or more.",
        # A Series X build allocates a fixed 4K back buffer and can assert
        # below that, so the output stays at the game's own 4K default.
        "resolution": "default",
    },
    "series_s": {
        "label": "Xbox Series S",
        "gpu_optimal_mib": 0,
        "blurb": "1080p picture for cards with less than 10 GB of memory.",
        # `display_size()` in `crates/nocx-gpu/src/dxgi.rs` reports 3840x2160
        # unless NOCX_RESOLUTION says otherwise, whatever the console model
        # is. Without this, choosing Series S would still report a 4K display
        # and cost exactly what Series X costs. 1080p is also the size stock
        # Series S needs no UI memory pool patch for (`apps/nocx/src/hooks.rs`).
        "resolution": "1920x1080",
    },
}

# The GPU-optimal memory Series X tells the title it has, in MB. A card with
# less than this cannot back the claim.
SERIES_X_GPU_OPTIMAL_MB = CONSOLE["series_x"]["gpu_optimal_mib"]


def console_for_vram(vram_mb: int) -> str | None:
    """The console model a card of `vram_mb` should run as, or None.

    The boundary is the layer's own number: Series X reports 10 GiB of
    GPU-optimal memory to the title, and a card below that cannot hold it.

    `None` means "not known" and is not the same as "smallest". `vram_mb` is
    0 when the card's memory could not be read, and picking Series S for an
    unreadable card would quietly downgrade every user whose driver does not
    report memory. Callers must leave the choice to the user when it is None.
    """
    if vram_mb <= 0:
        return None
    return "series_x" if vram_mb >= SERIES_X_GPU_OPTIMAL_MB else "series_s"


def console_note(key: str) -> str:
    """One line on why a model is the right one for this card."""
    entry = CONSOLE.get(key)
    if entry is None:
        return ""
    if key == "series_x":
        return (
            f"The game is told it has {SERIES_X_GPU_OPTIMAL_MB // 1024} GB of card memory "
            "for its own use and renders at 4K. On a card with less, it asks for memory "
            "the card does not have."
        )
    return (
        "The game is told it has 8 GB of card memory and renders at 1080p. "
        "Use this on a card with less than 10 GB, or on any card that struggles at 4K."
    )

# Quality presets a non-technical user picks by name. Each maps to concrete
# env + ini values. `fps_note` is shown in the launcher so the choice is
# informed rather than a guess.
QUALITY = {
    "performance": {
        "label": "Performance",
        "blurb": "Fastest. Lowest detail, renders at half size.",
        "fps_note": "highest frame rate",
        "env": {
            "NOCX_UPSCALER": "fsr",
            "NOCX_UPSCALER_SCALE": "0.5",
            "NOCX_FRAME_GENERATION": "off",
            "NOCX_XESS_FG": "0",
            "NOCX_PRELOAD_THREADS": "6",
        },
        "ini": {
            "texture_detail": "1 level down",
            "lod_scale": "0.5",
            "grass_lod": "0.5",
            "small_cull_threshold": "2",
            "volumetrics_quality": "medium",
            "directional_shadow_quality": "medium",
            "reflection_quality": "medium",
            "particle_quality": "medium",
            "hair_gpu_memory_budget": "medium",
            "texture_streaming_quality": "medium",
        },
    },
    "balanced": {
        "label": "Balanced",
        "blurb": "Good picture and speed. The recommended choice.",
        "fps_note": "recommended",
        "env": {
            "NOCX_UPSCALER": "fsr",
            "NOCX_UPSCALER_SCALE": "0.5",
            "NOCX_FRAME_GENERATION": "off",
            "NOCX_XESS_FG": "2",
            "NOCX_PRELOAD_THREADS": "6",
        },
        "ini": {
            "texture_detail": "default",
            "lod_scale": "default",
            "grass_lod": "default",
            "small_cull_threshold": "default",
        },
    },
    "quality": {
        "label": "Quality",
        "blurb": "Sharper picture. Renders at two thirds size, costs frame rate.",
        "fps_note": "lower frame rate",
        "env": {
            "NOCX_UPSCALER": "fsr",
            "NOCX_UPSCALER_SCALE": "0.6667",
            "NOCX_FRAME_GENERATION": "off",
            "NOCX_XESS_FG": "2",
            "NOCX_PRELOAD_THREADS": "6",
        },
        "ini": {},
    },
    "ultra": {
        "label": "Ultra",
        "blurb": "Full detail at native size. Needs a strong card.",
        "fps_note": "lowest frame rate",
        "env": {
            "NOCX_UPSCALER": "fsr",
            "NOCX_UPSCALER_SCALE": "1.0",
            "NOCX_FRAME_GENERATION": "off",
            "NOCX_XESS_FG": "2",
            "NOCX_PRELOAD_THREADS": "6",
        },
        "ini": {},
    },
}

# --- VRAM tiers ------------------------------------------------------------
# Measured on a 16 GB RX 9070 XT. Only the 16 GB row is measured; the 8 and
# 12 GB rows are derived from the same measurements plus the texture-memory
# rule, and say so. `measured` is what the launcher shows so a user is never
# told a number nobody measured.

VRAM_TIERS = {
    "8": {
        "label": "8 GB card",
        "blurb": "For 8 GB cards. Coarser textures, 1440p output, no frame generation.",
        "measured": False,
        "note": (
            "Not measured on an 8 GB card. Built from the 16 GB measurements plus "
            "the texture rule: two levels down takes about three quarters off the "
            "nearest textures' memory."
        ),
        "env": {
            "NOCX_RESOLUTION": "2560x1440",
            "NOCX_UPSCALER": "fsr",
            "NOCX_UPSCALER_SCALE": "0.6667",
            "NOCX_XESS_FG": "0",
            "NOCX_TEXTURE_DETAIL": "2",
            "NOCX_PRELOAD_THREADS": "6",
        },
    },
    "12": {
        "label": "10-12 GB card",
        "blurb": "For 10-12 GB cards. Textures one level down, 1440p output, no frame generation.",
        "measured": False,
        "note": (
            "Not measured on a 10-12 GB card. Built from the 16 GB measurements "
            "plus the texture rule: one level down takes about three quarters off "
            "the nearest textures' memory."
        ),
        "env": {
            "NOCX_RESOLUTION": "2560x1440",
            "NOCX_UPSCALER": "fsr",
            "NOCX_UPSCALER_SCALE": "0.6667",
            "NOCX_XESS_FG": "0",
            "NOCX_TEXTURE_DETAIL": "1",
            "NOCX_PRELOAD_THREADS": "6",
        },
    },
    "16": {
        "label": "16 GB or more",
        "blurb": "For 16 GB and larger cards. Full textures, 1440p output, no frame generation.",
        "measured": True,
        "note": (
            "Measured on an RX 9070 XT (16 GB): 38 fps floor, 40-46 typical, 50 peak "
            "at 1440p output with frame generation off."
        ),
        "env": {
            "NOCX_RESOLUTION": "2560x1440",
            "NOCX_UPSCALER": "fsr",
            "NOCX_UPSCALER_SCALE": "0.6667",
            "NOCX_XESS_FG": "0",
            "NOCX_TEXTURE_DETAIL": "0",
            "NOCX_PRELOAD_THREADS": "6",
        },
    },
}

# The tier a card belongs to, from its reported VRAM in MB.
def vram_tier(vram_mb: int) -> str:
    gb = vram_mb / 1024
    if gb >= 15:
        return "16"
    if gb >= 9.5:
        return "12"
    return "8"
# Upscaler choices. `off` hands the picture back to the title, which renders
# at two thirds of the output size with its own upscaler.
UPSCALERS = {
    "fsr": "FSR (AMD)",
    "xess": "XeSS (Intel)",
    "dlss": "DLSS (NVIDIA)",
    "off": "Off (the game's own)",
}

# Upscaler modes: render size as a fraction of the output size.
UPSCALE_MODES = {
    "1.0": "Native (sharpest, slowest)",
    "0.6667": "Quality",
    "0.58": "Balanced",
    "0.5": "Performance (fastest)",
}

# Texture detail: streamed textures coarser than the title asks for. Each
# level down takes about three quarters off the nearest textures' memory on
# the card (`settings.rs`, "Texture detail"). This is the real VRAM lever.
# Env value is the number, not the name.
TEXTURE_DETAIL = {
    "0": "Full (needs 16 GB)",
    "1": "1 level down (12 GB)",
    "2": "2 levels down (8 GB)",
}

# Frame generation. XeSS only: FSR's frame generation is not offered on this
# host (see README) and pairing FSR 4 upscaling with FSR 3.1 frame generation
# produces ghosting and broken textures.
#
# MEASURED at 1440p output: FG is a NET LOSS. With 1440p out / 0.6667 / 1712x960
# render, FG on gave a 25 fps floor and 29-30 typical; FG off gave a 38 fps
# floor and 40-46 typical, 50 peak. The real frame is already cheap enough at
# 1440p that interpolation plus pacing costs more than it saves.
# FG only pays off at 4K output, where the base frame is expensive (24 fps
# without it). So the preset's FG default depends on the output resolution.
FRAME_GEN = {
    "0": "Off",
    "2": "XeSS 2x (doubles the shown frame rate)",
    "3": "XeSS 3x",
    "4": "XeSS 4x",
}

# Output resolution. `default` is required for Series X builds: the title
# allocates a fixed 4K back buffer arena and can assert below that.
RESOLUTIONS = {
    "default": "Game default (4K, safest)",
    "3840x2160": "4K - 3840x2160",
    "2560x1440": "1440p - 2560x1440",
    "1920x1080": "1080p - 1920x1080",
    "1664x936": "936p - 1664x936",
    "1280x720": "720p - 1280x720",
}

# Frame-rate cap. The title's game clock steps in 1/30 s, so above 30 the
# simulation runs fast; 30 is the only cap that keeps the game at its
# intended speed.
FRAME_RATES = {
    "default": "Game default",
    "30": "30 (the game's own speed)",
    "40": "40",
    "60": "60 (the game runs fast)",
    "0": "Uncapped",
}

# Pre-warm threads: how many CPU threads compile shader pipelines before the
# first frame. 1 pins a single core and was the cause of the 24 fps start.
PRELOAD_THREADS = {
    "1": "1 thread (slow start)",
    "2": "2 threads",
    "4": "4 threads",
    "6": "6 threads (recommended)",
    "8": "8 threads",
}

# Button prompts (NOCX_PROMPTS). `xbox` from older launchers reads as controller.
PROMPTS = {
    "auto": "Auto (follows the device you use)",
    "keyboard": "Keyboard keys",
    "controller": "Controller buttons",
    "off": "Off (no button icons)",
}

LANGUAGES = {
    "default": "Game default",
    "en": "English",
    "de": "Deutsch",
    "fr": "Français",
    "pl": "Polski",
    "tr": "Türkçe",
    "zh-CN": "简体中文",
    "zh-TW": "繁體中文",
}

# Env keys the launcher owns. Anything else in linux.env is left untouched.
OWNED_ENV = (
    "NOCX_UPSCALER",
    "NOCX_UPSCALER_SCALE",
    "NOCX_FRAME_GENERATION",
    "NOCX_XESS_FG",
    "NOCX_PRELOAD_THREADS",
    "NOCX_RESOLUTION",
    "NOCX_FRAME_RATE",
    "NOCX_CONSOLE",
    "FSR4_UPGRADE",
    "FSR4_WATERMARK",
    "NOCX_XMA_PRIORITY",
    "NOCX_PERF_OVERLAY",
    "NOCX_SKIP_INTRO",
    "NOCX_ANTILAG2",
    "NOCX_PROMPTS",
)

# The same options as settings.ini keys, for the ones that exist there. The
# launcher writes `default` to these so the env var is the single source and
# the two can never disagree.
INI_MIRROR = (
    "upscaler",
    "upscaler_mode",
    "frame_generation",
    "frame_generator",
    "resolution",
    "frame_rate",
    "scaling_mode",
)

# The section a preset's own graphics keys live in. They are the title's
# fields whose effect on this host is not known (`Page::Untested` in
# `nocx-game/src/settings.rs`), which the layer writes under `[untested]`.
# Writing them under `[picture]` would put them where the layer does not
# read them.
PRESET_INI_SECTION = "untested"

# Preset ini keys that must NOT be written, because an env var of the same
# setting already wins over the file (`file.rs` says so in the key's own
# comment: "NOCX_TEXTURE_DETAIL wins over it."). Writing the ini key as well
# would leave two sources for one setting, and the ini one would be dead.
PRESET_INI_SKIP = ("texture_detail",)
