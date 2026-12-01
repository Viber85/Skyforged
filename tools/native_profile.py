"""Optional unprivileged native sampling, with no change to the guest runtime."""
import os
import shutil
import signal
import subprocess
from pathlib import Path

class NativeProfile:
    def __init__(self,pid,out):
        self.out=Path(out)
        self.data=self.out/"native-perf.data"
        self.err=self.out/"native-perf.stderr"
        self.proc=None
        self.tool=shutil.which("perf",path="/usr/bin:/bin:/usr/sbin:/sbin")
        self.result={"schema":1,"status":"unavailable","note":"Optional host CPU-clock samples, not guest instructions or GPU timings. No sudo or changes to kernel permissions."}
        if not self.tool:
            self.result["reason"]="Host perf executable not found"
            return
        try:
            # No call stacks, no system-wide capture. Restrict samples to this process.
            # Use a low sample rate and user-space events only.
            with self.err.open("wb") as err:
                self.proc=subprocess.Popen([self.tool,"record","-q","-F","49","-e","cpu-clock:u",
                    "-p",str(pid),"-o",str(self.data)],stdout=subprocess.DEVNULL,stderr=err)
            self.result["status"]="recording"
        except OSError as error:
            self.result["reason"]=str(error)[:240]

    def finish(self):
        if self.proc is None:
            return self.result
        if self.proc.poll() is None:
            try:
                self.proc.send_signal(signal.SIGINT)
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            except ProcessLookupError:
                self.proc.wait()
        self.result["record_return_code"]=self.proc.returncode
        try:
            if self.err.is_file():
                with self.err.open("rb") as f:
                    self.result["record_diagnostics"]=f.read(4000).decode("utf-8","replace")
            if not self.data.is_file() or self.data.stat().st_size==0:
                self.result["status"]="unavailable"
                return self.result
            env=dict(os.environ,LC_ALL="C",PAGER="cat",PERF_PAGER="cat")
            report=subprocess.run([self.tool,"report","--stdio","--no-children","--percent-limit","0.5",
                "--sort","dso,symbol","-i",str(self.data)],env=env,stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,text=True,errors="replace",timeout=30)
            self.result["report_return_code"]=report.returncode
            self.result["report"]=report.stdout[:32000]
            self.result["report_diagnostics"]=report.stderr[:2000]
            self.result["status"]="completed" if report.returncode==0 and report.stdout.strip() else "unavailable"
        except (OSError,subprocess.TimeoutExpired) as error:
            self.result.update(status="unavailable",reason=str(error)[:240])
        finally:
            # Do not export raw samples, memory maps or perf data.
            self.data.unlink(missing_ok=True)
            self.err.unlink(missing_ok=True)
        return self.result
