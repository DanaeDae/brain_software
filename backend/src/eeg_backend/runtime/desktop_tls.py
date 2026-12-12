"""Manage the TLS identity and connection shutdown of the desktop server."""

import asyncio
import ipaddress
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from weakref import WeakSet

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from uvicorn import Config, Server


def make_windows_desktop_loop():
    from asyncio import ProactorEventLoop

    class DesktopLoop(ProactorEventLoop):
        def __init__(self):
            super().__init__()
            self.server_tls_transports = WeakSet()

        def _make_ssl_transport(
            self, rawsock, protocol, sslcontext, waiter=None, *, server_side=False, **kwargs,
        ):
            transport = super()._make_ssl_transport(
                rawsock, protocol, sslcontext, waiter, server_side=server_side, **kwargs,
            )
            if server_side:
                # Uvicorn only sees a connection once the TLS handshake completes.
                self.server_tls_transports.add(transport)
            return transport

    return DesktopLoop()


class WindowsDesktopTLSServer(Server):
    async def _wait_tasks_to_complete(self) -> None:
        transports = asyncio.get_running_loop().server_tls_transports
        # Uvicorn has stopped accepting connections. Its shutdown deadline still
        # applies to current handlers and bytes they have queued for sending.
        while not self.force_exit:
            if self.server_state.tasks:
                await asyncio.wait(self.server_state.tasks)
                continue

            writes_pending = False
            for transport in tuple(transports):
                # CPython exposes the TLS and socket write buffers separately.
                protocol = transport._ssl_protocol
                socket_transport = protocol._transport if protocol is not None else None
                if socket_transport is None:
                    continue
                if transport.get_write_buffer_size() or socket_transport.get_write_buffer_size():
                    writes_pending = True
                else:
                    transport.abort()
            if not writes_pending:
                return
            await asyncio.sleep(0.01)


def load_desktop_tls(config: Config) -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Digital EEG loopback")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]),
            critical=False,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    password = secrets.token_urlsafe(32)
    # SSLContext loads from paths. Remove the encrypted PEM as soon as it is loaded.
    with TemporaryDirectory(prefix="eeg-loopback-tls-") as directory:
        cert_path = Path(directory) / "certificate.pem"
        key_path = Path(directory) / "key.pem"
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_path.write_bytes(key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(password.encode("ascii")),
        ))
        config.ssl_certfile = cert_path
        config.ssl_keyfile = key_path
        config.ssl_keyfile_password = password
        try:
            config.load()
        finally:
            config.ssl_keyfile_password = None
    return cert.fingerprint(hashes.SHA256()).hex()
