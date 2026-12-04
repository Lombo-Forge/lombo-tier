"""Settings, read once from environment variables (see .env.example).

Every setting has a LOMBO_TIER_ prefix so it never collides with another container's variables.
A bad value stops the app at start-up with a message that names the variable.
"""

import os
import shlex
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast
from urllib.parse import urlparse

from .core import GB, Settings

PREFIX = "LOMBO_TIER_"


class ConfigError(Exception):
    """A setting is missing or invalid. The message says which one and what to do."""


@dataclass(frozen=True)
class Config:
    jellyfin_url: str
    jellyfin_api_key: str
    path_prefix: str  # where Jellyfin sees the pool root, e.g. /media
    ssd_branches: tuple[str, ...]
    hdd_branches: tuple[str, ...]
    movie_roots: tuple[str, ...]
    series_roots: tuple[str, ...]
    data_dir: str
    settings: Settings  # the planner's rules (reserve, headroom, ages...)
    max_run_minutes: int
    wait_quiet_minutes: int
    ignore_paused_minutes: int  # a session paused longer than this does not count as watching (0 = it always does)
    dest_margin: int  # bytes a destination disk must keep free after a move
    check_mounts: bool
    disk_marker: str
    hdd_index_max_days: float
    run_hour: int
    webhook_url: str | None
    ping_url: str | None
    dry_run: bool
    branch_reserve: tuple[tuple[str, int], ...] = ()  # (SSD branch, bytes it keeps free) where not RESERVE_GB
    pin_file: str = ""  # JSON list of pinned titles; empty = no pinning
    pin_branch: str = ""  # an SSD branch that pinned titles are gathered onto; empty = leave them where they are
    session_file: str = ""  # a conversion session lock file to respect; empty = no check
    post_move_command: tuple[str, ...] = ()  # run once after a run or move that moved something; empty = off

    @property
    def tiers_path(self) -> str:
        return os.path.join(self.data_dir, "tiers.json")

    @property
    def lock_path(self) -> str:
        return os.path.join(self.data_dir, "run.lock")

    @property
    def roots(self) -> tuple[str, ...]:
        return self.movie_roots + self.series_roots

    @property
    def state_path(self) -> str:
        return os.path.join(self.data_dir, "state.json")

    @property
    def hdd_index_path(self) -> str:
        return os.path.join(self.data_dir, "hdd-index.json")


def _truthy(value: str, name: str) -> bool:
    """Strict on/off: a typo such as DRY_RUN=treu is an error, never a silent 'off'."""
    word = value.strip().lower()
    if word in {"1", "true", "yes", "on"}:
        return True
    if word in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{PREFIX}{name} must be true or false (got {value!r})")


def _branch_reserve(value: str, ssd: tuple[str, ...]) -> tuple[tuple[str, int], ...]:
    """'/mnt/boot-ssd=250' pairs, comma separated: SSD branches that keep their own amount free."""
    out = {}
    for part in filter(None, (p.strip() for p in value.split(","))):
        path, sep, amount = part.rpartition("=")
        path = path.strip().rstrip("/")
        try:
            gb = float(amount)
        except ValueError:
            gb = -1.0
        if not sep or path not in ssd or not 0 <= gb < 1_000_000:
            raise ConfigError(
                f"{PREFIX}BRANCH_RESERVE_GB must be entries like {ssd[0] if ssd else '/mnt/ssd1'}=250, each path one "
                f"of {PREFIX}SSD_BRANCHES (got {part!r})"
            )
        out[path] = int(gb * GB)
    return tuple(out.items())


def from_env(env: dict[str, str]) -> Config:
    def get(name: str, default: str = "") -> str:
        return (env.get(PREFIX + name) or default).strip()

    def number(
        name: str,
        default: str,
        kind: Callable[[str], Any] = float,
        minimum: float = 0,
        strict: bool = False,
    ) -> Any:
        raw = get(name, default)
        try:
            value = kind(raw)
        except ValueError:
            raise ConfigError(f"{PREFIX}{name} must be a number (got {raw!r})") from None
        if value < minimum or (strict and value == minimum):
            raise ConfigError(f"{PREFIX}{name} must be {'more than' if strict else 'at least'} {minimum} (got {raw})")
        return value

    def url(name: str, required: bool) -> str | None:
        raw = get(name).rstrip("/")
        if not raw:
            if required:
                raise ConfigError(f"{PREFIX}{name} must be a full URL such as http://jellyfin:8096")
            return None
        parsed = urlparse(raw)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ConfigError(
                f"{PREFIX}{name} must start with http:// or https:// (got {raw!r})"
                + ("" if required else ", or be empty")
            )
        return raw

    def folders(name: str, default: str = "", absolute: bool = False) -> tuple[str, ...]:
        parts = [p.strip() for p in get(name, default).split(",") if p.strip()]
        out = []
        for p in parts:
            if absolute:
                if not p.startswith("/"):
                    raise ConfigError(f"{PREFIX}{name}: {p!r} must be an absolute path such as /mnt/ssd1")
                out.append(p.rstrip("/") or "/")
            else:
                clean = p.strip("/")
                if not clean or ".." in clean.split("/"):
                    raise ConfigError(f"{PREFIX}{name}: {p!r} must be a folder inside the pool such as movies")
                out.append(clean)
        if len(set(out)) != len(out):
            raise ConfigError(f"{PREFIX}{name} lists the same folder twice")
        return tuple(out)

    def optional_command(name: str) -> tuple[str, ...]:
        try:
            return tuple(shlex.split(get(name)))
        except ValueError as e:
            raise ConfigError(f"{PREFIX}{name} is not a valid command: {e}") from None

    jellyfin = cast(str, url("JELLYFIN_URL", True))  # required=True: url() never returns None here
    key = get("JELLYFIN_API_KEY")
    if not key or key == "changeme":
        raise ConfigError(f"{PREFIX}JELLYFIN_API_KEY is not set. Create one in Jellyfin: Dashboard > API Keys.")
    prefix = get("JELLYFIN_PATH_PREFIX").rstrip("/\\")
    if not prefix:
        raise ConfigError(
            f"{PREFIX}JELLYFIN_PATH_PREFIX is not set. It is where Jellyfin sees the pool root, "
            "for example /media (run `lombo-tier doctor` to get a suggestion)."
        )

    ssd = folders("SSD_BRANCHES", absolute=True)
    hdd = folders("HDD_BRANCHES", absolute=True)
    if not ssd:
        raise ConfigError(f"{PREFIX}SSD_BRANCHES is not set: list the folder of each SSD in the pool, e.g. /mnt/ssd1")
    if not hdd:
        raise ConfigError(
            f"{PREFIX}HDD_BRANCHES is not set: list the folder of each HDD in the pool, e.g. /mnt/hdd1,/mnt/hdd2"
        )
    both = set(ssd) & set(hdd)
    if both:
        raise ConfigError(f"{PREFIX}SSD_BRANCHES and {PREFIX}HDD_BRANCHES both list {sorted(both)[0]}")
    movie_roots = folders("MOVIE_ROOTS", "movies")
    series_roots = folders("SERIES_ROOTS", "tv")
    if set(movie_roots) & set(series_roots):
        raise ConfigError(f"{PREFIX}MOVIE_ROOTS and {PREFIX}SERIES_ROOTS must not share a folder")

    settings = Settings(
        reserve=int(number("RESERVE_GB", "40") * GB),
        headroom=int(number("HEADROOM_GB", "40") * GB),
        min_age_days=number("MIN_AGE_DAYS", "14", int),
        pin_days=number("PIN_DAYS", "30", int),
        promote_episodes=number("PROMOTE_EPISODES", "2", int, 1),
        hot_plays=number("HOT_PLAYS", "2", int, 1),
        max_bytes=int(number("MAX_GB_PER_RUN", "600", float, 0, strict=True) * GB),
        popular_viewers=number("POPULAR_VIEWERS", "2", int, 1),
        half_life_days=number("HALF_LIFE_DAYS", "14", float, 0, strict=True),
    )
    marker = get("DISK_MARKER")
    if "/" in marker or marker in {".", ".."}:
        raise ConfigError(f"{PREFIX}DISK_MARKER must be a folder name, not a path (got {marker!r})")
    run_hour = number("RUN_HOUR", "4", int)
    if run_hour > 23:
        raise ConfigError(f"{PREFIX}RUN_HOUR must be 0 to 23 (got {run_hour})")

    pin_file = get("PIN_FILE")
    pin_branch = get("PIN_BRANCH").rstrip("/")
    session_file = get("SESSION_FILE")
    for name, value in (("PIN_FILE", pin_file), ("SESSION_FILE", session_file), ("PIN_BRANCH", pin_branch)):
        if value and not value.startswith("/"):
            raise ConfigError(f"{PREFIX}{name} must be an absolute path (got {value!r})")
    if pin_branch and pin_branch not in ssd:
        raise ConfigError(f"{PREFIX}PIN_BRANCH must be one of the folders in {PREFIX}SSD_BRANCHES (got {pin_branch!r})")
    if pin_branch and not pin_file:
        raise ConfigError(f"{PREFIX}PIN_BRANCH needs {PREFIX}PIN_FILE: there is no list of pinned titles to gather")

    return Config(
        jellyfin_url=jellyfin,
        jellyfin_api_key=key,
        path_prefix=prefix,
        ssd_branches=ssd,
        hdd_branches=hdd,
        movie_roots=movie_roots,
        series_roots=series_roots,
        data_dir=get("DATA_DIR", "/data"),
        settings=settings,
        max_run_minutes=number("MAX_RUN_MINUTES", "240", int, 1),
        wait_quiet_minutes=number("WAIT_QUIET_MINUTES", "30", int),
        ignore_paused_minutes=number("IGNORE_PAUSED_MINUTES", "30", int),
        dest_margin=int(number("DEST_MARGIN_GB", "20") * GB),
        branch_reserve=_branch_reserve(get("BRANCH_RESERVE_GB"), ssd),
        check_mounts=_truthy(get("CHECK_MOUNTS", "true"), "CHECK_MOUNTS"),
        disk_marker=marker,
        hdd_index_max_days=number("HDD_INDEX_MAX_DAYS", "7"),
        run_hour=run_hour,
        webhook_url=url("WEBHOOK_URL", False),
        ping_url=url("PING_URL", False),
        # Safe by default: nothing moves until the person sets DRY_RUN=false.
        dry_run=_truthy(get("DRY_RUN", "true"), "DRY_RUN"),
        pin_file=pin_file,
        pin_branch=pin_branch,
        session_file=session_file,
        post_move_command=optional_command("POST_MOVE_COMMAND"),
    )
