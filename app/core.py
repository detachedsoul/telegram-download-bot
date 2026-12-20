"""Pure filename and batch-planning helpers; no Telegram or network access."""
from __future__ import annotations
import re
import string
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_PATTERN = "{chat}_{n:03d}_{stem}{ext}"
FIELDS = {"n", "stem", "ext", "date", "chat", "id"}
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}

@dataclass
class Item:
    message_id: int
    original: str
    size: int
    date: str
    media_key: str = ""
    def to_dict(self):
        return asdict(self)


def safe_name(value: str, max_bytes: int = 180) -> str:
    value = unicodedata.normalize("NFC", value)
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", value)
    value = value.strip(" .") or "file"
    if value.split(".")[0].upper() in RESERVED:
        value = "_" + value
    if len(value.encode("utf-8")) > max_bytes:
        suffix = Path(value).suffix
        if len(suffix.encode("utf-8")) > 24:
            suffix = ""
        stem = value[:-len(suffix)] if suffix else value
        stem = stem.encode("utf-8")[:max_bytes-len(suffix.encode("utf-8"))].decode("utf-8", "ignore")
        value = stem.rstrip(" .") + suffix
    return value or "file"


def validate_pattern(pattern: str) -> None:
    if not pattern or len(pattern) > 250:
        raise ValueError("Pattern must contain 1–250 characters.")
    try:
        parts = list(string.Formatter().parse(pattern))
    except ValueError as exc:
        raise ValueError("Unbalanced braces in pattern.") from exc
    for _, field, spec, conversion in parts:
        if field is None:
            continue
        if field not in FIELDS:
            raise ValueError("Use only {n}, {stem}, {ext}, {date}, {chat}, and {id}.")
        if conversion or (spec and (field != "n" or not re.fullmatch(r"0?[1-9][0-9]?d", spec))):
            raise ValueError("Only number formatting such as {n:03d} is supported (width 1–99).")


def build_plan(items: list[Item], pattern: str, chat: str, overrides: dict[str, str]) -> list[str]:
    validate_pattern(pattern)
    used: set[str] = set()
    result = []
    for n, item in enumerate(items, 1):
        original = Path(safe_name(item.original))
        raw = overrides.get(str(item.message_id))
        if raw is None:
            raw = pattern.format(n=n, stem=original.stem, ext=original.suffix,
                                 date=item.date[:10], chat=safe_name(chat), id=item.message_id)
        name = safe_name(raw)
        base, ext = Path(name).stem, Path(name).suffix
        index = 2
        while name.casefold() in used:
            tag = f" ({index})"
            # Leave room for the collision suffix without truncating it away.
            name = safe_name(base, max_bytes=150) + tag + ext
            index += 1
        used.add(name.casefold())
        result.append(name)
    return result


def telegram_media_key(message) -> str:
    for kind in ("document", "photo"):
        media = getattr(message, kind, None)
        identifier = getattr(media, "id", None)
        if isinstance(identifier, int):
            return f"{kind}:{identifier}"
    return ""


def message_item(message) -> Item | None:
    file = message.file
    if file is None:
        return None
    ext = file.ext or ".bin"
    original = file.name or f"media_{message.id}{ext}"
    date = message.date or datetime.now(timezone.utc)
    return Item(message.id, original, int(file.size or 0), date.isoformat(), telegram_media_key(message))


def parse_selection(text: str, count: int) -> set[int]:
    """1-based comma/space-separated item numbers and inclusive ranges."""
    if not text.strip():
        raise ValueError("Use /select 1-10,13,16-20 or /select all.")
    selected = set()
    for token in re.split(r"[\s,]+", text.strip()):
        if not re.fullmatch(r"[0-9]+(?:-[0-9]+)?", token):
            raise ValueError("Select numbers/ranges such as /select 1-10,13,16-20.")
        bounds = token.split('-')
        first, last = int(bounds[0]), int(bounds[-1])
        if not 1 <= first <= last <= count:
            raise ValueError(f"Selection must be within 1–{count}, earliest number first.")
        selected.update(range(first, last+1))
    return selected


def replacement_args(text: str) -> tuple[str, str]:
    """JSON string pairs allow exact spaces, empty replacements and literal |."""
    import json
    stripped = text.strip()
    if stripped.startswith('"'):
        try:
            decoder = json.JSONDecoder()
            old, offset = decoder.raw_decode(stripped)
            tail = stripped[offset:].lstrip()
            if not tail.startswith('|'):
                raise ValueError()
            new, end = decoder.raw_decode(tail[1:].lstrip())
            if tail[1:].lstrip()[end:].strip() or not isinstance(old, str) or not isinstance(new, str):
                raise ValueError()
        except (ValueError, TypeError):
            raise ValueError('Use quoted strings, e.g. /replace "_" | " " or /prefix "naruto_episode_" | "naruto episode ".')
    else:
        old, sep, new = text.partition('|')
        if not sep:
            raise ValueError('Separate old and new text with |. To insert a space use /replace "_" | " ".')
        old, new = old.strip(), new.strip()
    if not old:
        raise ValueError("Text to replace cannot be empty.")
    return old, new
