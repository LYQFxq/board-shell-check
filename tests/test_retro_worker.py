"""The CPU-bound worker must not share Tk's interpreter or retain a stale result."""
import os
from queue import Queue
from threading import Event
import unittest


def probe(action,request,events,cancel):
    if action=="crash":
        return
    events.put(("progress","准备"))
    if action=="cancel":
        cancel.wait(10)
    events.put(("done",(os.getpid(),request,cancel.is_set())))


class WorkerTests(unittest.TestCase):
    def test_private_process_delivers_one_terminal_message_and_honors_cancel(self):
        from board_shell.retro_worker import isolated
        for case in ("run","cancel","crash"):
            with self.subTest(case=case):
                flag=Event()

                class ProgressQueue(Queue):
                    def put(self, event):
                        super().put(event)
                        # The child is already running. A pre-set flag now
                        # prevents process creation and is tested separately.
                        if case=="cancel" and event[0]=="progress":
                            flag.set()

                events=ProgressQueue()
                isolated(probe,case,"样件",events,flag)
                if case=="crash":
                    self.assertEqual(events.get_nowait()[0],"error")
                else:
                    self.assertEqual(events.get_nowait(),("progress","准备"))
                    tag,(pid,name,stopped)=events.get_nowait()
                    self.assertEqual(tag,"done")
                    self.assertNotEqual(os.getpid(),pid)
                    self.assertEqual(name,"样件")
                    self.assertEqual(stopped,case=="cancel")
                self.assertTrue(events.empty())
