"""Which addresses the capture browser may reach.

Rules (applied to every request the browser makes: navigations, redirects, frames, sub-resources):
- Only http, https, ws and wss leave the browser. data:, blob: and about: stay inside it and are allowed. file: and anything else is refused.
- A host that resolves to an address that is not globally reachable (loopback, private, link-local, shared 100.64.0.0/10,
  reserved, unspecified) or to a multicast address is refused,
  unless the user named that exact host:port as a capture target and passed --allow-local (a local dev server),
  or it is our own temporary file server.
- Link-local addresses (169.254.0.0/16 and fe80::/10, where cloud metadata services live) are refused even when named.
- Public addresses are allowed.

Known limit: the name is resolved here and again by the browser, so a DNS answer that changes in between (DNS rebinding)
is not fully covered. Redirect chains are walked and checked hop by hop before the browser follows them (capture.guard).
"""
import ipaddress
import socket
from urllib.parse import urlsplit

INTERNAL = ("data", "blob", "about")
NETWORK = {"http": 80, "https": 443, "ws": 80, "wss": 443}


def _bad_ip(ip) -> bool:
    ip = ipaddress.ip_address(ip)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    # is_private is False for 100.64.0.0/10 (carrier NAT, and VPNs such as Tailscale), so ask is_global as well
    return not ip.is_global or ip.is_private or ip.is_multicast or ip.is_reserved or getattr(ip, "is_site_local", False)


def _never(ip) -> bool:
    ip = ipaddress.ip_address(ip)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_link_local or ip.is_multicast or ip.is_unspecified


def endpoint(url):
    u = urlsplit(url)
    scheme = u.scheme.lower()
    if scheme not in NETWORK or not u.hostname:
        return None
    return u.hostname.lower().strip("[]"), u.port or NETWORK[scheme]


class Policy:
    def __init__(self, allow_local=(), resolver=None):
        self.allow_local = {(h.lower().strip("[]"), int(p)) for h, p in allow_local}
        self.resolve = resolver or (lambda host, port: {ai[4][0] for ai in socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)})
        self.refused = []          # (url, reason) blocked before connecting
        self.leaked = []           # (url, reason) reached anyway (a redirect hop): the capture must be discarded

    def allow_target(self, url):
        """The user named this URL: if it is local, allow exactly its host:port (never a link-local or metadata address)."""
        ep = endpoint(url)
        if ep and self._is_local(*ep) and not self._is_never(*ep):
            self.allow_local.add(ep)

    def is_local_url(self, url) -> bool:
        ep = endpoint(url)
        return bool(ep) and self._is_local(*ep)

    def _is_never(self, host, port) -> bool:
        try:
            return _never(host)
        except ValueError:
            pass
        try:
            return any(_never(ip.split("%")[0]) for ip in self.resolve(host, port))
        except OSError:
            return True

    def _is_local(self, host, port) -> bool:
        try:
            return _bad_ip(host)
        except ValueError:
            pass
        if host == "localhost" or host.endswith(".localhost"):
            return True
        try:
            return any(_bad_ip(ip.split("%")[0]) for ip in self.resolve(host, port))
        except OSError:
            return False

    def check(self, url):
        """(allowed, reason)."""
        scheme = urlsplit(url).scheme.lower()
        if scheme in INTERNAL:
            return True, ""
        ep = endpoint(url)
        if ep is None:
            return False, f"scheme not allowed: {scheme or '(none)'}"
        if ep in self.allow_local and not self._is_never(*ep):
            return True, ""
        host, port = ep
        try:
            if _bad_ip(host):
                return False, "private or local address"
        except ValueError:
            pass
        if host == "localhost" or host.endswith(".localhost"):
            return False, "private or local address"
        try:
            ips = self.resolve(host, port)
        except OSError as e:
            return False, f"cannot resolve: {e}"
        if any(_bad_ip(ip.split("%")[0]) for ip in ips):
            return False, "resolves to a private or local address"
        return True, ""

    def note(self, url):
        ok, why = self.check(url)
        if not ok:
            self.refused.append((url, why))
        return ok
