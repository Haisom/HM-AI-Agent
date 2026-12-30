"""One local server at a time, with one replacement after a confirmed exit."""
from contextlib import ExitStack, contextmanager
from http.client import HTTPException


class LocalSession:
    def __init__(self, size, launch, stack):
        self.size = size
        self._stack = stack
        self._launch = launch
        self.restarted = False
        self._load()

    def _load(self):
        self.client, self.process = self._stack.enter_context(self._launch(self.size))

    def _ensure_alive(self):
        if self.process.poll() is None:
            return
        if self.restarted:
            raise RuntimeError("Local model stopped again. Save any task and reopen the chat.")
        self.restarted = True
        self._stack.close()
        print(f"[Recovery] Local server exited. Reloading {self.size}B once.", flush=True)
        self._load()

    def _call(self, operation, *, started=lambda: False):
        self._ensure_alive()
        try:
            return operation(self.client)
        except (OSError, HTTPException, RuntimeError):
            if self.process.poll() is None or started():
                raise
            self._ensure_alive()
            return operation(self.client)

    def count(self, messages):
        return self._call(lambda client: client.count(messages))

    def structured(self, instruction, text, schema, limit=160):
        return self._call(lambda client: client.structured(instruction, text, schema, limit))

    def reply(self, messages, limit, emit):
        # A visible prefix must never be silently duplicated after a disconnect.
        visible = False

        def forward(chunk):
            nonlocal visible
            visible = True
            emit(chunk)

        return self._call(lambda client: client.reply(messages, limit, forward),
                          started=lambda: visible)

    def __call__(self, text):
        return self._call(lambda client: client(text))


@contextmanager
def supervised(size, launch):
    with ExitStack() as stack:
        yield LocalSession(size, launch, stack)
