"""Keep Python networking on loopback in the shipped service and its image worker."""

import socket
import sys


def loopback_only(event, args):
    if event == "socket.connect":
        sock, address = args
        if sock.family in {socket.AF_INET, socket.AF_INET6} and address[0] not in {
            "127.0.0.1",
            "::1",
            "localhost",
        }:
            raise PermissionError("本地模式禁止访问远程端点")
    elif event == "socket.getaddrinfo" and args[0] not in {
        None,
        "127.0.0.1",
        "::1",
        "localhost",
    }:
        raise PermissionError("本地模式禁止解析远程端点")


def install():
    sys.addaudithook(loopback_only)
