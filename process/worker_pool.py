"""Small daemon worker pool for bounded background activity.

Tk callbacks never execute on these workers; results must be marshalled with
root.after by the submitting task, as in MonitorApp.
"""
from queue import Queue, Full, Empty
from threading import Thread, Event
import logging


class BackgroundWorkerPool:
    def __init__(self, workers=3, queue_size=24):
        self._queue = Queue(maxsize=queue_size)
        self._closed = Event()
        self._threads = [
            Thread(target=self._run, name=f"ResourceMonitor-worker-{i+1}", daemon=True)
            for i in range(max(1, workers))
        ]
        for thread in self._threads:
            thread.start()

    def submit(self, fn, *args, **kwargs):
        if self._closed.is_set():
            return False
        try:
            self._queue.put_nowait((fn, args, kwargs))
            return True
        except Full:
            logging.warning("后台任务队列已满，跳过任务：%s", getattr(fn, "__name__", fn))
            return False

    def _run(self):
        while not self._closed.is_set():
            try:
                item = self._queue.get(timeout=0.25)
            except Empty:
                continue
            if item is None:
                self._queue.task_done()
                return
            fn, args, kwargs = item
            try:
                if not self._closed.is_set():
                    fn(*args, **kwargs)
            except Exception:
                logging.exception("后台任务执行失败：%s", getattr(fn, "__name__", fn))
            finally:
                self._queue.task_done()

    def shutdown(self):
        if self._closed.is_set():
            return
        self._closed.set()
        # 不等待正在进行的第三方进程操作；worker 为 daemon，进程退出不被卡住。
        while True:
            try:
                self._queue.get_nowait()
                self._queue.task_done()
            except Empty:
                break
