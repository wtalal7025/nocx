"""Read the 100% checklist and the achievements out of the title's own saves.

Every story save carries both: the title's 54 achievements, each with a done
flag, and the stat `totalprogressmade`, which has one row per line of the
100% checklist. So no mod and no running game are needed, and what the player
did before opening this page counts.

A story save is `saves/<user>/<guid>/SARC<slot>~<hash>/v<n>/0`:

- a 368-byte header: `ASAV`, the save's date (Unix) at 0x20, its name in
  UTF-16 at 0x28;
- the body: AES-256-CTR, then one LZ4 block, then `JSAV`: an index and a JSON
  document whose keys are hashes;
- a 32-byte signature.

The format and the hash names were worked out by the community:
NotHGM/gta6-hash-database, Stenda-Group/LeonidaSaveEditor and
Sumo1433/SumoNoir-Achievements, all MIT.

Nothing here writes to a save, and nothing here raises: a save that cannot be
read is skipped and named in `Report.problems`.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import json
import struct
from dataclasses import dataclass, field
from pathlib import Path

HEADER = 368
SIGNATURE = 32
# The same for every copy of the title, published with the format.
KEY = bytes.fromhex("76a15074d1daeea87a1d19efac61e8bab3cce5a19658c5f5cb998d2261919eb2")
COUNTER = bytes.fromhex("6370edc3c58aa56eaac4550b68556e06")
# A decoded save is about 1.5 MB. Anything far past that is not one.
MAX_BODY = 64 << 20

# Keys of the JSON document, as the title hashes them.
CHALLENGES = "$0x3000010d"
CHALLENGE_SETS = "$0x0d01aa6b"
SET_ID = "$0xe3232852"
SET_ITEMS = "$0x272d68ad"
ACHIEVEMENT_SET = "0x348d4be2"
IS_COMPLETE = "$0x5b6d61b8"
PARAMETERS = "$0xb7440b46"
SCORE = "$0x7f35e4f5"
STATS = "$0x0635cbd9"
STAT_NAMES = "$0x50983a95"
STAT_SUBJECTS = "$0x592f1d24"
STAT_OWNERS = "$0xe93457ea"
ROW_NAME = "$0x92f37a48"
ROW_SUBJECT = "$0x4d20ff5b"
ROW_OWNER = "$0x46be9d78"
ROW_VALUE = "$0x450ce2f0"
TOTAL_PROGRESS = 0xD3526971  # totalprogressmade
STORY = 0x5B5EEFFE  # story000


@dataclass(frozen=True)
class Goal:
    """One line of the checklist. `worth` is its share of the 100%; `need` is
    0 for the story, which the title only keeps as a percentage."""

    row: int
    icon: str
    label: str
    name: str
    need: int
    worth: int
    money: bool = False


# In the game's own order. The `worth` column adds up to 100.
CHECKLIST = (
    Goal(0xAE6E9C22, "story", "Story", "Story", 0, 50),
    Goal(0x9CF7E52D, "optional", "Optional", "Optional tasks", 101, 6),
    Goal(0x336165A1, "gangs", "Gangs", "Gang operations cleared", 39, 3),
    Goal(0xFF8E60AB, "bank", "Banks", "Bank jobs", 22, 2),
    Goal(0x394A10CC, "loan", "Loans", "Payday loan jobs", 7, 2),
    Goal(0x03DB1CA3, "smash", "Smash & grab", "Smash 'n' grabs", 34, 2),
    Goal(0x9FD5C77F, "stickup", "Stick ups", "Stick ups", 50, 2),
    Goal(0x986F9D9B, "drugs", "Narcotics", "Narcotics fenced", 100_000, 2, True),
    Goal(0x830D57D1, "jewel", "Jewelry", "Jewelry fenced", 100_000, 2, True),
    Goal(0xF2100F6E, "bills", "Marked bills", "Marked bills fenced", 250_000, 2, True),
    Goal(0x7AEE1FA5, "vault", "Vaults", "Bank vaults hit", 8, 2),
    Goal(0x45D2D4C4, "fence", "Cars fenced", "Vehicles fenced", 200_000, 2, True),
    Goal(0x064B814A, "treasure", "Kenton", "Kenton sets", 5, 1),
    Goal(0x09055145, "cards", "Card sets", "Collectible card sets", 15, 1),
    Goal(0x3854E2D1, "waink", "WAiNK", "WAiNK locations", 100, 1),
    Goal(0x3C1FF692, "underwater", "Underwater", "Underwater discoveries", 33, 1),
    Goal(0xA224761E, "mags", "Reading", "Magazines, books and comics", 30, 1),
    Goal(0xE07DDDC2, "meditation", "Meditation", "Meditation spots", 15, 1),
    Goal(0x66D7B9DD, "flamingo", "Flamingos", "Cocaine flamingos", 100, 1),
    Goal(0x69ED6ABB, "playlists", "Playlists", "Unique playlists", 2, 1),
    Goal(0x8B41AF94, "styles", "Styles", "Styles discovered", 70, 1),
    Goal(0xD70BB3FC, "races", "Races", "Unique races won", 30, 1),
    Goal(0x785B43AA, "racegold", "Race golds", "Race challenge golds", 10, 1),
    Goal(0x3568F5FE, "range", "Range golds", "Shooting range golds", 42, 1),
    Goal(0xE92206E3, "arcade", "Video games", "Video games played", 4, 1),
    Goal(0xDA956BAB, "pool", "Pool", "Pool opponents beaten", 5, 1),
    Goal(0xEF2D00A2, "golf", "Mini golf", "Mini golf courses", 2, 1),
    Goal(0x57682BAB, "hoops", "Hoops", "Basketball hoops", 90, 1),
    Goal(0xED95C41D, "drones", "Drones", "Drone time trials", 42, 1),
    Goal(0x0A1A8FE7, "stunts", "Stunts", "Stunts", 300, 1),
    Goal(0xA1A4B648, "challenges", "Challenges", "Challenges", 70, 1),
    Goal(0xA49F352B, "decks", "Targets", "Bret's target decks", 15, 1),
    Goal(0x7FDAF325, "vehicles", "Vehicles", "Vehicles scanned", 200, 1),
    Goal(0x7F85CC27, "weapons", "Weapons", "Standard weapons found", 50, 1),
    Goal(0xE759C3F0, "animals", "Animals", "Animals studied", 100, 1),
)


@dataclass(frozen=True)
class Achievement:
    """`points` is its gamerscore; the 54 add up to 1000. A `hidden` one would
    give the story away, so its text waits until it is done. `counts` is
    (checklist row, the checklist's goal, this goal); `score` is the goal of
    one that keeps its own count in the save."""

    title: str
    points: int
    text: str
    hidden: bool = False
    counts: tuple[int, int, int] | None = None
    score: int = 0


# In the order of their ids, 1 to 54, which is also the order in the save.
ACHIEVEMENTS = (
    Achievement("Just Like Paradise", 5, "Finish the first mission.", hidden=True),
    Achievement("Paradise Lost", 20, "Finish chapter 1.", hidden=True),
    Achievement("T**s Ass Drug Money", 20, "Finish chapter 2.", hidden=True),
    Achievement("Vice City, Baby!", 20, "Finish chapter 3.", hidden=True),
    Achievement("Top Of The World, Ma", 20, "Finish chapter 4.", hidden=True),
    Achievement("You Gotta Know When to Get Off", 50, "Finish the story.", hidden=True),
    Achievement("Trust", 10, "Finish Breakfast Run.", hidden=True),
    Achievement("Break the Bank", 25, "Finish The Cartel Heist.", hidden=True),
    Achievement("Family Matters", 15, "Finish Child's Play.", hidden=True),
    Achievement("DWNFALL", 15, "Finish Headliners.", hidden=True),
    Achievement("Hi-Jacked", 25, "Finish VCIA Takedown.", hidden=True),
    Achievement("Snow Storm", 25, "Finish Operation Savage Glory.", hidden=True),
    Achievement("A Long Road", 100, "Complete 100% of the game."),
    Achievement("Cunning Stunts", 40, "Land 250 stunts.", counts=(0x0A1A8FE7, 300, 250)),
    Achievement("Master of None", 20, "Try every kind of activity."),
    Achievement("The Shootist", 40, "Win gold in every shooting range challenge.", counts=(0x3568F5FE, 42, 42)),
    Achievement("Top Fun", 15, "Win a Top Fun drone race at each location."),
    Achievement("Earn Cash, Not Kudos", 20, "Win 20 different races.", counts=(0xD70BB3FC, 30, 20)),
    Achievement("Baited My Tackle", 10, "Beat Cal at fishing.", hidden=True),
    Achievement("Stick Fiddler", 10, "Beat an arcade game."),
    Achievement("Road to Rehabilitation", 15, "Finish Andy's missions.", hidden=True),
    Achievement("This Was No Boat Accident", 15, "Finish Kenton's missions.", hidden=True),
    Achievement("The Lone Rider", 15, "Finish Billy's missions.", hidden=True),
    Achievement("Strangers & Freaks", 30, "Finish the stories of 8 strangers."),
    Achievement("Supply & Demand", 20, "Finish Randy's missions.", hidden=True),
    Achievement("Spin On This!", 15, "Finish Tyrone's missions.", hidden=True),
    Achievement("Positive Mental Attitude", 10, "Meditate at every spot.", counts=(0xE07DDDC2, 15, 15)),
    Achievement("Fair Game", 15, "Hunt a unique animal for Bret."),
    Achievement("Don't Touch My Deck", 30, "Complete 3 card sets.", counts=(0x09055145, 15, 3)),
    Achievement("You WAiNKer!", 30, "Use WAiNK at 100 locations.", counts=(0x3854E2D1, 100, 100)),
    Achievement("One Last Thing", 5, "Complete 50 challenges.", counts=(0xA1A4B648, 70, 50)),
    Achievement("Hot Together", 20, "Lose a 4-star wanted level with your partner."),
    Achievement("Retail Therapy", 20, "Rob 3 stores in a row with your partner while wanted."),
    Achievement("Whip It Good", 20, "Scan 100 vehicles.", counts=(0x7FDAF325, 200, 100)),
    Achievement("Gunslinger", 10, "Take down 5 enemies in one Combat Focus."),
    Achievement("Catch Me If You Can", 10, "Take off from VCIA without permission.", hidden=True),
    Achievement("Challenging Tank", 10, "Something with a Rhino tank.", hidden=True),
    Achievement("Sneakthief", 10, "Rob a jewelry store unseen."),
    Achievement("Maximum Withdrawal", 40, "Rob 5 bank vaults and get away.", counts=(0x7AEE1FA5, 8, 5)),
    Achievement("A Classic Blitz Play", 10, "Rob an armored truck and get away."),
    Achievement("The Goodtime State", 20, "Explore all of Leonida."),
    Achievement("Pest Control", 20, "Rob an operation of every gang."),
    Achievement("In The Beginning…", 5, "Have a cocktail overlooking Ocean Beach.", hidden=True),
    Achievement("Capital Offense", 5, "Leave a car showroom the classic way.", hidden=True),
    Achievement("Let's Go Bowling", 5, "Something at the Kolt & Associates bowling alley.", hidden=True),
    Achievement("Personal Best", 5, "Something the two of them do.", hidden=True),
    Achievement("Actions Speak Louder", 5, "Make choices, good or bad.", hidden=True, score=500),
    Achievement("Bad Luck, I Guess", 5, "It works the second time.", hidden=True),
    Achievement("The Truth Is Out There", 5, "Something very strange.", hidden=True),
    Achievement("Ten Pin", 5, "Land a melee hit while driving past.", hidden=True),
    Achievement("Dime on the Dollar", 20, "Launder $250,000 in marked bills.", counts=(0xF2100F6E, 250_000, 250_000)),
    Achievement("Treat Yo Self", 15, "Spend $100,000 in stores."),
    Achievement("Little Boxes", 15, "Buy every garage."),
    Achievement("On the Spot", 15, "Register 10 vehicles in the Scooter Bros app.", score=10),
)
A_LONG_ROAD = 12  # its progress is the whole checklist's


@dataclass
class Save:
    """What one story save says."""

    name: str
    when: int
    done: frozenset[int]  # indexes into ACHIEVEMENTS
    shares: dict[int, float]  # checklist row -> percent done; 0 is the total
    scores: dict[int, int]  # index into ACHIEVEMENTS -> its own count


@dataclass
class Report:
    """Every save together: an achievement is done if any save has it, the
    checklist is the newest save's."""

    newest: Save | None = None
    unlocked: dict[int, int] = field(default_factory=dict)  # index -> Unix time
    problems: list[str] = field(default_factory=list)


def _libcrypto() -> ctypes.CDLL:
    """OpenSSL's library. Python's own `ssl` is built on it, so it is there
    without adding a dependency."""
    for name in (ctypes.util.find_library("crypto"), "libcrypto.so.3", "libcrypto.so.1.1"):
        if name:
            try:
                return ctypes.CDLL(name)
            except OSError:
                continue
    raise ValueError("OpenSSL's libcrypto was not found")


def _decrypt(data: bytes) -> bytes:
    lib = _libcrypto()
    pointer = ctypes.c_void_p
    lib.EVP_CIPHER_CTX_new.restype = pointer
    lib.EVP_CIPHER_CTX_free.argtypes = [pointer]
    lib.EVP_aes_256_ctr.restype = pointer
    lib.EVP_DecryptInit_ex.argtypes = [pointer, pointer, pointer, ctypes.c_char_p, ctypes.c_char_p]
    lib.EVP_DecryptUpdate.argtypes = [
        pointer, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int), ctypes.c_char_p, ctypes.c_int,
    ]
    context = lib.EVP_CIPHER_CTX_new()
    if not context:
        raise ValueError("OpenSSL gave no cipher context")
    try:
        out = ctypes.create_string_buffer(len(data) + 16)
        size = ctypes.c_int()
        if lib.EVP_DecryptInit_ex(context, lib.EVP_aes_256_ctr(), None, KEY, COUNTER) != 1:
            raise ValueError("AES-256-CTR is not available")
        if lib.EVP_DecryptUpdate(context, out, ctypes.byref(size), data, len(data)) != 1:
            raise ValueError("the body could not be decrypted")
        return out.raw[: size.value]
    finally:
        lib.EVP_CIPHER_CTX_free(context)


def _lz4_block(data: bytes, size: int) -> bytes:
    """One raw LZ4 block that must decode to exactly `size` bytes."""
    out = bytearray()
    at, end = 0, len(data)

    def extended(length: int) -> int:
        nonlocal at
        if length == 15:
            while True:
                byte = data[at]
                at += 1
                length += byte
                if byte != 255:
                    break
        return length

    while at < end:
        token = data[at]
        at += 1
        literals = extended(token >> 4)
        out += data[at : at + literals]
        at += literals
        if at >= end:
            break
        offset = data[at] | data[at + 1] << 8
        at += 2
        length = extended(token & 15) + 4
        start = len(out) - offset
        if offset == 0 or start < 0 or len(out) + length > size:
            raise ValueError("bad LZ4 block")
        if offset >= length:
            out += out[start : start + length]
        else:  # the match repeats what it is writing
            out += (bytes(out[start:]) * (length // offset + 1))[:length]
    if len(out) != size:
        raise ValueError("the LZ4 block has the wrong size")
    return bytes(out)


def _document(raw: bytes) -> dict:
    if len(raw) < HEADER + SIGNATURE + 16 or raw[:4] != b"ASAV" or struct.unpack_from("<I", raw, 12)[0] != 3:
        raise ValueError("not a story save")
    body = _decrypt(raw[HEADER:-SIGNATURE])
    padding = body[-1]
    size = struct.unpack_from("<I", raw, 28)[0] - HEADER
    if not 1 <= padding <= 16 or not 0 < size <= MAX_BODY:
        raise ValueError("the body is not what its header says")
    text = _lz4_block(body[:-padding], size)
    if text[:4] != b"JSAV":
        raise ValueError("unknown save content")
    code, script = struct.unpack_from("<II", text, 8)
    start = text.index(b"{", 16 + 20 * (code + script))
    return json.JSONDecoder(strict=False).raw_decode(text[start:].decode("utf-8", "replace"))[0]


def _block(document: dict, key: str) -> dict:
    for entry in document.get("CodeSaveBlocks") or []:
        for value in entry.values():
            if isinstance(value, dict) and key in value:
                return value[key]
    raise ValueError(f"the save has no block {key}")


def _column(table: dict, key: str) -> list:
    value = table.get(key)
    if isinstance(value, dict):
        return value.get("$data") or []
    return value or []


def _shares(document: dict) -> dict[int, float]:
    stats = _block(document, STATS)
    names = _column(stats, STAT_NAMES)
    subjects = _column(stats, STAT_SUBJECTS)
    owners = _column(stats, STAT_OWNERS)
    found: dict[int, float] = {}
    for table in stats.values():
        if not isinstance(table, dict) or ROW_NAME not in table:
            continue
        columns = (_column(table, key) for key in (ROW_NAME, ROW_SUBJECT, ROW_OWNER, ROW_VALUE))
        for name, subject, owner, value in zip(*columns):
            # Hashes are stored signed or unsigned depending on the table.
            if names[name] & 0xFFFFFFFF == TOTAL_PROGRESS and owners[owner] & 0xFFFFFFFF == STORY:
                found[subjects[subject] & 0xFFFFFFFF] = float(value)
    return found


def _scores(items: list[dict]) -> dict[int, int]:
    found = {}
    for index, item in enumerate(items):
        parameters = item.get(PARAMETERS) or {}
        score = parameters.get("score", parameters.get(SCORE))
        if ACHIEVEMENTS[index].score and isinstance(score, (int, float)):
            found[index] = int(score)
    return found


def _read_save(path: Path) -> Save:
    raw = path.read_bytes()
    document = _document(raw)
    items = None
    for entry in _block(document, CHALLENGES).get(CHALLENGE_SETS) or []:
        if (entry.get(SET_ID) or {}).get("$data") == ACHIEVEMENT_SET:
            items = entry.get(SET_ITEMS)
    if items is None or len(items) != len(ACHIEVEMENTS):
        raise ValueError("its achievements are not where they were in build 1.0.2.1")
    return Save(
        name=raw[0x28:0x128].decode("utf-16-le", "replace").split("\0")[0],
        when=struct.unpack_from("<Q", raw, 0x20)[0],
        done=frozenset(index for index, item in enumerate(items) if item.get(IS_COMPLETE) is True),
        shares=_shares(document),
        scores=_scores(items),
    )


# Decoding takes about 0.1 s a save, so one is read again only when it changes.
_read: dict[Path, tuple[tuple[int, int], Save]] = {}


def read(data_dir: Path, title_id: str | None) -> Report:
    """Everything the saves of `title_id` say. Call it off the UI thread."""
    report = Report()
    if not title_id:
        return report
    try:
        paths = sorted((data_dir / title_id / "saves").glob("*/*/SARC*/v*/0"))
    except OSError as error:
        report.problems.append(f"The save folder could not be read: {error}")
        return report
    for path in paths:
        try:
            stat = path.stat()
            stamp = (stat.st_size, stat.st_mtime_ns)
            known = _read.get(path)
            if known is None or known[0] != stamp:
                known = (stamp, _read_save(path))
                _read[path] = known
        except FileNotFoundError:
            continue  # the title drops a save's old version when it writes the next
        except Exception as error:  # noqa: BLE001 - one bad save must not hide the others
            # `_document` and `_block` say what is wrong in words. The rest
            # (an index past the end, bad JSON) only means a damaged body.
            worded = type(error) is ValueError or isinstance(error, OSError)
            reason = str(error) if worded else "its content is damaged"
            report.problems.append(f"{path.parent.parent.name.split('~')[0]}: {reason}")
            continue
        save = known[1]
        for index in save.done:
            report.unlocked[index] = min(report.unlocked.get(index, save.when), save.when)
        if report.newest is None or save.when > report.newest.when:
            report.newest = save
    return report


def percent(value: float) -> str:
    """`29.8%`. Never rounds up to a 100 that has not been reached."""
    if value < 100:
        value = min(value, 99.9)
    return f"{value:.1f}".rstrip("0").rstrip(".") + "%"


def count(share: float, need: int) -> int:
    """How many of `need` a stored share stands for. The save keeps shares,
    not counts, so one short of the goal must not round up to it."""
    return need if share >= 100 else min(round(need * share / 100), need - 1)


def goal_count(goal: Goal, share: float | None, *, short: bool) -> str:
    """`9/50` on a tile, `9 of 50` in a sentence."""
    if share is None:
        return "?"
    if not goal.need:
        return percent(share)
    have = count(share, goal.need)
    if goal.money:
        return f"${have:,}" if short else f"${have:,} of ${goal.need:,}"
    return f"{have}/{goal.need}" if short else f"{have} of {goal.need}"


def achievement_count(index: int, save: Save) -> str:
    """How far a locked achievement is, or an empty string when the save does
    not count it."""
    if index == A_LONG_ROAD:
        return percent(save.shares[0]) if 0 in save.shares else ""
    need = ACHIEVEMENTS[index].score
    if need and index in save.scores:
        return f"{min(save.scores[index], need):,} / {need:,}"
    counts = ACHIEVEMENTS[index].counts
    if counts is None or counts[0] not in save.shares:
        return ""
    row, listed, need = counts
    return f"{min(count(save.shares[row], listed), need):,} / {need:,}"
