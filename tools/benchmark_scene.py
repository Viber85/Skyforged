"""Conservative FMV and output-resolution observer for Heavenly Sword.

Observes only known log events, not in-engine cutscenes or visual gameplay.
All times are host log-receipt times in the boot's monotonic clock.
"""
import re

OPEN=re.compile(r"\[sys_fs\] open OK: .*[/\\]([^/\\\s]+\.bik)\s*$",re.I)
THREAD=re.compile(r'\[SYS\] sys_ppu_thread_create tid=(\d+) name="Bink (Audio|IO) Thread"')
EXIT=re.compile(r"\[THREAD (\d+)\].*-- thread finished")
SWAP=re.compile(r"window swapchain (\d+x\d+), \d+ images, format \d+")
LEVEL=re.compile(r"/content_neutral/levels/([^/' ]+/[^/' ]+\.wad)' -> fd \d+",re.I)
LIMIT=256

class SceneObserver:
    def __init__(self):
        self.movies=[]
        self.thread_map={}
        self.swapchains=[]
        self.levels=[]
        self.uncertain=False

    def observe(self,line,elapsed):
        if "window swapchain " in line:
            m=SWAP.search(line)
            if m:
                if len(self.swapchains)<LIMIT:
                    self.swapchains.append({"t":round(elapsed,3),"size":m[1]})
                else:
                    self.uncertain=True
        if "/content_neutral/levels/" in line and " -> fd " in line:
            m=LEVEL.search(line)
            if m:
                # Individual area/global WAD reads are streaming and preloads,
                # not reliable scene changes. Collapse to coarse level family.
                name=re.sub(r"_(area\d+|global)\.wad$","",m[1].lower())
                if not self.levels or self.levels[-1]["name"]!=name:
                    if len(self.levels)<LIMIT:
                        self.levels.append({"t":round(elapsed,3),"name":name})
                    else:
                        self.uncertain=True
        if ".bik" in line.lower():
            m=OPEN.search(line)
            if m:
                if len(self.movies)>=LIMIT:
                    self.uncertain=True
                    return
                if self.movies and self.movies[-1]["end_s"] is None:
                    self.uncertain=True
                self.movies.append({"name":m[1],"start_s":round(elapsed,3),
                                    "end_s":None,"threads":{},"finished":[]})
        if "Bink " in line and "sys_ppu_thread_create" in line:
            m=THREAD.search(line)
            if m:
                if not self.movies or self.movies[-1]["end_s"] is not None:
                    self.uncertain=True
                    return
                movie=self.movies[-1]
                tid,kind=m.groups()
                if kind in movie["threads"] or tid in self.thread_map:
                    self.uncertain=True
                    return
                movie["threads"][kind]=tid
                self.thread_map[tid]=movie
        if "-- thread finished" in line:
            m=EXIT.search(line)
            if m and m[1] in self.thread_map:
                movie=self.thread_map.pop(m[1])
                movie["finished"].append(m[1])
                if set(movie["threads"])=={"Audio","IO"} and set(movie["finished"])==set(movie["threads"].values()):
                    movie["end_s"]=round(elapsed,3)

    def report(self):
        return {"schema":1,"clock":"host_log_receipt","movies":[
            {k:m[k] for k in ("name","start_s","end_s")} for m in self.movies],
            "swapchains":self.swapchains,"levels":self.levels,
            "uncertain":self.uncertain,"gameplay_verified":False}

def window_reason(report,start,end):
    if not report or report.get("uncertain") or report.get("schema")!=1:
        return "missing or ambiguous FMV evidence"
    sizes=report.get("swapchains",[])
    if not sizes or any(s["size"]!="1280x720" for s in sizes):
        return "swapchain not fixed at 1280x720"
    movies=report.get("movies",[])
    # Unfinished FMV is not a valid test even if it starts after the window.
    if any(m["end_s"] is None for m in movies):
        return "FMV not observed to finish"
    if any(m["start_s"]<end and m["end_s"]>=start for m in movies):
        return "FMV overlaps measurement window"
    if not any(l["t"]<=start for l in report.get("levels",[])):
        return "no level resource observed before measurement"
    if any(start<l["t"]<end for l in report.get("levels",[])):
        return "level resource changed during measurement"
    return None

def signature(report):
    return ([m["name"] for m in report.get("movies",[])],
            [l["name"] for l in report.get("levels",[])])

def pair_window(left,right,seconds):
    """Choose one shared boot-relative 20s window after the last known FMV.
    This is not a verified gameplay window. Require same marker sequence.
    """
    if not left or not right or signature(left)!=signature(right):
        return None,"FMV or level marker sequence differs"
    movies=left["movies"]+right["movies"]
    if any(m["end_s"] is None for m in movies):
        return None,"FMV not observed to finish"
    # Common time range, not cherry-picked FPS: at least 15s after observed
    # last FMV and latest level transition in either boot.
    last=max([0]+[m["end_s"] for m in movies]+
             [l["t"] for l in left["levels"]+right["levels"]])
    start=max(100,int(last)+16)
    end=start+20
    if end>seconds:
        return None,"no shared post-FMV window remains"
    for r in (left,right):
        reason=window_reason(r,start,end)
        if reason:
            return None,reason
    return (start,end),None
