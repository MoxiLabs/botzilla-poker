"""Centralized HTTP network client with retry, rate-limiting, and User-Agent rotation."""

import asyncio
import itertools
from typing import Awaitable, Callable, Dict, List, Optional, Tuple, TypeVar
import aiohttp
from ...utils.logger import log

T = TypeVar("T")
_ResponseReader = Callable[[aiohttp.ClientResponse], Awaitable[T]]


class _NonRetryableStatusError(Exception):
    """Internal signal for HTTP 4xx responses that should not be retried."""

    def __init__(self, status: int):
        super().__init__(f"HTTP status {status}")
        self.status = status

DEFAULT_USER_AGENTS = [
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) "
        "Gecko/20100101 Firefox/125.0"
    ),
]


class HttpFetcher:
    """Async HTTP fetcher providing retry with exponential backoff and rate limiting."""

    def __init__(
        self,
        session: Optional[aiohttp.ClientSession] = None,
        user_agents: Optional[List[str]] = None,
        max_concurrency: int = 5,
        default_timeout: float = 30.0,
    ):
        self._session = session
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._user_agents = itertools.cycle(user_agents or DEFAULT_USER_AGENTS)
        self.default_timeout = default_timeout

    @property
    def session(self) -> Optional[aiohttp.ClientSession]:
        """Get the active aiohttp.ClientSession."""
        return self._session

    @session.setter
    def session(self, session: Optional[aiohttp.ClientSession]):
        """Set or replace the aiohttp.ClientSession."""
        self._session = session

    def get_random_headers(self, custom_headers: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        """Generates realistic standard browser headers with rotated User-Agent."""
        ua = next(self._user_agents)
        headers = {
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,hu;q=0.8",
            "Sec-Ch-Ua": '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
            "Sec-Ch-Ua-Mobile": "?0",
            "Sec-Ch-Ua-Platform": '"Windows"',
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1",
        }
        if "Firefox" in ua:
            headers.pop("Sec-Ch-Ua", None)
            headers.pop("Sec-Ch-Ua-Mobile", None)
            headers.pop("Sec-Ch-Ua-Platform", None)
        elif "Macintosh" in ua:
            headers["Sec-Ch-Ua-Platform"] = '"macOS"'
        elif "Linux" in ua:
            headers["Sec-Ch-Ua-Platform"] = '"Linux"'

        if custom_headers:
            headers.update(custom_headers)
        return headers

    async def _get_with_session(
        self,
        url: str,
        headers: Dict[str, str],
        timeout: aiohttp.ClientTimeout,
        reader: _ResponseReader[T],
    ) -> T:
        """Execute a single GET request using either the injected shared session or a temporary one."""
        if self._session and not self._session.closed:
            async with self._session.get(url, headers=headers, timeout=timeout) as response:
                return await reader(response)

        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers, timeout=timeout) as response:
                return await reader(response)

    async def _fetch_with_retries(
        self,
        url: str,
        reader: _ResponseReader[T],
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        max_retries: int = 3,
        backoff_factor: float = 1.0,
    ) -> T:
        """Execute GET request with concurrency limiting and exponential backoff retries."""
        request_headers = self.get_random_headers(headers)
        timeout_val = timeout or self.default_timeout
        client_timeout = aiohttp.ClientTimeout(total=timeout_val)

        last_error: Optional[Exception] = None
        for attempt in range(1, max_retries + 1):
            async with self._semaphore:
                try:
                    return await self._get_with_session(url, request_headers, client_timeout, reader)
                except _NonRetryableStatusError:
                    raise
                except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                    last_error = e
                    if attempt < max_retries:
                        sleep_time = backoff_factor * (2 ** (attempt - 1))
                        log.warning(
                            f"HTTP GET {url} failed (attempt {attempt}/{max_retries}): {e}. Retrying in {sleep_time}s..."
                        )
                        await asyncio.sleep(sleep_time)
                    else:
                        log.error(f"HTTP GET {url} failed permanently after {max_retries} attempts: {e}")

        raise last_error or RuntimeError(f"Failed to fetch {url}")

    async def fetch_text(
        self,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        max_retries: int = 3,
        backoff_factor: float = 1.0,
    ) -> str:
        """Fetch HTML or text from given URL with retries on transient errors."""

        async def _read_text(response: aiohttp.ClientResponse) -> str:
            response.raise_for_status()
            return await response.text()

        return await self._fetch_with_retries(
            url=url,
            reader=_read_text,
            headers=headers,
            timeout=timeout,
            max_retries=max_retries,
            backoff_factor=backoff_factor,
        )

    async def fetch_bytes_checked(
        self,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        max_retries: int = 1,
        backoff_factor: float = 1.0,
    ) -> Tuple[Optional[bytes], bool]:
        """Fetch binary content, returning (bytes_or_none, is_permanent_4xx_error)."""

        async def _read_bytes(response: aiohttp.ClientResponse) -> bytes:
            if response.status == 200:
                return await response.read()
            if 400 <= response.status < 500:
                raise _NonRetryableStatusError(response.status)
            response.raise_for_status()
            raise aiohttp.ClientResponseError(
                request_info=response.request_info,
                history=response.history,
                status=response.status,
            )

        try:
            data = await self._fetch_with_retries(
                url=url,
                reader=_read_bytes,
                headers=headers,
                timeout=timeout,
                max_retries=max_retries,
                backoff_factor=backoff_factor,
            )
            return data, False
        except _NonRetryableStatusError as e:
            log.debug(f"Non-retryable status {e.status} fetching bytes from {url}")
            return None, True
        except Exception as e:
            log.debug(f"Failed to fetch bytes from {url}: {e}")
            return None, False

    async def fetch_bytes(
        self,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        max_retries: int = 1,
        backoff_factor: float = 1.0,
    ) -> Optional[bytes]:
        """Fetch binary content from given URL, returning None on HTTP 4xx or failure."""
        data, _ = await self.fetch_bytes_checked(
            url=url,
            headers=headers,
            timeout=timeout,
            max_retries=max_retries,
            backoff_factor=backoff_factor,
        )
        return data
