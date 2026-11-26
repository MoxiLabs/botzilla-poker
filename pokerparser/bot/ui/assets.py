"""Asset cache and logo retrieval manager for Botzilla UI."""

import asyncio
import os
import time
from typing import Dict, Optional, Set, Tuple, Union
import aiohttp

from ...domain.poker_room import PokerRoom
from ...scrapers.network.http_client import HttpFetcher
from ...utils.logger import log
from .image_processor import squarify_image_bytes, squarify_image_file


class AssetManager:
    """Manages poker room logo caching on disk/memory and delegates downloads and image normalization."""

    CDN_BASE_URL = "https://freerollpass.com/storage/app/media/logo"
    TRANSIENT_FAILURE_TTL_SECONDS = 300.0
    MAX_BYTES_CACHE_SIZE = 64

    def __init__(
        self,
        base_dir: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
        max_concurrency: int = 5,
        fetcher: Optional[HttpFetcher] = None,
    ):
        if base_dir:
            self.logos_dir = base_dir
        else:
            project_root = os.path.dirname(
                os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            )
            self.logos_dir = os.path.join(project_root, "assets", "logos")

        self._fetcher = fetcher or HttpFetcher(
            session=session,
            max_concurrency=max_concurrency,
            default_timeout=5.0,
        )
        self._known_logos: Set[str] = set()
        self._squarified_logos: Set[str] = set()
        # filename -> None (permanent 4xx) or monotonic expiry timestamp (transient error)
        self._failed_downloads: Dict[str, Optional[float]] = {}
        self._room_locks: Dict[str, asyncio.Lock] = {}
        self._logo_bytes_cache: Dict[str, bytes] = {}
        self._scan_existing_logos()

    def _get_lock(self, filename: str) -> asyncio.Lock:
        """Return or create a per-logo asyncio.Lock to coalesce concurrent access."""
        lock = self._room_locks.get(filename)
        if lock is None:
            lock = asyncio.Lock()
            self._room_locks[filename] = lock
        return lock

    def _cache_bytes(self, filename: str, data: bytes) -> None:
        """Cache logo bytes in memory with a bounded capacity."""
        if len(self._logo_bytes_cache) >= self.MAX_BYTES_CACHE_SIZE and filename not in self._logo_bytes_cache:
            oldest_key = next(iter(self._logo_bytes_cache))
            self._logo_bytes_cache.pop(oldest_key, None)
        self._logo_bytes_cache[filename] = data

    def _is_failed_cached(self, filename: str) -> bool:
        """Check whether a previous download failure is still active."""
        if filename not in self._failed_downloads:
            return False
        expiry = self._failed_downloads[filename]
        if expiry is None:
            return True
        if time.monotonic() < expiry:
            return True
        self._failed_downloads.pop(filename, None)
        return False

    def _scan_existing_logos(self) -> None:
        """Pre-populate in-memory index of existing logo files without blocking on image I/O."""
        if os.path.exists(self.logos_dir):
            try:
                self._known_logos.update(os.listdir(self.logos_dir))
            except Exception as e:
                log.debug(f"Failed to scan existing logos: {e}")

    @property
    def session(self) -> Optional[aiohttp.ClientSession]:
        """Get the active aiohttp.ClientSession."""
        return self._fetcher.session

    @session.setter
    def session(self, session: Optional[aiohttp.ClientSession]) -> None:
        """Set or replace the aiohttp.ClientSession."""
        self._fetcher.session = session

    def get_logo_filename(self, room: Union[PokerRoom, str]) -> str:
        """Return normalized filename for a given room or PokerRoom object."""
        poker_room = room if isinstance(room, PokerRoom) else PokerRoom.from_raw(room)
        return poker_room.logo_filename

    def get_logo_path(self, room: Union[PokerRoom, str]) -> str:
        """Return full local file path for room logo."""
        return os.path.join(self.logos_dir, self.get_logo_filename(room))

    async def ensure_logo(self, room: Union[PokerRoom, str]) -> Optional[str]:
        """Return local logo path, normalizing or downloading it from CDN if necessary."""
        filename = self.get_logo_filename(room)
        path = self.get_logo_path(room)

        async with self._get_lock(filename):
            if filename in self._known_logos:
                if filename not in self._squarified_logos:
                    await asyncio.to_thread(squarify_image_file, path)
                    self._squarified_logos.add(filename)
                return path

            if self._is_failed_cached(filename):
                return None

            exists = await asyncio.to_thread(os.path.exists, path)
            if exists:
                await asyncio.to_thread(squarify_image_file, path)
                self._known_logos.add(filename)
                self._squarified_logos.add(filename)
                return path

            await asyncio.to_thread(os.makedirs, self.logos_dir, exist_ok=True)
            dl_url = f"{self.CDN_BASE_URL}/{filename}"
            if hasattr(self._fetcher, "fetch_bytes_checked"):
                content, is_permanent = await self._fetcher.fetch_bytes_checked(
                    dl_url,
                    headers={"User-Agent": "Mozilla/5.0"},
                    timeout=5.0,
                    max_retries=1,
                )
            else:
                content = await self._fetcher.fetch_bytes(
                    dl_url,
                    headers={"User-Agent": "Mozilla/5.0"},
                    timeout=5.0,
                    max_retries=1,
                )
                is_permanent = False

            if content is not None:
                processed = await asyncio.to_thread(self._save_file, path, content)
                self._known_logos.add(filename)
                self._squarified_logos.add(filename)
                self._cache_bytes(filename, processed)
                return path

            self._failed_downloads[filename] = (
                None if is_permanent else time.monotonic() + self.TRANSIENT_FAILURE_TTL_SECONDS
            )
            return None

    async def ensure_logo_bytes(self, room: Union[PokerRoom, str]) -> Optional[Tuple[str, bytes]]:
        """Return (filename, bytes) from in-memory cache or load/download off the event loop."""
        filename = self.get_logo_filename(room)
        cached = self._logo_bytes_cache.get(filename)
        if cached is not None:
            return filename, cached

        path = await self.ensure_logo(room)
        if not path:
            return None

        cached = self._logo_bytes_cache.get(filename)
        if cached is not None:
            return filename, cached

        data = await asyncio.to_thread(self._read_file, path)
        if data is None:
            return None
        self._cache_bytes(filename, data)
        return filename, data

    @staticmethod
    def _read_file(path: str) -> Optional[bytes]:
        """Read logo bytes from disk."""
        try:
            with open(path, "rb") as f:
                return f.read()
        except OSError:
            return None

    @staticmethod
    def _save_file(path: str, content: bytes) -> bytes:
        """Save logo bytes to disk after normalizing to a 1:1 square canvas."""
        processed = squarify_image_bytes(content)
        with open(path, "wb") as f:
            f.write(processed)
        return processed
