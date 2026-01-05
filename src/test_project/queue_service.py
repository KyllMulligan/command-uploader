import queue
import threading
import time


class QueueService:
    def __init__(self, processor, logger=None, sleep_between=1.0):
        """processor: callable(item_dict) -> None
        logger: callable(action, payload) -> None
        """
        self._q = queue.Queue()
        self._thread = None
        self._stop = threading.Event()
        self._processor = processor
        self._logger = logger
        self._sleep = float(sleep_between or 1.0)

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self, timeout=2.0):
        self._stop.set()
        # wake thread
        self._q.put(None)
        if self._thread:
            self._thread.join(timeout)

    def enqueue(self, item):
        """Put an item into the queue. Item should be a dict describing the command.
        Returns current queue size after enqueue.
        """
        self._q.put(item)
        if self._logger:
            try:
                self._logger("queue_enqueue", item)
            except Exception:
                pass
        return self._q.qsize()

    def size(self):
        """Return the current queue size (number of queued items)."""
        try:
            return self._q.qsize()
        except Exception:
            return 0

    def _run(self):
        while not self._stop.is_set():
            try:
                item = self._q.get()
                if item is None:
                    # sentinel for shutdown
                    continue
                # process item (ensure processor exceptions don't kill the loop)
                try:
                    if self._processor:
                        self._processor(item)
                    if self._logger:
                        try:
                            # safe filename extraction when item is a dict-like
                            self._logger(
                                "queue_processed",
                                {
                                    "item": getattr(
                                        item, "get", (lambda k, default=None: default)
                                    )("filename", "")
                                },
                            )
                        except Exception:
                            pass
                except Exception:
                    # swallow to continue processing later
                    pass
                # guaranteed pause between commands
                time.sleep(self._sleep)
            except Exception:
                # generic safety to keep the thread alive
                time.sleep(0.1)
