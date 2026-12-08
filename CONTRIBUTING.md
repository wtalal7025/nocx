# Contributing

Thanks for helping. This document covers how to build, what to check before
you open a pull request, and the rules that keep measurements honest.

## Build

```bash
bash linux/build.sh --check-deps   # verify the toolchain first
bash linux/build.sh                # release build
bash linux/build.sh --diag         # with diagnostics
```

`build.sh` needs `cargo-xwin`, `clang-cl`, `lld-link`, `dxc`, and Rust 1.98.1
with the `x86_64-pc-windows-msvc` target. `--install-toolchain` installs the
missing Rust parts for you.

On Debian/Ubuntu: `apt install clang lld llvm`, then `cargo install cargo-xwin`
and a DXC release binary. Arch and Fedora package the same tools under their
own names — see the comments in `linux/build.sh`.

### The target directory trap

If `CARGO_TARGET_DIR` is set, the build succeeds but the `.exe` does **not**
land in `target/`, and `linux/run.sh` keeps using the previous build. Either
unset the variable, or copy the fresh binary into
`target/x86_64-pc-windows-msvc/release/nocx.exe`. A successful compile is not
the same as the game running the new code.

## Before you open a pull request

- The build completes with zero errors.
- Format the files you touched: `cargo fmt -- <your files>`. Do not run
  `cargo fmt` across the whole tree — it currently reports thousands of diffs
  in code merged from upstream, and a tree-wide reformat buries your change.
- `cargo clippy` — no new warnings.
- If you changed anything a player sees, run the game and read
  `~/.local/share/nocx/play.log`. Say what you observed, not what you expect.

## Reporting performance

Frame-rate claims need the whole chain, not one number. A report like
"40 fps" is not usable because it does not say which chain produced it.

Include all of this:

| Field | Example |
|---|---|
| Card and VRAM | RX 9070 XT, 16 GB |
| CPU cores | 12 logical |
| Output resolution | 2560x1440 |
| Upscaler and scale | FSR, 0.6667 |
| Frame generation | off |
| `NOCX_TEXTURE_DETAIL` | 0 |
| VRAM in use | 12.7 GB |
| Floor / typical / peak fps | 38 / 40–46 / 50 |
| Sample count | 16 samples, heavy scene |

Say which of floor, typical and peak each number is. A peak presented as a
floor is how the "35+ fps floor" claim got into our own notes and had to be
retracted.

**Measure on your own hardware and say so.** Only the 16 GB preset has been
measured. The 8 GB and 10–12 GB presets are calculated. If you own one of those
cards, a measurement is the most useful thing you can send.

## Things that will be rejected

- **Claims without a chain.** "Faster" with no configuration is not reviewable.
- **Frame generation on by default at 1440p output.** Measured as a net loss
  (25 fps floor against 38). It only helps at 4K output.
- **An Anti-Lag 2 toggle.** Anti-Lag is off by design whenever frame generation
  runs, so the switch would do nothing visible.
- **Setting `NOCX_RESOLUTION` to cut the pixel workload.** It changes the
  reported mode, not the back buffer, and the launcher warns it can assert.
- **"Undetected" or "safe from bans".** We do not make that claim and neither
  should a pull request.

## Code layout

| Path | Responsibility |
|---|---|
| `apps/nocx/` | Entry point and resolver wiring |
| `crates/nocx-gpu/` | Graphics: upscalers, shader replacement, ray tracing |
| `crates/nocx-hle/` | High-level emulation: audio, input, storage, movies |
| `linux/` | Build, setup and run scripts |
| `shaders/` | Shader sources |

Keep each file to one responsibility. If a file passes a thousand lines, split
the piece you are touching into its own module rather than growing it.

## Naming

The tree is `nocx` throughout — `nocx-` crate prefix, `NOCX_` environment
variables, `nocx.exe`. The upstream names were renamed during the merge;
`grep -rniE '\bjaxe\b|\blarp\b' crates/ apps/` returns zero and should stay
that way.
