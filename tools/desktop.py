"""Native Qt widgets for the existing authenticated local launcher API."""
import json
from desktop_build_monitor import BuildPanel
from runtime_registry import available_runtimes
import threading
import urllib.request
import urllib.error
from pathlib import Path
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,
    QFormLayout,QLabel,QLineEdit,QPushButton,QComboBox,QListWidget,QStackedWidget,
    QPlainTextEdit,QProgressBar,QFileDialog,QMessageBox,QScrollArea,QGridLayout)

# Shared diagnostic routing policy; action names and defaults remain unchanged.
TIMED_DIAGNOSTICS = frozenset(("performance-test","low-latency-test","timeline-test","rsx-batch-test","rsx-direct-test","rsx-present-thread-test","rsx-batch-1024-test","rsx-snapshot-batch-test","rsx-color-init-test","rsx-texture-retire-test","fast-spu-discovery","rsx-profiler","rsx-color-retire-test","rsx-inflight-test","rsx-vertex-test"))
DISPATCH_DIAGNOSTICS = TIMED_DIAGNOSTICS - {"performance-test", "low-latency-test", "timeline-test"}
UNTIMED_FALLBACK_DETAILS = TIMED_DIAGNOSTICS | {"quiet-stall", "crash-spurs", "dma-source"}

class Window(QMainWindow):
    def __init__(self,url,token):
        super().__init__()
        self.url=url; self.token=token; self.state={}; self.restored=False
        self.actions=[]; self.fields={}; self.last_log=None; self.closing=False
        self.was_building=False; self.variant_choices=[]
        self.setWindowTitle("Skyforged Dev")
        self.resize(1050,730); self.setMinimumSize(720,520)
        root=QWidget(); self.setCentralWidget(root); layout=QHBoxLayout(root)
        self.nav=nav=QListWidget(); nav.setFixedWidth(140); layout.addWidget(nav)
        right=QVBoxLayout(); layout.addLayout(right,1)
        self.head=QLabel("SKYFORGED  /  DEVELOPMENT"); self.head.setStyleSheet("font-size:20px;font-weight:700;color:#e1c49b")
        right.addWidget(self.head)
        self.status=QLabel("Starting…"); right.addWidget(self.status)
        self.stack=QStackedWidget(); right.addWidget(self.stack,1)
        self.pages={}
        for name in ("Overview","Game files","Build","Runtime","AutoBench","Controllers","Diagnostics","Advanced","Settings"):
            nav.addItem(name); page=QWidget(); form=QVBoxLayout(page); form.setAlignment(Qt.AlignTop)
            scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(page)
            self.stack.addWidget(scroll); self.pages[name]=form
        nav.currentRowChanged.connect(self.stack.setCurrentIndex); nav.setCurrentRow(0)
        self._build_overview_page()
        self._build_game_files_page()
        self._build_build_page()
        self._build_runtime_page()
        self._build_autobench_page()
        self._build_controllers_page()
        self._build_advanced_page()
        self._build_diagnostics_page()
        self._build_settings_page()
        self.progress=QProgressBar(); right.addWidget(self.progress)
        self.log=QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMinimumHeight(72); self.log.setMaximumHeight(110); self.log.document().setMaximumBlockCount(1200); right.addWidget(self.log); self.log.hide()
        bar=QHBoxLayout(); right.addLayout(bar); self.cancel=QPushButton("Cancel / stop game"); self.cancel.clicked.connect(lambda:self.post("cancel")); bar.addWidget(self.cancel); bar.addStretch()
        self.log_toggle=QPushButton("Show log"); self.log_toggle.setCheckable(True); bar.addWidget(self.log_toggle)
        self.log_toggle.toggled.connect(self.toggle_log)
        self.timer=QTimer(self); self.timer.timeout.connect(self.refresh); self.timer.start(900); self.refresh()
    def _build_overview_page(self):
        p=self.pages["Overview"]; self.summary=QLabel(); self.summary.setWordWrap(True); p.addWidget(self.summary)
        self.button(p,"Build optimized runtime (O1)","optimized-build"); self.button(p,"Launch game","launch-game")
        self.button(p,"Run boot test with assets","boot-assets")

    def _build_game_files_page(self):
        p=self.pages["Game files"]
        for key,label,folder in (("elf","Decrypted EBOOT.elf",False),("disc","Disc directory",True),("update","Optional game update",True)):
            p.addWidget(QLabel(label)); row=QHBoxLayout(); field=QLineEdit(); self.fields[key]=field; row.addWidget(field)
            btn=QPushButton("Browse…"); btn.clicked.connect(lambda checked=False,k=key,f=folder:self.browse(k,f)); row.addWidget(btn); p.addLayout(row)
        self.button(p,"Verify & analyze","analyze"); self.button(p,"Prepare asset test copy","prepare-assets")

    def _build_build_page(self):
        p=self.pages["Build"]
        self.button(p,"Build optimized runtime (O1)","optimized-build")
        self.button(p,"Build Next Runtime (experimental)","next-build")
        self.build_panel=BuildPanel(); p.addWidget(self.build_panel)
        self.build_summary=QLabel("No optimized build started in this session."); self.build_summary.setWordWrap(True); p.addWidget(self.build_summary)
        self.button(p,"Open results","open")
        back=QPushButton("Back to Overview"); back.clicked.connect(lambda:self.nav.setCurrentRow(0)); p.addWidget(back)
        self.button(p,"Setup / repair tools","setup"); self.combo(p,"jobs","Compiler jobs",[(str(i),i) for i in (1,2,4,8,12)],2)
        for label,action in (("Run PPU & SPU analysis","probe"),("Generate fixed PPU","lift-fixed"),("Validate PPU","validate"),("Recompile embedded SPU","spu"),("Generate SPU policy candidate","policy-generate")): self.button(p,label,action)

    def _build_runtime_page(self):
        p=self.pages["Runtime"]; self.combo(p,"run","Previous completed lift",[],"")
        self.combo(p,"variant","Runtime (available builds)",[("Optimized O1","optimized")],"optimized")
        self.combo(p,"seconds","Boot duration",[(str(i)+" s",i) for i in (30,60,120,180,300)],180)
        self.combo(p,"driver","Video driver",[(i,i) for i in ("x11","wayland","auto")],"x11")
        self.combo(p,"engine","RSX engine",[("Dispatch (guest shaders)","dispatch"),("Vtable","vtable")],"dispatch")
        self.combo(p,"detailed","Diagnostics",[("Quiet + real SPURS / stall capture","quiet-stall"),("Detailed","on"),("Quiet","off"),("Crash capture","crash"),("Crash capture + real SPURS","crash-spurs"),("Real SPURS","spurs"),("Frame timeline (100–120 s)","timeline-test"),("Frames in flight (experimental)","rsx-inflight-test"),("RSX performance profiler","rsx-profiler")],"quiet-stall")
        for label,action in (("Classic: boot test with assets","boot-assets"),("Classic: launch game","launch-game"),("Next: timed boot (experimental)","next-boot"),("Next: launch game (experimental)","next-launch")): self.button(p,label,action)

    def _build_autobench_page(self):
        p=self.pages["AutoBench"]; info=QLabel("Repeatability A/A: identical synchronous color-retirement profiles. Frames in Flight and Vertex Fast disabled. Use 300 s, record all virtual Controller inputs manually from startup, including initial Cross and cutscene skips. Vertex stage profiling samples CPU geometry preparation and declared attribute formats. Both arms use Single Present and batch 512. GPU timestamp profiling remains separately available. Guest flip cadence is primary. Inspect visuals during each run. Both require the new O1 runtime, fixed 1280x720, and matching FMV/level markers. Gameplay is not visually verified. Results stay local."); info.setWordWrap(True); p.addWidget(info)
        self.checkpoint_status=QLabel("No checkpoint pinned"); self.checkpoint_status.setWordWrap(True); p.addWidget(self.checkpoint_status)
        self.combo(p,"checkpoint_boot","Checkpoint source (finished boot)",[],"")
        self.pin_button=self.button(p,"Create benchmark checkpoint","checkpoint-pin")
        self.combo(p,"checkpoint_mode","Benchmark save mode",[("Use pinned checkpoint if available","pinned"),("Fresh boot (ignore checkpoint)","fresh")],"pinned")
        self.button(p,"Record full session (300 s)","autobench-learn")
        self.button(p,"Run A/A (2 boots)","autobench")
        self.button(p,"Run repeated A/A (6 boots)","autobench-repeat")
        self.button(p,"Run single present A/B (2 boots)","autobench-single-present")
        self.button(p,"Confirm single present A/B (6 boots)","autobench-single-repeat")
        self.button(p,"Run RSX Core Affinity A/B (2 boots)","autobench-affinity")
        self.button(p,"Run Vertex Reuse A/B (2 boots)","autobench-vertex-reuse")
        self.button(p,"Run Remap Fast A/B (2 boots)","autobench-remap-fast")
        self.button(p,"Run Packed SIMD A/B (2 boots)","autobench-packed-simd")
        self.button(p,"Run SNORM SIMD A/B (2 boots)","autobench-snorm-simd")
        self.button(p,"Run vertex stage profiling (2 boots)","autobench-vertex-stage")
        self.button(p,"Run GPU timestamp profiling (2 boots)","autobench-gpu-timestamp")
        self.button(p,"Run batch 512 vs 1024 A/B (2 boots)","autobench-single-batch")
        self.button(p,"Run single present + pipeline A/B (2 boots)","autobench-single-pipeline")
        self.button(p,"Run pipeline memo A/B (2 boots)","autobench-pipeline-memo")
        self.button(p,"Open results","open")

    def _build_controllers_page(self):
        p=self.pages["Controllers"]; self.button(p,"Detect & test controller","controller-test"); self.button(p,"Test vibration","controller-rumble"); self.button(p,"Test controller in game (300 s)","rsx-batch-test"); self.padinfo=QLabel(); p.addWidget(self.padinfo); grid=QGridLayout(); p.addLayout(grid); self.pads=[]
        for i,k in enumerate(("up","down","left","right","cross","circle","square","triangle","start","select","l1","r1","l2","r2","l3","r3")):
            btn=QPushButton(k.title()); btn.clicked.connect(lambda checked=False,k=k:self.post("pad-press",button=k)); grid.addWidget(btn,i//4,i%4); self.pads.append(btn)

    def _build_advanced_page(self):
        p=self.pages["Advanced"]
        p.addWidget(QLabel("Legacy build and recovery tools"))
        for label,action in (("Generate original PPU","lift"),("Build scaffold","build"),("Compile first PPU chunk","compile-first"),("Compile all PPU chunks","compile-all"),("Configure native runtime","runtime-configure"),("Build native runtime","runtime-build"),("Build policy runtime O0","policy-build"),("Empty boot test","boot-empty"),("Extract observed SPU workload","extract-workload"),("Recover menu from previous tests","autobench-history")): self.button(p,label,action)
        p.addWidget(QLabel("SPU discovery"))
        self.discovery_summary=QLabel("No discovery test yet"); self.discovery_summary.setWordWrap(True); p.addWidget(self.discovery_summary)
        self.button(p,"Run fast SPU discovery (300 s)","fast-spu-discovery"); self.button(p,"Run discovery test (300 s)","discovery-test")
        self.button(p,"Run DMA source capture (300 s)","dma-source")
        p.addWidget(QLabel("Archived renderer experiments"))
        self.button(p,"Descriptor memo A/B (experimental, slower)","autobench-descriptor-memo")
        self.button(p,"Vertex worker A/B (experimental, slower)","autobench-vertex-worker")
        self.button(p,"Run vertex preparation test (300 s)","rsx-vertex-test"); self.button(p,"Run color attachment retirement test (300 s)","rsx-color-retire-test"); self.button(p,"Run performance test (300 s)","performance-test"); self.button(p,"Run low latency test (300 s)","low-latency-test"); self.button(p,"Run batch 512 + flush profile (300 s)","rsx-batch-test"); self.button(p,"Run batch 1024 + flush profile (300 s)","rsx-batch-1024-test"); self.button(p,"Run snapshot batching test (300 s)","rsx-snapshot-batch-test"); self.button(p,"Run color target batching test (300 s)","rsx-color-init-test"); self.button(p,"Run deferred texture release test (300 s)","rsx-texture-retire-test"); self.button(p,"Run RSX direct present test (300 s)","rsx-direct-test"); self.button(p,"Run RSX present thread test (300 s)","rsx-present-thread-test")
        self.discovery_rows=QPlainTextEdit(); self.discovery_rows.setReadOnly(True); p.addWidget(self.discovery_rows)

    def _build_diagnostics_page(self):
        p=self.pages["Diagnostics"]; self.button(p,"Run frames in flight test (300 s)","rsx-inflight-test"); self.button(p,"Run RSX performance profiler (300 s)","rsx-profiler"); self.button(p,"Run frame timeline test (300 s)","timeline-test"); self.button(p,"Export diagnostics","export"); self.button(p,"Test SDL window","graphics-sdl"); self.button(p,"Test Vulkan output","graphics-vulkan"); self.button(p,"Open results","open"); self.detail=QPlainTextEdit(); self.detail.setReadOnly(True); p.addWidget(self.detail)

    def _build_settings_page(self):
        p=self.pages["Settings"]; self.update=QLabel(); self.update.setWordWrap(True); p.addWidget(self.update)
        self.button(p,"Check for updates","update-check"); self.install=self.button(p,"Download, install & restart","update-install")

    def toggle_log(self,show):
        self.log.setVisible(show)
        self.log_toggle.setText("Hide log" if show else "Show log")
    def combo(self,p,key,label,items,default):
        p.addWidget(QLabel(label)); cb=QComboBox()
        for title,val in items: cb.addItem(title,val)
        idx=cb.findData(default)
        if idx>=0: cb.setCurrentIndex(idx)
        p.addWidget(cb); self.fields[key]=cb
    def button(self,p,label,action):
        btn=QPushButton(label); p.addWidget(btn); self.actions.append((btn,action))
        btn.clicked.connect(lambda checked=False,a=action:self.start(a)); return btn
    def browse(self,key,folder):
        value=QFileDialog.getExistingDirectory(self,"Select directory",str(Path.home())) if folder else QFileDialog.getOpenFileName(self,"Select EBOOT",str(Path.home()),"ELF (*.elf *.ELF);;All files (*)")[0]
        if value:self.fields[key].setText(value)
    def request(self,route,data=None):
        body=None if data is None else json.dumps(data).encode()
        req=urllib.request.Request(self.url+route,data=body,headers={"X-Skyforged-Token":self.token,"Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=3) as r:return json.load(r)
    def post(self,action,**kw):
        try:return self.request("action",dict(action=action,**kw))
        except urllib.error.HTTPError as ex:
            try: msg=json.load(ex).get("error",str(ex))
            except Exception: msg=str(ex)
            QMessageBox.warning(self,"Skyforged",msg)
        except Exception as ex: QMessageBox.warning(self,"Skyforged",str(ex))
    def start(self,a):
        if a=="update-install" and QMessageBox.question(self,"Update","Install the checked update and restart?")!=QMessageBox.Yes:return
        if a in ("update-install","update-check","open"): self.post(a);return
        values={k:(w.text() if isinstance(w,QLineEdit) else w.currentData()) for k,w in self.fields.items()}
        if a in ("launch-game", "boot-empty") and values.get("detailed") in UNTIMED_FALLBACK_DETAILS:
            values["detailed"]="spurs"
            QMessageBox.information(self,"Skyforged","Timed diagnostic capture requires Boot test with assets. Using real SPURS without timed capture for this run.")
        if a in TIMED_DIAGNOSTICS:
            detail=a
            a="boot-assets"; values.update(variant="optimized",seconds=300,detailed=detail)
            if detail in DISPATCH_DIAGNOSTICS: values["engine"]="dispatch"
        if a=="dma-source":
            a="boot-assets"; values.update(variant="optimized",seconds=300,detailed="dma-source")
        if a=="discovery-test":
            a="boot-assets"; values.update(variant="optimized",seconds=300,detailed="spurs")
        if a=="checkpoint-pin":
            if not values.get("checkpoint_boot"):return
            if QMessageBox.question(self,"Benchmark checkpoint","Pin the selected boot save? Original save stays unchanged.")!=QMessageBox.Yes:return
        self.post(a,**values)
    def refresh(self):
        try:s=self.request("state")
        except Exception:return
        self.state=s; pref=s.get("preferences",{}); cb=self.fields["run"]; old=cb.currentData()
        runs=s.get("runs",[])
        if [cb.itemData(i) for i in range(cb.count())]!=runs:
            cb.clear()
            for r in runs: cb.addItem(Path(r).name,r)
            idx=cb.findData(old or pref.get("run"))
            if idx>=0:cb.setCurrentIndex(idx)
        choices=available_runtimes(Path(cb.currentData())) if cb.currentData() else available_runtimes(None)
        variant=self.fields["variant"]
        if choices!=self.variant_choices:
            wanted=pref.get("variant") if not self.restored else variant.currentData()
            variant.clear()
            for item in choices:variant.addItem(item["label"],item["key"])
            idx=variant.findData(wanted)
            variant.setCurrentIndex(max(0,idx)); self.variant_choices=choices
        if not self.restored:
            for k,v in pref.items():
                w=self.fields.get(k)
                if isinstance(w,QLineEdit):w.setText(str(v))
                elif isinstance(w,QComboBox) and w.findData(v)>=0:w.setCurrentIndex(w.findData(v))
            self.restored=True
        cp=s.get("checkpoint_choices",{}).get(cb.currentData(),{})
        boots=cp.get("boots",[]); source=self.fields["checkpoint_boot"]; old_boot=source.currentData()
        if [source.itemData(i) for i in range(source.count())]!=boots:
            source.clear()
            for b in boots:source.addItem(b,b)
            idx=source.findData(old_boot)
            if idx>=0:source.setCurrentIndex(idx)
        meta=cp.get("current")
        self.checkpoint_status.setText(cp.get("error") or ("Pinned "+meta["id"][:12]+" · "+("Recording ready" if cp.get("recorded") else "Record full session first") if meta else "No checkpoint pinned (legacy timed test)"))
        busy=s.get("busy",False); u=s.get("update_info",{}); self.status.setText(f"{s.get('result')}  ·  {s.get('action') or 'Idle'}  ·  {s.get('elapsed',0)} s")
        self.head.setText("SKYFORGED DEV  /  "+str(u.get("installed","")))
        mem=s.get("memory",{}); live=s.get("build_live",{})
        self.summary.setText(f"Toolchain: {'Ready' if s.get('ready') else 'Setup needed'}\nAvailable RAM: {mem.get('available_mib','—')} MiB / {mem.get('total_mib','—')} MiB\nCompleted lift results: {len(runs)}")
        discovery=s.get("spu_discovery",{})
        self.discovery_summary.setText(f"Observed entries: {discovery.get('entry_count',0)}  |  Unique DMA candidates: {discovery.get('unique_candidates',0)}\nLast capture: {discovery.get('latest_sample_count',0)} samples, {discovery.get('latest_dma_ranges',0)} file-backed DMA ranges.\nCandidates require validation before native generation.")
        rows=[f"Image {r.get('image')} · {r.get('entry')} · {r.get('matched_pcs',0)}/{r.get('sampled_pcs',0)} PC matches · {r.get('status')}" for r in discovery.get("entries",[])]
        lifts=[f"Image {r.get('image')}: {r.get('verified_bytes',0)} verified bytes, {r.get('covered_sampled_pcs',0)}/{r.get('sampled_pcs',0)} sampled PCs" for r in s.get("spu_discovery_lift",[])]
        batch=[f"Image {r.get('image')}: {r.get('status')} · {r.get('verified_bytes',0)} bytes · {r.get('reason',r.get('expansion_rejected',''))}" for r in s.get("spu_discovery_batch",[])]
        display="CURRENT LIFT\n"+"\n".join(lifts)+"\n\nBATCH\n"+"\n".join(batch)+"\n\nDISCOVERY CANDIDATES\n"+"\n".join(rows)
        if display!=self.discovery_rows.toPlainText(): self.discovery_rows.setPlainText(display)
        self.build_panel.update_state(s)
        building=bool(busy and s.get("action")=="optimized-build")
        if building and not self.was_building:
            self.nav.setCurrentRow(list(self.pages).index("Build"))
        self.was_building=building
        if s.get("action")=="optimized-build":
            self.build_summary.setText("Build running. You can browse other pages." if busy else f"Last build: {s.get('result','Finished')} · {s.get('elapsed',0)} s")
        self.update.setText(str(u.get("status",""))+"\n"+str(u.get("notes","")))
        self.padinfo.setText("Virtual pad ready" if s.get("pad_ready") else "Launch game or boot test first")
        for btn in self.pads:btn.setEnabled(bool(s.get("pad_ready") and not s.get("pad_pending")))
        for btn,a in self.actions:btn.setEnabled(not busy and not u.get("restart") and (a!="update-install" or u.get("available",False)))
        self.pin_button.setEnabled(not busy and bool(boots) and not u.get("restart"))
        self.cancel.setText("Cancel build" if building else "Cancel / stop game")
        self.cancel.setEnabled(busy and s.get("action")!="update-install")
        pr=s.get("progress") or {}; total=pr.get("total",0); done=pr.get("done",0)
        self.progress.setRange(0,total if total else (0 if busy else 1)); self.progress.setValue(done if total else 0); self.progress.setFormat(str(pr.get("label","%p%")))
        log=s.get("log","")
        if log!=self.last_log:
            self.log.setPlainText(log); self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum()); self.last_log=log
        detail=str(s.get("stage_log",""))+"\n"+json.dumps(s.get("controller_live",{}),indent=2)
        if detail!=self.detail.toPlainText():self.detail.setPlainText(detail)
        if u.get("restart") and not busy:
            # Close only after the backend has accepted restart.
            if self.post("update-restart") is not None:
                self.timer.stop(); self.closing=True; self.close()
    def closeEvent(self,event):
        if self.state.get("busy"):
            QMessageBox.information(self,"Skyforged","Cancel or finish the running task before closing."); event.ignore(); return
        if not self.closing:self.post("exit")
        event.accept()

def run_desktop(server,url,token):
    app=QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet("QWidget{background:#191e26;color:#e6ebf0;font-size:13px} QPushButton,QLineEdit,QComboBox{background:#2c3542;border:1px solid #495361;border-radius:5px;padding:8px} QPushButton:hover{border-color:#e1c49b} QPushButton:disabled{color:#697584} QListWidget::item{padding:10px} QListWidget::item:selected{background:#3a4655;color:#e1c49b} QPlainTextEdit{background:#11161d} QProgressBar{border:1px solid #495361;text-align:center} QProgressBar::chunk{background:#a98c65}")
    thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
    try:
        w=Window(url,token); w.show(); app.exec()
    finally:
        server.shutdown(); thread.join(timeout=5)
