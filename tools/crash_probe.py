"""Optional quiet native-crash debugger (uses the same targeted ptrace helper)."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from stall_probe import Debugger
from validate_build import write_report


class CrashDebugger(Debugger):
    def __init__(self,out):
        self.out=out
        self.proc=None
        self.file=None
        self.status={"status":"gdb_not_installed"}
        exe=shutil.which("gdb")
        if not exe:
            return
        try:
            self.file=(out/"crash_backtrace.txt").open("w",encoding="utf-8")
            self.proc=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),"--helper",exe],
                stdin=subprocess.PIPE,stdout=self.file,stderr=subprocess.STDOUT,text=True,
                env={**os.environ,"DEBUGINFOD_URLS":""})
            self.status={"status":"ready"}
        except OSError as e:
            self.status={"status":"unavailable","reason":type(e).__name__}
            if self.file: self.file.close()
            self.file=None

    def start(self,pid):
        if self.status["status"]!="ready":
            return
        try:
            self.proc.stdin.write(str(pid)+"\n")
            self.proc.stdin.close()
            self.status={"status":"attached_requested"}
        except OSError as e:
            self.status={"status":"failed","reason":type(e).__name__}

    def finish(self):
        if self.proc:
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.file.close()
            with (self.out/"crash_backtrace.txt").open(errors="replace") as f:
                data=f.read(2*1024*1024)
            match=re.search(r"received signal (SIG(?:SEGV|BUS|ILL|ABRT|FPE|TRAP))",data)
            frames=len(re.findall(r"^#\d+\s",data,re.M))
            self.status={"status":"captured" if match and frames else "no_fatal_stack",
                         "signal":match[1] if match else None,"stack_frames":frames,
                         "gdb_return_code":self.proc.returncode}
        write_report(self.out,"crash_report.json",self.status)
        return self.status


def helper():
    exe=sys.argv[2]
    pid=sys.stdin.readline().strip()
    if not pid.isdecimal() or int(pid)<=1:
        return
    os.execv(exe,[exe,"--batch","-nx","-nh",
        "-iex","set auto-load off","-iex","set debuginfod enabled off",
        "-ex","set confirm off","-ex","set pagination off","-ex","set print frame-arguments none",
        "-ex","handle SIGTERM SIGPIPE SIGUSR1 SIGUSR2 nostop noprint pass",
        "-ex","handle SIGSEGV SIGBUS SIGILL SIGABRT SIGFPE stop print pass",
        "-ex","attach "+pid,"-ex","continue","-ex","info threads","-ex","thread apply all bt 16",
        "-ex","detach"])


if __name__=="__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--helper":
        helper()
