"""A small internet for tests: names, addresses and servers, all in this process.

The code under test connects as it always does. Underneath, a name has the
addresses a test gave it, and a connection to an address goes to the server
the test put there. Nothing leaves the machine: any other name is not found,
and any other address refuses.
"""

import asyncio
import gzip
import socket
import ssl
from asyncio import selector_events
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

# Two addresses of the internet, and one of its IPv6 ones.
PUBLIC = "93.184.216.34"
PUBLIC_2 = "93.184.216.35"
PUBLIC_V6 = "2606:2800:21f:cb07::34"


@dataclass
class Request:
    address: str
    path: str
    headers: dict[str, str]


Answer = Callable[[Request], bytes | AsyncIterator[bytes]]


def reply(
    body: bytes = b"",
    content_type: str = "text/plain",
    status: str = "200 OK",
    **headers: str,
) -> bytes:
    lines = [f"HTTP/1.1 {status}", f"Content-Type: {content_type}"]
    lines += [f"{name.replace('_', '-')}: {value}" for name, value in headers.items()]
    lines += [f"Content-Length: {len(body)}", "", ""]
    return "\r\n".join(lines).encode() + body


def redirect(to: str) -> bytes:
    return reply(status="302 Found", Location=to)


def packed(size: int, layers: int = 1) -> bytes:
    """So many bytes of nothing, as gzip."""
    data = bytes(size)
    for _ in range(layers):
        data = gzip.compress(data, mtime=0)
    return data


@dataclass
class Internet:
    # A name's addresses. A list of lists is what it answers one time after
    # another; the last one stays.
    names: dict[str, list] = field(default_factory=dict)
    looked_up: list[str] = field(default_factory=list)
    # Every address a connection was made to, whether a server was there or
    # not.
    reached: list[str] = field(default_factory=list)
    seen: list[Request] = field(default_factory=list)
    _ports: dict[tuple[str, int], int] = field(default_factory=dict)
    _servers: list[asyncio.Server] = field(default_factory=list)

    def _addresses(self, name: str) -> list[str]:
        answers = self.names.get(name)
        if not answers:
            raise socket.gaierror(f"no such name: {name}")
        if isinstance(answers[0], list):
            return answers.pop(0) if len(answers) > 1 else answers[0]
        return answers

    def install(self, monkeypatch) -> None:
        real_getaddrinfo = socket.getaddrinfo

        def getaddrinfo(host, port, *args, **options):
            name = host.decode() if isinstance(host, bytes) else host
            # (As the real one does with a name that is not ASCII.)
            name = name.encode("idna").decode()
            self.looked_up.append(name)
            try:
                socket.inet_aton(name)
                addresses = [name]
            except OSError:
                addresses = [name] if ":" in name else self._addresses(name)
            return [
                info
                for address in addresses
                for info in real_getaddrinfo(address, port, *args, **options)
            ]

        real_connect = selector_events.BaseSelectorEventLoop.sock_connect

        async def sock_connect(loop, sock, address):
            self.reached.append(address[0])
            port = self._ports.get((address[0], address[1]))
            if port is None:
                raise ConnectionRefusedError(f"nobody at {address}")
            here = "::ffff:127.0.0.1" if sock.family == socket.AF_INET6 else "127.0.0.1"
            return await real_connect(loop, sock, (here, port))

        monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
        monkeypatch.setattr(
            selector_events.BaseSelectorEventLoop, "sock_connect", sock_connect
        )

    async def serve(
        self,
        address: str,
        answer: Answer | bytes,
        port: int | None = None,
        tls: ssl.SSLContext | None = None,
    ) -> None:
        async def handle(reader, writer):
            try:
                while True:
                    head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1")
                    first, *lines = head.strip().split("\r\n")
                    headers = dict(line.split(": ", 1) for line in lines)
                    request = Request(
                        address,
                        first.split(" ")[1],
                        {name.lower(): value for name, value in headers.items()},
                    )
                    self.seen.append(request)
                    given = answer if isinstance(answer, bytes) else answer(request)
                    if isinstance(given, bytes):
                        writer.write(given)
                        await writer.drain()
                        continue
                    async for part in given:
                        writer.write(part)
                        await writer.drain()
                    return
            except (OSError, asyncio.IncompleteReadError):
                pass
            finally:
                writer.close()

        server = await asyncio.start_server(handle, "127.0.0.1", 0, ssl=tls)
        self._servers.append(server)
        port = port or (443 if tls else 80)
        self._ports[address, port] = server.sockets[0].getsockname()[1]

    def close(self) -> None:
        for server in self._servers:
            server.close()


class Authority:
    """Signs certificates that the code under test accepts."""

    def __init__(self, directory: Path):
        self._directory = directory
        self._key = ec.generate_private_key(ec.SECP256R1())
        self._name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test CA")])
        self.file = directory / "ca.pem"
        self.file.write_bytes(
            self._certificate(
                self._name,
                self._key,
                x509.BasicConstraints(ca=True, path_length=None),
            )
        )

    def _certificate(self, subject, key, extension) -> bytes:
        now = datetime.now(UTC)
        return (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(self._name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=1))
            .add_extension(
                extension, critical=isinstance(extension, x509.BasicConstraints)
            )
            # (The rest is what Python 3.13 and later ask for.)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    key_cert_sign=key is self._key,
                    crl_sign=False,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
                critical=False,
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(
                    self._key.public_key()
                ),
                critical=False,
            )
            .sign(self._key, hashes.SHA256())
            .public_bytes(serialization.Encoding.PEM)
        )

    def server(self, name: str) -> ssl.SSLContext:
        """What a server needs that is to be known by this name."""
        key = ec.generate_private_key(ec.SECP256R1())
        file = self._directory / f"{name}.pem"
        file.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            + self._certificate(
                x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]),
                key,
                x509.SubjectAlternativeName([x509.DNSName(name)]),
            )
        )
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(file)
        return context
