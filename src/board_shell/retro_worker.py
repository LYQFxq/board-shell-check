"""Isolate CPU and cyclic garbage collection from Tk. Pipes are parent/child only."""
from __future__ import annotations

import multiprocessing


class _Outbound:
    def __init__(self,writer):
        self.writer=writer

    def put(self,event):
        self.writer.send(event)


def _run(worker,action,payload,writer,stop):
    try:
        worker(action,payload,_Outbound(writer),stop)
    except Exception as exc:
        writer.send(("error",str(exc)))
    finally:
        writer.close()


def isolated(worker,action,payload,events,cancel):
    """Run from the event bridge thread. No UI objects, public ports or result files."""
    # Coalesce edits made immediately after opening a demo. Wait only on
    # the bridge thread. A canceled attempt still completes the UI handshake.
    if cancel.is_set() or (action=="compute" and cancel.wait(.030)):
        events.put(("error","已取消旧条件的计算。"))
        return
    process=None
    reader=writer=None
    last=("error","试装计算未正常结束，未采用任何结果。请重试或检查可用内存。")
    try:
        ctx=multiprocessing.get_context("spawn")
        reader,writer=ctx.Pipe(duplex=False)
        stop=ctx.Event()
        if cancel.is_set():
            last=("error","已取消旧条件的计算。")
            return
        process=ctx.Process(target=_run,args=(worker,action,payload,writer,stop),
                            name="BoardShell-Fit",daemon=True)
        process.start()
        writer.close()
        while True:
            if cancel.is_set() and not stop.is_set():
                stop.set()
            if reader.poll(.035):
                event=reader.recv()
                if event[0]!="progress":
                    last=event
                    break
                events.put(event)
            elif not process.is_alive() and not reader.poll():
                break
    except (EOFError,BrokenPipeError):
        pass
    except Exception as exc:
        last=("error","无法完成独立试算。"+str(exc))
    finally:
        if writer is not None:
            writer.close()
        if reader is not None:
            reader.close()
        if process is not None and process.pid is not None:
            # Cancellation is cooperative so an active EDA session still closes.
            process.join()
            if process.exitcode:
                last=("error",f"试装进程异常结束（{process.exitcode}），请检查模型及可用内存。")
            process.close()
        events.put(last)
