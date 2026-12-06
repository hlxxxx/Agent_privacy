"""One offline worker, reusable between jobs and terminable at task cancellation."""

import asyncio
import multiprocessing
import signal
import time


def serve(connection):
    from . import offline

    signal.signal(signal.SIGINT, signal.SIG_IGN)
    offline.install()
    from . import detectors, exporting

    while True:
        try:
            op, args = connection.recv()
        except EOFError:
            break
        try:
            if op == "export.render":
                result = exporting.render(*args)
            elif op == "export.verify":
                result = exporting.verify(*args)
            else:
                result = detectors.execute(op, *args)
            message = ("OK", result)
        except detectors.Unsupported:
            message = ("NOT_SUPPORTED", None)
        except exporting.VerificationError as exc:
            message = ("FAILED", exc.detail)
        except Exception:
            message = ("FAILED", None)
        connection.send(message)
        result = message = args = None


class Worker:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.proc = self.pipe = None

    def stop(self):
        if self.proc:
            self.proc.terminate()
            self.proc.join(2)
            if self.proc.is_alive():
                self.proc.kill()
                self.proc.join()
            self.proc.close()
            self.proc = None
        if self.pipe:
            self.pipe.close()
            self.pipe = None

    async def run(self, op, *args, timeout=30):
        async with self.lock:
            if not self.proc or not self.proc.is_alive():
                self.stop()
                ctx = multiprocessing.get_context("spawn")
                self.pipe, child = ctx.Pipe()
                self.proc = ctx.Process(target=serve, args=(child,), daemon=True)
                self.proc.start()
                child.close()
            try:
                self.pipe.send((op, args))
                deadline = time.monotonic() + timeout
                while not self.pipe.poll():
                    if time.monotonic() >= deadline:
                        self.stop()
                        return "TIMEOUT", None
                    if not self.proc.is_alive():
                        self.stop()
                        return "FAILED", None
                    await asyncio.sleep(0.015)
                return self.pipe.recv()
            except asyncio.CancelledError:
                self.stop()
                raise
            except (EOFError, BrokenPipeError, OSError):
                self.stop()
                return "FAILED", None
