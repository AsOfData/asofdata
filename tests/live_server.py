"""Runs the dashboard on a free port of this PC, for tests that ask it over real HTTP."""

import socket
import threading
import time
from contextlib import contextmanager

import requests
import uvicorn


@contextmanager
def running(app):
    """Gives a function that gets a path."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    address = f"http://127.0.0.1:{listener.getsockname()[1]}"
    yield lambda path, **kwargs: requests.get(address + path, timeout=10, **kwargs)
    server.should_exit = True
    thread.join(timeout=10)
