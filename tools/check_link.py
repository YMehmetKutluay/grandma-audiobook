"""Find out why the podcast link does not open on a network, and which storage service would work there.

Run it on the Mac while it is connected to the Wi-Fi that causes trouble (it needs no Docker, only Python 3):

    python3 tools/check_link.py                 checks the address in .env (PUBLIC_BASE_URL) and some alternatives
    python3 tools/check_link.py https://host/   checks one more address

For every service it tries, in order: the name lookup (with the network's own DNS and with 1.1.1.1 / 8.8.8.8), opening
a connection, the secure handshake, and one web request. The first step that fails shows what is blocked.
"""
import socket
import ssl
import struct
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

COMPARE = {
    "Cloudflare (any site)": "www.cloudflare.com",
    "Amazon S3": "s3.eu-central-1.amazonaws.com",
    "Google Cloud Storage": "storage.googleapis.com",
    "Backblaze B2": "f003.backblazeb2.com",
    "Bunny CDN": "bunny.net",
}
RESOLVERS = {"1.1.1.1": "1.1.1.1", "8.8.8.8": "8.8.8.8"}


def public_host_from_env() -> str | None:
    env = Path(__file__).resolve().parent.parent / ".env"
    if env.is_file():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("PUBLIC_BASE_URL="):
                return urlsplit(line.split("=", 1)[1].strip()).hostname
    return None


def system_lookup(host: str) -> list[str]:
    try:
        return sorted({info[4][0] for info in socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)})
    except OSError:
        return []


def resolver_lookup(host: str, server: str) -> list[str]:
    """A bare-bones DNS 'A' query over UDP, so the answer of a chosen resolver can be compared with the network's own."""
    query = struct.pack(">HHHHHH", 0x1234, 0x0100, 1, 0, 0, 0)
    query += b"".join(bytes([len(p)]) + p.encode() for p in host.split(".")) + b"\x00" + struct.pack(">HH", 1, 1)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(4)
    try:
        sock.sendto(query, (server, 53))
        data, _ = sock.recvfrom(2048)
    except OSError:
        return []
    finally:
        sock.close()
    answers, pos = struct.unpack(">H", data[6:8])[0], 12
    while data[pos] != 0:  # skip the question
        pos += data[pos] + 1
    pos += 5
    found = []
    for _ in range(answers):
        pos += 2 if data[pos] & 0xC0 == 0xC0 else 0
        kind, _, _, length = struct.unpack(">HHIH", data[pos : pos + 10])
        pos += 10
        if kind == 1 and length == 4:
            found.append(".".join(str(b) for b in data[pos : pos + 4]))
        pos += length
    return sorted(found)


def try_connect(host: str, ip: str) -> tuple[str, float]:
    started = time.time()
    try:
        raw = socket.create_connection((ip, 443), timeout=8)
    except OSError as exc:
        return f"connection failed ({exc.__class__.__name__})", time.time() - started
    try:
        context = ssl.create_default_context()
        with context.wrap_socket(raw, server_hostname=host) as tls:
            tls.sendall(f"HEAD / HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode())
            line = tls.recv(200).split(b"\r\n")[0].decode("latin-1")
            return f"ok ({line or 'no answer'})", time.time() - started
    except ssl.SSLCertVerificationError:
        return "connected, but the certificate is wrong (a block page?)", time.time() - started
    except (ssl.SSLError, ConnectionResetError, TimeoutError, OSError) as exc:
        return f"connected, but the secure handshake failed ({exc.__class__.__name__})", time.time() - started
    finally:
        raw.close()


def check(label: str, host: str) -> bool:
    print(f"\n{label}  ({host})")
    ips = system_lookup(host)
    if not ips:
        print("  name lookup with this network's DNS: FAILED")
    else:
        print(f"  name lookup with this network's DNS: {', '.join(ips)}")
    others = {}
    for name, server in RESOLVERS.items():
        others[name] = resolver_lookup(host, server)
        print(f"  name lookup with {name}: {', '.join(others[name]) or 'no answer'}")
    worked = False
    for ip in ips[:3]:
        result, seconds = try_connect(host, ip)
        print(f"  {ip}: {result} in {seconds:.1f}s")
        worked = worked or result.startswith("ok")
    if worked:
        print("  => reachable")
        return True
    # Nothing worked with the addresses this network's DNS gave. Try the ones other resolvers give.
    alternatives = [ip for v in others.values() for ip in v if ip not in ips][:3]
    for ip in alternatives:
        result, seconds = try_connect(host, ip)
        print(f"  {ip} (from 1.1.1.1 / 8.8.8.8): {result} in {seconds:.1f}s")
        if result.startswith("ok"):
            print("  => NOT reachable with this network's DNS, but reachable with other DNS servers. Change the DNS (README).")
            return False
    print("  => NOT reachable on this network" + ("" if ips else " (the name does not even resolve)"))
    return False


def main() -> None:
    targets = {}
    own = sys.argv[1] if len(sys.argv) > 1 else None
    if own:
        targets["Address you gave"] = urlsplit(own if "//" in own else "https://" + own).hostname
    elif public_host_from_env():
        targets["Your podcast storage (.env)"] = public_host_from_env()
    targets.update(COMPARE)
    results = {label: check(label, host) for label, host in targets.items()}
    print("\n" + "=" * 60)
    for label, ok in results.items():
        print(f"{'works     ' if ok else 'BLOCKED?  '} {label}")
    mine = next(iter(results.values()))
    others_ok = [label for label, ok in list(results.items())[1:] if ok]
    if mine:
        print("\nYour storage address opens on this network.")
    elif others_ok:
        print(f"\nYour storage address does not open here, but these do: {', '.join(others_ok)}.")
        print("Moving the podcast files to one of them should fix it (see README, 'The link does not open').")
    else:
        print("\nNothing opens. Check that this Mac is online.")


if __name__ == "__main__":
    main()
