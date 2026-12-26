"""Hard offline mode: once installed, every network call in this process fails.

GestureScroll never needs the internet (the hand model is a local file), so
install() runs first thing at startup and stays for the life of the process.
"""
import socket


class OfflineError(OSError):
    def __init__(self, *_):
        super().__init__("GestureScroll is offline: network access is disabled")


def _refuse(*args, **kwargs):
    raise OfflineError()


_installed = False


def install() -> None:
    global _installed
    if _installed:
        return
    socket.socket.connect = _refuse
    socket.socket.connect_ex = _refuse
    socket.socket.sendto = _refuse
    socket.create_connection = _refuse
    socket.getaddrinfo = _refuse
    socket.gethostbyname = _refuse
    socket.gethostbyname_ex = _refuse
    _installed = True
