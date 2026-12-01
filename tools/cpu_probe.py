"""Low-frequency Linux thread CPU sampling; no debugger or guest instrumentation."""
import os
import threading
import time
from pathlib import Path

def parse_stat(text):
    end=text.rfind(")")
    start=text.find("(")
    if start<0 or end<start:
        raise ValueError("Invalid proc stat")
    fields=text[end+2:].split()
    if len(fields)<20:
        raise ValueError("Short proc stat")
    return {"name":text[start+1:end][:64],"state":fields[0],
            "ticks":int(fields[11])+int(fields[12]),"start":int(fields[19])}

class CPUProbe:
    def __init__(self,pid,started,interval=2.0):
        self.root=Path("/proc")/str(pid)/"task"
        self.started=started
        self.interval=interval
        self.hz=os.sysconf("SC_CLK_TCK")
        self.samples=[]
        self.gpus=[]
        for card in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
            try:
                if card.name[4:].isdigit() and (card/"device/vendor").read_text().strip()=="0x1002":
                    busy=card/"device/gpu_busy_percent"
                    if busy.is_file():
                        self.gpus.append((card.name,busy))
            except OSError:
                pass
        self.totals={}
        self.previous={}
        self.last=None
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()

    def sample(self):
        now=time.monotonic()
        current={}
        try:
            tasks=list(self.root.iterdir())
        except OSError:
            return False
        for task in tasks[:1024]:
            try:
                tid=int(task.name)
                row=parse_stat((task/"stat").read_text())
                try:
                    row["wait_channel"]=(task/"wchan").read_text().strip()[:80]
                except OSError:
                    row["wait_channel"]=""
                key=(tid,row["start"])
                current[key]=row
            except (OSError,ValueError,IndexError):
                continue
        if not current:
            return False
        elapsed=now-self.last if self.last is not None else 0
        if elapsed>0:
            rows=[]
            for key,row in current.items():
                old=self.previous.get(key)
                if old is None:
                    continue
                ticks=max(0,row["ticks"]-old["ticks"])
                self.totals[key]=self.totals.get(key,0)+ticks
                rows.append({"tid":key[0],"name":row["name"],"state":row["state"],
                             "cpu_pct":round(100*ticks/self.hz/elapsed,2),
                             "wait_channel":row["wait_channel"]})
            rows.sort(key=lambda r:r["cpu_pct"],reverse=True)
            states={}
            for row in current.values():
                state=row["state"]
                states[state]=states.get(state,0)+1
            gpu={}
            for name,path in self.gpus:
                try:
                    value=int(path.read_text().strip())
                    if 0<=value<=100: gpu[name]=value
                except (OSError,ValueError): pass
            self.samples.append({"t":round(now-self.started,2),"interval_s":round(elapsed,3),"gpu_busy_pct":gpu,
                                 "cpu_pct":round(sum(r["cpu_pct"] for r in rows),2),
                                 "threads":len(current),"states":states,
                                 "top":rows[:16]})
        self.previous=current
        self.last=now
        return True

    def run(self):
        # Bound capture size; a process that ends stops the sampler as well.
        for _ in range(301):
            if self.stop.is_set() or not self.sample():
                break
            if self.stop.wait(self.interval):
                break

    def finish(self):
        self.stop.set()
        self.thread.join(timeout=3)
        return {"schema":2,"sample_count":len(self.samples),"clock_ticks_per_second":self.hz,
                "samples":self.samples,"note":"100% is one CPU core. CPU delta only for threads observed in consecutive samples. Short-lived threads may be missed; names are host thread names, not guest-function attribution."}
