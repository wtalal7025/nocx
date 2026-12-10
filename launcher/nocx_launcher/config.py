"""Read and write the two config files without destroying their comments.

`linux.env` and `settings.ini` both carry long explanatory comments that the
upstream author wrote. A naive rewrite would delete them, so every write here
is a line-level edit: a key that already exists has its value replaced in
place, a new key is appended to its section, and every other line is copied
through byte for byte.

Writes are atomic: the new content goes to a temporary file in the same
directory, then replaces the original. A crash mid-write leaves the old file
intact.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path

# `KEY="value"` or `KEY=value` in a shell env file.
_ENV_LINE = re.compile(r"^(\s*)([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
# `key = value` in an ini file.
_INI_LINE = re.compile(r"^(\s*)([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_INI_SECTION = re.compile(r"^\s*\[([^\]]+)\]\s*$")


def _atomic_write(path: Path, text: str) -> None:
    """Replace `path` with `text`, keeping the original mode and leaving no
    half-written file behind if anything fails partway."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        # mkstemp creates 0600; the original may be group-writable, which
        # matters when another user runs the game from this prefix.
        try:
            shutil.copymode(path, tmp)
        except OSError:
            os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _unquote(raw: str) -> str:
    """Strip a trailing comment and the surrounding quotes from an env value."""
    value = raw.strip()
    if value.startswith('"'):
        end = value.find('"', 1)
        return value[1:end] if end > 0 else value[1:]
    if value.startswith("'"):
        end = value.find("'", 1)
        return value[1:end] if end > 0 else value[1:]
    # Unquoted: a `#` starts a comment only when preceded by whitespace.
    match = re.search(r"\s#", value)
    return value[: match.start()].strip() if match else value


class EnvFile:
    """A shell-style env file whose comments survive edits."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def get(self, key: str, default: str | None = None) -> str | None:
        for line in self.lines:
            match = _ENV_LINE.match(line)
            if match and match.group(2) == key:
                return _unquote(match.group(3))
        return default

    def all(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for line in self.lines:
            match = _ENV_LINE.match(line)
            if match:
                out[match.group(2)] = _unquote(match.group(3))
        return out

    def set(self, key: str, value: str | None) -> None:
        """Set `key`. `None` comments the line out, which is how the env file
        already expresses "leave unset" - that keeps the explanation next to
        the key instead of deleting it."""
        new_line = f'{key}="{value}"' if value is not None else f"# {key}="
        for index, line in enumerate(self.lines):
            match = _ENV_LINE.match(line)
            if match and match.group(2) == key:
                self.lines[index] = new_line
                return
        self.lines.append(new_line)

    def save(self) -> None:
        _atomic_write(self.path, "\n".join(self.lines) + "\n")


class IniFile:
    """An ini file whose comments and layout survive edits."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def _find(self, key: str, section: str | None) -> tuple[int, str] | None:
        current = None
        for index, line in enumerate(self.lines):
            header = _INI_SECTION.match(line)
            if header:
                current = header.group(1)
                continue
            match = _INI_LINE.match(line)
            if match and match.group(2) == key and (section is None or current == section):
                return index, match.group(3).strip()
        return None

    def get(self, key: str, section: str | None = None, default: str | None = None) -> str | None:
        found = self._find(key, section)
        return found[1] if found else default

    def set(self, key: str, value: str, section: str = "picture") -> None:
        found = self._find(key, section)
        if found:
            self.lines[found[0]] = f"{key} = {value}"
            return
        # The key is in another section. Appending a second copy here would
        # make the layer's parser take the later line (`rposition`) and so
        # override the section that owns the key - the reason a preset key is
        # never written twice. Refuse instead of creating a duplicate.
        elsewhere = self._find(key, None)
        if elsewhere is not None:
            raise ValueError(
                f"{key} is in another section of {self.path.name}; "
                f"writing it under [{section}] would duplicate it"
            )
        # Key absent from this build's file: append it under its section so a
        # newer layer option is still settable.
        insert_at = len(self.lines)
        current = None
        for index, line in enumerate(self.lines):
            header = _INI_SECTION.match(line)
            if header:
                if current == section:
                    insert_at = index
                    break
                current = header.group(1)
        if current != section:
            self.lines.extend(["", f"[{section}]", f"{key} = {value}"])
        else:
            self.lines.insert(insert_at, f"{key} = {value}")

    def save(self) -> None:
        _atomic_write(self.path, "\n".join(self.lines) + "\n")
