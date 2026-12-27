"""The server's way out to addresses it did not choose itself.

An OPDS catalog, a book data source and a cover are outside websites: what
they answer, and where they redirect to, is not to be trusted. ``client()``
is how the server connects to them:

- Only public addresses, on every request and every redirect, unless the
  admins' list allows more (``Allowlist``): a host by its name, an address or
  a network. Link-local addresses, which include the one where a cloud
  machine answers questions about itself, are refused whatever the list says.
- A host name is looked up once. Every address it has is checked, and the
  connection goes to an address that was checked, not to the name again: a
  name that answers differently the second time gains nothing. ``Host``, SNI
  and the certificate are still those of the name.
- A proxy set in the environment is used, as programs do. It looks names up
  by itself and decides where it connects, so what goes through it is not
  checked; what NO_PROXY keeps off it is.

What is refused raises ``Blocked``, which names the host and the reason. Some
callers take any error for "nothing found"; ``unless_blocked`` is for those.

``Client`` alone puts limits on the answer only: its size once unpacked, the
time all of it may take and how it may be compressed. The AI providers use
it, since only an admin sets their address and a model on the home network
is normal.

This module imports nothing from app.*: the metadata plugins use it, and
they stand apart from the rest.
"""

import asyncio
import functools
import ipaddress
import re
import socket
import ssl
import urllib.request
import zlib
from collections.abc import AsyncIterator, Awaitable
from contextvars import ContextVar
from dataclasses import dataclass
from enum import Enum, StrEnum, auto
from typing import Any

import httpx

# The setting the list is kept in, one entry a line.
ALLOWLIST_SETTING = "outbound_allowlist"

_MAX_REDIRECTS = 5
_LOOKUP_SECONDS = 10
# A host can have several addresses: this many are tried, and all but the
# last give way to the next after this long.
_MAX_ADDRESSES = 4
_NEXT_ADDRESS_SECONDS = 3.0
# An answer is unpacked in pieces of this size.
_PIECE = 256 * 1024


class Place(Enum):
    """Where an address is, as far as a connection to it goes."""

    PUBLIC = auto()
    PRIVATE = auto()  # this machine, the home network, a VPN
    NEVER = auto()  # link-local, cloud metadata, nobody's


def _networks(*names: str) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    return tuple(map(ipaddress.ip_network, names))


_PRIVATE = _networks(
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "127.0.0.0/8",
    "100.64.0.0/10",  # shared by carriers, and by VPNs such as Tailscale
    "198.18.0.0/15",  # what a router with a transparent proxy may answer
    "fc00::/7",
    "::1/128",
)
# Refused whatever is allowed. Most cloud machines are
# told about themselves on a link-local address; these are the others.
_CLOUD = _networks(
    "100.100.100.200/32",
    "168.63.129.16/32",
    "192.0.0.0/24",
    "fd00:ec2::/32",
    "fd20:ce::/32",
)
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")
# The only part of IPv6 that is handed out to the internet.
_IPV6_INTERNET = ipaddress.IPv6Network("2000::/3")


def _within(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
    networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...],
) -> bool:
    return any(address in network for network in networks)


def _plain(address: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """An address without its zone, and without the IPv6 clothing an IPv4
    address may wear: it leads to the IPv4 address."""
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if ip in _NAT64:
            return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        return ip.ipv4_mapped or ip.sixtofour or ip
    return ip


def place_of(address: str) -> Place:
    ip = _plain(address)
    if _within(ip, _CLOUD):
        return Place.NEVER
    if _within(ip, _PRIVATE):
        return Place.PRIVATE
    # (`is_global` alone would let multicast through.)
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        return Place.NEVER
    if ip.version == 6 and ip not in _IPV6_INTERNET:
        return Place.NEVER
    return Place.PUBLIC


class EntryProblem(StrEnum):
    INVALID = auto()  # neither a host name, nor an address, nor a network
    NOT_PRIVATE = auto()  # a network that is not one of private addresses
    NEVER = auto()  # one that no list can allow


class EntryError(ValueError):
    def __init__(self, problem: EntryProblem):
        super().__init__(problem)
        self.problem = problem


_NAME_RE = re.compile(r"(?=.{1,253}$)[a-z0-9_]([a-z0-9_.-]*[a-z0-9_])?")


def normal_entry(text: str) -> str:
    """An entry of the list in the form it is kept and compared in. Raises
    ``EntryError`` for what cannot be one."""
    text = text.strip().lower()
    try:
        network = ipaddress.ip_network(text.strip("[]"), strict=False)
    except ValueError:
        network = None
    if network is not None:
        single = network.num_addresses == 1
        if single:
            if place_of(str(network[0])) is Place.NEVER:
                raise EntryError(EntryProblem.NEVER)
            return str(network[0])
        if any(network.version == p.version and network.subnet_of(p) for p in _PRIVATE):
            return str(network)
        never = network.is_link_local or any(
            network.version == c.version and network.subnet_of(c) for c in _CLOUD
        )
        raise EntryError(EntryProblem.NEVER if never else EntryProblem.NOT_PRIVATE)
    if re.search(r"[\s/:@?#*%\\]", text):
        raise EntryError(EntryProblem.INVALID)
    try:
        name = httpx.URL(f"http://{text}/").raw_host.decode("ascii")
    except (httpx.InvalidURL, ValueError):
        raise EntryError(EntryProblem.INVALID) from None
    # (A name that ends in a number is an address written oddly.)
    if not _NAME_RE.fullmatch(name) or name.rpartition(".")[2].isdecimal():
        raise EntryError(EntryProblem.INVALID)
    return name


@dataclass(frozen=True)
class Allowlist:
    """What the admins allow beyond public addresses. A name may be on the
    private network; an address, or one in a network, may have any name."""

    hosts: frozenset[str] = frozenset()
    networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = ()

    @classmethod
    def parse(cls, text: str) -> "Allowlist":
        hosts, networks = set(), []
        for entry in text.split("\n"):
            if not entry.strip():
                continue
            try:
                entry = normal_entry(entry)
            except EntryError:
                # (Checked when it was saved: not one that got in that way.)
                continue
            try:
                networks.append(ipaddress.ip_network(entry))
            except ValueError:
                hosts.add(entry)
        return cls(frozenset(hosts), tuple(networks))

    def has_address(self, address: str) -> bool:
        return _within(_plain(address), self.networks)

    def has(self, host: str, addresses: list[str]) -> bool:
        """Whether a host is on the list, by its name or by where it is."""
        if host in self.hosts:
            return True
        return bool(addresses) and all(map(self.has_address, addresses))


class Reason(StrEnum):
    PRIVATE = auto()  # on the private network, and not on the list
    NEVER = auto()  # an address that no list can allow
    PLAIN = auto()  # not over https


class Blocked(httpx.RequestError):
    """The server does not connect there."""

    def __init__(self, host: str, reason: Reason, addresses: list[str]):
        why = {
            Reason.PRIVATE: "it is on the private network",
            Reason.NEVER: "its address is a reserved one",
            Reason.PLAIN: "it is not reached over https",
        }[reason]
        super().__init__(f"Blocked: the server does not connect to {host}, as {why}")
        self.host = host
        self.reason = reason
        self.addresses = addresses


_blocked: ContextVar[list[Blocked] | None] = ContextVar("blocked", default=None)


async def unless_blocked[T](work: Awaitable[T]) -> T:
    """What ``work`` gives, unless the server was kept from connecting
    somewhere on the way: then ``Blocked``, even if ``work`` made something
    else of it. A source that could not be asked has not answered."""
    seen: list[Blocked] = []
    token = _blocked.set(seen)
    try:
        result = await work
    finally:
        _blocked.reset(token)
    if seen:
        raise seen[0]
    return result


class AnswerTooLarge(httpx.RequestError):
    """The answer is larger than asked for, or would be once unpacked."""


async def lookup(host: str, port: int) -> list[str]:
    """The addresses of a host. ``httpx.ConnectError`` when it has none."""
    loop = asyncio.get_running_loop()
    try:
        async with asyncio.timeout(_LOOKUP_SECONDS):
            found = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    # (ValueError: a name that no host can have.)
    except (OSError, ValueError):
        found = []
    if not found:
        raise httpx.ConnectError(f"No address found for {host}")
    return list(dict.fromkeys(info[4][0] for info in found))


def _host_and_port(url: httpx.URL) -> tuple[str, int]:
    """As httpx connects: the name in its ASCII form, so that what is
    checked is letter for letter what is connected to."""
    port = url.port or {"http": 80, "https": 443}.get(url.scheme)
    if port is None or not url.raw_host:
        raise httpx.UnsupportedProtocol("Only http:// and https:// addresses")
    return url.raw_host.decode("ascii"), port


def _usable(host: str, addresses: list[str], allowed: Allowlist) -> list[str]:
    """The addresses of a host that the server may connect to. One that may
    not be is enough to refuse the host; only next to one that the list
    allows is a link-local address, which a name in ``.local`` often has too,
    just left out."""
    places = {address: place_of(address) for address in addresses}
    private = [a for a in addresses if places[a] is Place.PRIVATE]
    if host not in allowed.hosts and not all(map(allowed.has_address, private)):
        raise Blocked(host, Reason.PRIVATE, addresses)
    usable = [a for a in addresses if places[a] is not Place.NEVER]
    listed = bool(private) or host in allowed.hosts
    if not usable or (len(usable) < len(addresses) and not listed):
        raise Blocked(host, Reason.NEVER, addresses)
    return usable


async def check(url: str, allowed: Allowlist) -> None:
    """Raise ``Blocked`` if the server would not connect to this address as
    things are now. A name that is not found at the moment passes."""
    parsed = httpx.URL(url)
    host, port = _host_and_port(parsed)
    if _proxy_for(parsed):
        return
    try:
        addresses = await lookup(host, port)
    except httpx.ConnectError:
        return
    _usable(host, addresses, allowed)


def _proxy_for(url: httpx.URL) -> str | None:
    """The proxy that the environment sets for an address, if any."""
    proxies = urllib.request.getproxies()
    proxy = proxies.get(url.scheme) or proxies.get("all")
    if not proxy:
        return None
    host, port = _host_and_port(url)
    if any(map(urllib.request.proxy_bypass, (host, f"{host}:{port}"))):
        return None
    return proxy if "://" in proxy else f"http://{proxy}"


@functools.lru_cache(maxsize=1)
def _certificates() -> ssl.SSLContext:
    return httpx.create_ssl_context()


def wire(proxy: str | None = None) -> httpx.AsyncBaseTransport:
    """What carries a request to the address it names, or to a proxy. (Tests
    put their own here.)"""
    # No connection is kept for a second request: they are pooled by
    # address, and another name on the same address would be served over a
    # connection whose certificate was checked for the first name.
    try:
        return httpx.AsyncHTTPTransport(
            verify=_certificates(),
            limits=httpx.Limits(max_keepalive_connections=0),
            proxy=proxy,
        )
    except (ImportError, ValueError) as exc:
        raise httpx.ProxyError("The proxy in the environment is of no use") from exc


def _in_turn(addresses: list[str]) -> list[str]:
    """One of each family first, so that IPv4 has its turn soon where IPv6
    is set up but leads nowhere."""
    first: dict[bool, str] = {}
    for address in addresses:
        first.setdefault(":" in address, address)
    leaders = list(first.values())
    others = [address for address in addresses if address not in leaders]
    return (leaders + others)[:_MAX_ADDRESSES]


def _literal(host: str) -> list[str]:
    """The address a host is written as, if it is one."""
    try:
        return [str(ipaddress.ip_address(host))]
    except ValueError:
        return []


class _CheckedTransport(httpx.AsyncBaseTransport):
    """Looks the host up, checks what it finds and connects to that. Each
    redirect is a request of its own and comes through here too."""

    def __init__(self, allowed: Allowlist, https_only: bool):
        self._allowed = allowed
        self._https_only = https_only
        self._wire = wire()
        self._proxies: dict[str, httpx.AsyncBaseTransport] = {}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        try:
            return await self._handle(request)
        except Blocked as exc:
            if (seen := _blocked.get()) is not None:
                seen.append(exc)
            raise

    def _demand_https(self, url: httpx.URL, host: str, addresses: list[str]) -> None:
        """Unless the admins listed the host: a server at home often has no
        certificate."""
        if self._https_only and url.scheme != "https":
            if not self._allowed.has(host, addresses):
                raise Blocked(host, Reason.PLAIN, addresses)

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        host, port = _host_and_port(request.url)
        if proxy := _proxy_for(request.url):
            self._demand_https(request.url, host, _literal(host))
            if proxy not in self._proxies:
                self._proxies[proxy] = wire(proxy)
            return await self._proxies[proxy].handle_async_request(request)
        found = await lookup(host, port)
        usable = _usable(host, found, self._allowed)
        self._demand_https(request.url, host, usable)
        addresses = _in_turn(usable)
        timeout = request.extensions.get("timeout", {})
        for address in addresses:
            last = address == addresses[-1]
            connect = timeout.get("connect")
            if not last:
                connect = min(connect or _NEXT_ADDRESS_SECONDS, _NEXT_ADDRESS_SECONDS)
            try:
                return await self._wire.handle_async_request(
                    httpx.Request(
                        request.method,
                        request.url.copy_with(host=address),
                        # (With the Host of the name.)
                        headers=request.headers,
                        stream=request.stream,
                        extensions={
                            **request.extensions,
                            "timeout": {**timeout, "connect": connect},
                            "sni_hostname": host,
                        },
                    )
                )
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if last:
                    raise
        raise AssertionError("a host has at least one address")

    async def aclose(self) -> None:
        for transport in (self._wire, *self._proxies.values()):
            await transport.aclose()


class _LimitedStream(httpx.AsyncByteStream):
    """The body of an answer, unpacked piece by piece, so that a small one
    that unpacks to gigabytes is given up at the limit."""

    def __init__(
        self,
        stream: httpx.AsyncByteStream,
        gzipped: bool,
        max_bytes: int,
        deadline: float,
    ):
        self._stream = stream
        self._gzipped = gzipped
        self._max_bytes = max_bytes
        self._deadline = deadline

    async def _arriving(self) -> AsyncIterator[bytes]:
        source = aiter(self._stream)
        while True:
            try:
                async with asyncio.timeout_at(self._deadline):
                    data = await anext(source, None)
            except TimeoutError:
                raise _took_too_long() from None
            if data is None:
                return
            yield data

    async def __aiter__(self) -> AsyncIterator[bytes]:
        arrived = unpacked = 0
        gzip = zlib.decompressobj(zlib.MAX_WBITS | 16) if self._gzipped else None
        async for data in self._arriving():
            arrived += len(data)
            if arrived > self._max_bytes:
                raise AnswerTooLarge("The answer is too large")
            if gzip is None:
                yield data
                continue
            more = True
            while more and not gzip.eof:
                try:
                    piece = gzip.decompress(data, _PIECE)
                except zlib.error:
                    raise httpx.DecodingError("The answer is not gzip") from None
                data = gzip.unconsumed_tail
                # (A full piece may have left something behind in zlib.)
                more = bool(data) or len(piece) == _PIECE
                unpacked += len(piece)
                if unpacked > self._max_bytes:
                    raise AnswerTooLarge("The answer is too large once unpacked")
                if piece:
                    yield piece
                if more:
                    # The other requests get their turn in between.
                    await asyncio.sleep(0)

    async def aclose(self) -> None:
        await self._stream.aclose()


def _took_too_long() -> httpx.ReadTimeout:
    return httpx.ReadTimeout("The answer took too long")


class Client(httpx.AsyncClient):
    """An ``httpx.AsyncClient`` for one piece of work: its requests together
    get ``seconds``, counted from the first, and each answer ``max_bytes``,
    counted as it is unpacked."""

    def __init__(
        self,
        *,
        max_bytes: int,
        seconds: float,
        event_hooks: dict[str, list[Any]] | None = None,
        **options: Any,
    ):
        hooks = event_hooks or {}
        super().__init__(
            event_hooks={
                **hooks,
                "response": [self._limit, *hooks.get("response", [])],
            },
            **options,
        )
        self._max_bytes = max_bytes
        self._seconds = seconds
        self._deadline: float | None = None

    async def send(self, request: httpx.Request, **options: Any) -> httpx.Response:
        if self._deadline is None:
            self._deadline = asyncio.get_running_loop().time() + self._seconds
        request.headers["Accept-Encoding"] = "gzip"
        if request.url.userinfo:
            # Signed in by header instead: an address ends up in error
            # messages and logs.
            unset = httpx.USE_CLIENT_DEFAULT
            if options.get("auth", unset) is unset:
                options["auth"] = httpx.BasicAuth(
                    request.url.username, request.url.password
                )
            request.url = request.url.copy_with(userinfo=b"")
        try:
            async with asyncio.timeout_at(self._deadline):
                return await super().send(request, **options)
        except TimeoutError:
            raise _took_too_long() from None

    async def _limit(self, response: httpx.Response) -> None:
        length = response.headers.get("content-length", "")
        if length.isdecimal() and int(length) > self._max_bytes:
            raise AnswerTooLarge("The answer is too large")
        packed = [
            coding
            for coding in response.headers.get_list("content-encoding", True)
            if coding and coding.lower() != "identity"
        ]
        # One layer: a few bytes packed three times over unpack to gigabytes.
        if packed and [coding.lower() for coding in packed] not in (
            ["gzip"],
            ["x-gzip"],
        ):
            raise httpx.DecodingError("The answer is packed in a way we did not ask")
        # Unpacked here, so httpx is not to do it again.
        for header in ("content-encoding", "content-length"):
            if packed and header in response.headers:
                del response.headers[header]
        assert self._deadline is not None
        assert isinstance(response.stream, httpx.AsyncByteStream)
        response.stream = _LimitedStream(
            response.stream, bool(packed), self._max_bytes, self._deadline
        )


def client(
    *,
    allowed: Allowlist,
    max_bytes: int,
    seconds: float,
    https_only: bool = False,
    **options: Any,
) -> Client:
    """A client for addresses that come from outside (see the module's
    beginning). ``https_only`` holds for every hop, except to a host on the
    list."""
    return Client(
        max_bytes=max_bytes,
        seconds=seconds,
        transport=_CheckedTransport(allowed, https_only),
        # (The transport sees to the proxies.)
        trust_env=False,
        max_redirects=_MAX_REDIRECTS,
        **options,
    )
