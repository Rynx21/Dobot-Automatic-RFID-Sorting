import queue
import threading
import time


class RaspberryStatusMonitor:
    def __init__(self, app, interval_seconds=5):
        self.app = app
        self.interval_seconds = interval_seconds
        self.running = False
        self.thread = None
        self.latest = {
            "connected": False,
            "status": "offline",
            "message": "Not connected",
        }
        self._lock = threading.Lock()
        self._subscribers = set()

    def subscribe(self):
        subscriber = queue.Queue(maxsize=100)
        with self._lock:
            self._subscribers.add(subscriber)
            subscriber.put_nowait(dict(self.latest))
        return subscriber

    def unsubscribe(self, subscriber):
        with self._lock:
            self._subscribers.discard(subscriber)

    def start(self):
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(
            target=self._poll_loop,
            name="raspberry-status-monitor",
            daemon=True,
        )
        self.thread.start()

    def stop(self):
        self.running = False

    def status(self):
        with self._lock:
            return dict(self.latest)

    def _publish(self, payload):
        with self._lock:
            self.latest = dict(payload)
            subscribers = list(self._subscribers)
        for subscriber in subscribers:
            try:
                subscriber.put_nowait(payload)
            except queue.Full:
                try:
                    subscriber.get_nowait()
                    subscriber.put_nowait(payload)
                except queue.Empty:
                    pass

    def _poll_loop(self):
        while self.running:
            with self.app.app_context():
                from .network_client import RaspberryClient

                result = RaspberryClient().get_status()
            self._publish(result)
            time.sleep(self.interval_seconds)
