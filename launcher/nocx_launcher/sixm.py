"""sixm, online multiplayer with servers and a server browser (F7).

sixm is GPL-3.0 (github.com/traidy2222/sixm) and is not shipped with the
layer: it is fetched on first use from its newest release that carries
`sixm_host.dll` and `sixm.dll`, each checked against the release's
`SHA256SUMS.txt` (or GitHub's own digest where the sums do not list it),
and kept in the data folder. It is in the layer's `mods` folder only while
the option is on: the layer loads `mods/*.dll` (`apps/nocx/src/mods.rs`),
which loads `sixm_host.dll`, which loads `mods/sixm/sixm.dll`. sixm updates
itself in game (F8); a newer `sixm.dll` it wrote there is kept.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import urllib.request
from pathlib import Path

from . import prepare, systeminfo

REPO = "traidy2222/sixm"
STORE = systeminfo.DATA_DIR / "sixm"
# Relative to a `mods` folder.
FILES = ("sixm_host.dll", "sixm/sixm.dll")
_HEADERS = {"User-Agent": "nocx-launcher", "Accept": "application/vnd.github+json"}


def version() -> str | None:
    try:
        return (STORE / "version.txt").read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def have() -> bool:
    return all((STORE / "mods" / f).is_file() for f in FILES)


def mods_dir(root: Path | None) -> Path | None:
    """The `mods` folder beside the layer exe `linux/run.sh` starts."""
    exe = prepare.nocx_exe(root)
    return exe.parent / "mods" if exe else None


def enabled(root: Path | None) -> bool:
    mods = mods_dir(root)
    return bool(mods and (mods / "sixm_host.dll").is_file())


def _get(url: str, timeout: int) -> bytes:
    request = urllib.request.Request(url, headers=_HEADERS)
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (fixed https host)
        return response.read()


def fetch(fresh: bool = False) -> str:
    """Download the newest release into `STORE` if it is not there yet.
    Returns its tag, or raises with a reason. Blocking: call off the UI thread."""
    releases = json.loads(_get(f"https://api.github.com/repos/{REPO}/releases?per_page=40", 20))
    client = next(
        (
            r
            for r in releases
            if not r.get("prerelease")
            and not r.get("draft")
            and {"sixm.dll", "sixm_host.dll"} <= {a["name"] for a in r.get("assets", [])}
        ),
        None,
    )
    if client is None:
        raise RuntimeError("no sixm release with sixm.dll and sixm_host.dll")
    tag = client["tag_name"]
    if have() and version() == tag and not fresh:
        return tag
    assets = {a["name"]: a for a in client["assets"]}
    sums: dict[str, str] = {}
    if "SHA256SUMS.txt" in assets:
        text = _get(assets["SHA256SUMS.txt"]["browser_download_url"], 60).decode("utf-8", "replace")
        for line in text.splitlines():
            m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(\S+)$", line.strip())
            if m:
                sums[m.group(2)] = m.group(1).lower()
    with tempfile.TemporaryDirectory(prefix="nocx-sixm-") as tmp:
        staged = Path(tmp) / "mods"
        (staged / "sixm").mkdir(parents=True)
        for rel in FILES:
            name = Path(rel).name
            data = _get(assets[name]["browser_download_url"], 300)
            want = sums.get(name)
            digest = assets[name].get("digest") or ""
            if not want and digest.startswith("sha256:"):
                want = digest[7:].lower()
            if not want:
                raise RuntimeError(f"{name} has no checksum to check it against")
            if hashlib.sha256(data).hexdigest() != want:
                raise RuntimeError(f"{name} does not match its checksum")
            (staged / rel).write_bytes(data)
        STORE.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(STORE / "mods", ignore_errors=True)
        shutil.copytree(staged, STORE / "mods")
    (STORE / "version.txt").write_text(tag + "\n", encoding="utf-8")
    return tag


def switch(root: Path | None, on: bool) -> None:
    """Put sixm into the layer's `mods` folder, or take its host out (its
    settings and logs there stay). On needs [`fetch`] first."""
    mods = mods_dir(root)
    if mods is None:
        raise RuntimeError("the layer's nocx.exe was not found")
    host = mods / "sixm_host.dll"
    if not on:
        host.unlink(missing_ok=True)
        return
    if not have():
        raise RuntimeError("sixm is not downloaded yet")
    for rel in FILES:
        source, target = STORE / "mods" / rel, mods / rel
        # sixm's own in-game update writes a newer sixm.dll: that one stays.
        if rel == "sixm/sixm.dll" and target.is_file() and target.stat().st_mtime > source.stat().st_mtime:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
