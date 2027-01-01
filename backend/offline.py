"""Local by default. Only a confirmed illustration request may open public TLS."""

from contextlib import contextmanager
from contextvars import ContextVar
import ipaddress
import socket
import sys

_destination = ContextVar("one_shot_tls", default=None)


@contextmanager
def authorized_https(host):
    # Scope to the generating thread. Resolve only the selected host, then restrict
    # connect() to the approved public addresses, including on repeated DNS lookup.
    token = _destination.set((host, set()))
    try:
        ips = {
            item[4][0]
            for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        }
        if not ips:
            raise PermissionError("地址无效")
        for address in ips:
            ip = ipaddress.ip_address(address)
            if (
                not ip.is_global
                or ip.is_multicast
                or ip.is_reserved
                or getattr(ip, "ipv4_mapped", None)
            ):
                raise PermissionError("仅支持公网 HTTPS 地址")
        _destination.set((host, ips))
        yield
    finally:
        _destination.reset(token)


def loopback_only(event, args):
    if event not in {"socket.connect", "socket.getaddrinfo"}:
        return
    approved = _destination.get()
    if event == "socket.connect":
        sock, address = args
        if sock.family not in {socket.AF_INET, socket.AF_INET6}:
            return
        if approved:
            if address[0] in approved[1] and address[1] == 443:
                return
        elif address[0] in {"127.0.0.1", "::1", "localhost"}:
            return
        raise PermissionError("本地模式禁止访问远程端点")
    if approved:
        if args[0] == approved[0] and args[1] == 443:
            return
    elif args[0] in {None, "127.0.0.1", "::1", "localhost"}:
        return
    raise PermissionError("本地模式禁止解析远程端点")


_installed = False


def install():
    global _installed
    if not _installed:
        sys.addaudithook(loopback_only)
        _installed = True
