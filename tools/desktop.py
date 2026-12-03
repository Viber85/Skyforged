"""Native Qt widgets for the existing authenticated local launcher API."""
import json
from desktop_build_monitor import BuildPanel
import threading
import urllib.request
import urllib.error
from pathlib import Path
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,
    QFormLayout,QLabel,QLineEdit,QPushButton,QComboBox,QListWidget,QStackedWidget,
    QPlainTextEdit,QProgressBar,QFileDialog,QMessageBox,QScrollArea,QGridLayout)

class Window(QMainWindow):
    def __init__(self,url,token):
        super().__init__()
        self.url=url; self.token=token; self.state={}; self.restored=False
        self.actions=[]; self.fields={}; self.last_log=None; self.closing=False
        self.setWindowTitle("Skyforged Dev")
        self.resize(1050,730); self.setMinimumSize(720,520)
        root=QWidget(); self.setCentralWidget(root); layout=QHBoxLayout(root)
        nav=QListWidget(); nav.setFixedWidth(155); layout.addWidget(nav)
        right=QVBoxLayout(); layout.addLayout(right,1)
        self.head=QLabel("SKYFORGED  /  DEVELOPMENT"); self.head.setStyleSheet("font-size:20px;font-weight:700;color:#e1c49b")
        right.addWidget(self.head)
        self.status=QLabel("Starting…"); right.addWidget(self.status)
        self.stack=QStackedWidget(); right.addWidget(self.stack,1)
        self.pages={}
        for name in ("Overview","Game files","Recompiler","Runtime","AutoBench","Controllers","SPU Discovery","Diagnostics","Settings"):
            nav.addItem(name); page=QWidget(); form=QVBoxLayout(page); form.setAlignment(Qt.AlignTop)
            scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(page)
            self.stack.addWidget(scroll); self.pages[name]=form
        nav.currentRowChanged.connect(self.stack.setCurrentIndex); nav.setCurrentRow(0)
        p=self.pages["Overview"]; self.summary=QLabel(); self.summary.setWordWrap(True); p.addWidget(self.summary)
        self.button(p,"Build optimized runtime (O1)","optimized-build"); self.button(p,"Launch game","launch-game")
        self.button(p,"Run boot test with assets","boot-assets")
        p=self.pages["Game files"]
        for key,label,folder in (("elf","Decrypted EBOOT.elf",False),("disc","Disc directory",True),("update","Optional game update",True)):
            p.addWidget(QLabel(label)); row=QHBoxLayout(); field=QLineEdit(); self.fields[key]=field; row.addWidget(field)
            btn=QPushButton("Browse…"); btn.clicked.connect(lambda checked=False,k=key,f=folder:self.browse(k,f)); row.addWidget(btn); p.addLayout(row)
        self.button(p,"Verify & analyze","analyze"); self.button(p,"Prepare asset test copy","prepare-assets")
        p=self.pages["Recompiler"]
        self.button(p,"Setup / repair tools","setup"); self.combo(p,"jobs","Compiler jobs",[(str(i),i) for i in (1,2,4,8,12)],2)
        for label,action in (("Run PPU & SPU analysis","probe"),("Generate PPU code","lift"),("Generate fixed PPU","lift-fixed"),("Validate PPU","validate"),("Recompile embedded SPU","spu"),("Compile first PPU chunk","compile-first"),("Compile all PPU chunks","compile-all"),("Generate SPU policy candidate","policy-generate"),("Build scaffold","build")): self.button(p,label,action)
        p=self.pages["Runtime"]; self.combo(p,"run","Previous completed lift",[],"")
        self.combo(p,"variant","Runtime",[(label,key) for key,label in (("optimized","Optimized O1"),("baseline","Baseline"),("policy","Policy O0"),("optimized-pre-vertex-fast","Previous 0.0.63 runtime"),("optimized-pre-color-retire","Previous 0.0.62 runtime"),("optimized-pre-rsx-profiler","Previous optimized runtime (pre profiler)"),("optimized-pre-resident-evidence","Previous 0.0.60 runtime"),("optimized-pre-image5-expansion","Previous 0.0.59 runtime"),("optimized-pre-auto-spu","Previous 0.0.58 runtime"),("optimized-pre-texture-retire","Previous 0.0.56 runtime"),("optimized-pre-color-init","Previous 0.0.55 runtime"),("optimized-pre-snapshot-batch","Previous 0.0.54 runtime"),("optimized-pre-flush-profile","Previous 0.0.51 runtime"),("optimized-pre-controller","Previous 0.0.49 runtime"),("optimized-pre-timeline","Previous 0.0.45 runtime"),("optimized-pre-batch2","Previous 0.0.44 runtime"),("optimized-pre-batch","Previous 0.0.43 runtime"),("optimized-pre-discovery","Pre-discovery runtime"),("optimized-pre-image7-expansion","Previous 0.0.41 runtime"),("optimized-pre-dma-module","Previous 0.0.40 runtime"),("optimized-pre-hot-entries","Previous 0.0.28"),("optimized-pre-origin","Previous 0.0.27"),("optimized-pre-performance","Previous 0.0.25"),("optimized-pre-image2-v2","Previous 0.0.24"),("optimized-pre-boundary","Previous 0.0.23"),("optimized-pre-image2","Previous 0.0.22"),("optimized-pre-roaming","Previous 0.0.21"),("optimized-pre-policy","Previous 0.0.20"),("optimized-pre-memory","Pre-memory"),("optimized-pre-allocator","Pre-allocator"),("optimized-lifecycle","Pre-gameplay"),("optimized-previous","Previous 0.0.15"))],"optimized")
        self.combo(p,"seconds","Boot duration",[(str(i)+" s",i) for i in (30,60,120,180,300)],180)
        self.combo(p,"driver","Video driver",[(i,i) for i in ("x11","wayland","auto")],"x11")
        self.combo(p,"engine","RSX engine",[("Dispatch (guest shaders)","dispatch"),("Vtable","vtable")],"dispatch")
        self.combo(p,"detailed","Diagnostics",[("Quiet + real SPURS / stall capture","quiet-stall"),("Detailed","on"),("Quiet","off"),("Crash capture","crash"),("Crash capture + real SPURS","crash-spurs"),("Real SPURS","spurs"),("DMA source capture + real SPURS","dma-source"),("Performance test (real SPURS)","performance-test"),("Low latency test (real SPURS)","low-latency-test"),("Frame timeline (100–120 s)","timeline-test"),("RSX batch 512 + flush profile","rsx-batch-test"),("RSX batch 1024 + flush profile","rsx-batch-1024-test"),("Frames in flight (experimental)","rsx-inflight-test"),("Vertex preparation fast path (experimental)","rsx-vertex-test"),("Color attachment retirement (experimental)","rsx-color-retire-test"),("RSX performance profiler","rsx-profiler"),("Fast SPU discovery (batched renderer)","fast-spu-discovery"),("RSX deferred texture release (experimental)","rsx-texture-retire-test"),("RSX color target init batching (experimental)","rsx-color-init-test"),("RSX color snapshot batching (experimental)","rsx-snapshot-batch-test"),("RSX direct present test (experimental)","rsx-direct-test"),("RSX present thread test (experimental)","rsx-present-thread-test")],"quiet-stall")
        for label,action in (("Configure native runtime","runtime-configure"),("Build native runtime","runtime-build"),("Build policy runtime","policy-build"),("Build optimized runtime (O1)","optimized-build"),("Empty boot test","boot-empty"),("Boot test with assets","boot-assets"),("Launch game","launch-game"),("Extract observed SPU workload","extract-workload")): self.button(p,label,action)
        p=self.pages["AutoBench"]; info=QLabel("Frames in flight A/B: same optimized binary, synchronous vs two-bank batching. Vertex Fast off in both. Choose a completed lift and 180 or 300 s in Runtime. Dispatch / real SPURS are selected automatically. Learn menu sequence using virtual Controller buttons throughout the entire 300 s boot, including cutscene skips. Use 300 s for replay. Recorded timing does not verify the scene. Results stay local."); info.setWordWrap(True); p.addWidget(info)
        self.button(p,"Recover menu from previous tests","autobench-history")
        self.button(p,"Learn menu sequence (one boot)","autobench-learn")
        self.button(p,"Run A/B (2 boots)","autobench")
        self.button(p,"Run repeated A/B (6 boots)","autobench-repeat")
        self.button(p,"Open results","open")
        p=self.pages["Controllers"]; self.button(p,"Detect & test controller","controller-test"); self.button(p,"Test vibration","controller-rumble"); self.button(p,"Test controller in game (300 s)","rsx-batch-test"); self.padinfo=QLabel(); p.addWidget(self.padinfo); grid=QGridLayout(); p.addLayout(grid); self.pads=[]
        for i,k in enumerate(("up","down","left","right","cross","circle","square","triangle","start","select","l1","r1","l2","r2","l3","r3")):
            btn=QPushButton(k.title()); btn.clicked.connect(lambda checked=False,k=k:self.post("pad-press",button=k)); grid.addWidget(btn,i//4,i%4); self.pads.append(btn)
        p=self.pages["SPU Discovery"]; self.discovery_summary=QLabel("No discovery test yet"); self.discovery_summary.setWordWrap(True); p.addWidget(self.discovery_summary)
        self.button(p,"Run frames in flight test (300 s)","rsx-inflight-test"); self.button(p,"Run vertex preparation test (300 s)","rsx-vertex-test"); self.button(p,"Run color attachment retirement test (300 s)","rsx-color-retire-test"); self.button(p,"Run RSX performance profiler (300 s)","rsx-profiler"); self.button(p,"Run fast SPU discovery (300 s)","fast-spu-discovery"); self.button(p,"Run discovery test (300 s)","discovery-test"); self.button(p,"Run performance test (300 s)","performance-test"); self.button(p,"Run low latency test (300 s)","low-latency-test"); self.button(p,"Run frame timeline test (300 s)","timeline-test"); self.button(p,"Run batch 512 + flush profile (300 s)","rsx-batch-test"); self.button(p,"Run batch 1024 + flush profile (300 s)","rsx-batch-1024-test"); self.button(p,"Run snapshot batching test (300 s)","rsx-snapshot-batch-test"); self.button(p,"Run color target batching test (300 s)","rsx-color-init-test"); self.button(p,"Run deferred texture release test (300 s)","rsx-texture-retire-test"); self.button(p,"Run RSX direct present test (300 s)","rsx-direct-test"); self.button(p,"Run RSX present thread test (300 s)","rsx-present-thread-test"); self.button(p,"Build verified batch (O1)","optimized-build")
        self.discovery_rows=QPlainTextEdit(); self.discovery_rows.setReadOnly(True); p.addWidget(self.discovery_rows)
        p=self.pages["Diagnostics"]; self.button(p,"Export diagnostics","export"); self.button(p,"Test SDL window","graphics-sdl"); self.button(p,"Test Vulkan output","graphics-vulkan"); self.button(p,"Open results","open"); self.detail=QPlainTextEdit(); self.detail.setReadOnly(True); p.addWidget(self.detail)
        p=self.pages["Settings"]; self.update=QLabel(); self.update.setWordWrap(True); p.addWidget(self.update)
        self.button(p,"Check for updates","update-check"); self.install=self.button(p,"Download, install & restart","update-install")
        self.build_panel=BuildPanel(); right.addWidget(self.build_panel)
        self.progress=QProgressBar(); right.addWidget(self.progress)
        self.log=QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumHeight(165); self.log.document().setMaximumBlockCount(1200); right.addWidget(self.log)
        bar=QHBoxLayout(); right.addLayout(bar); self.cancel=QPushButton("Cancel / stop game"); self.cancel.clicked.connect(lambda:self.post("cancel")); bar.addWidget(self.cancel); bar.addStretch()
        self.timer=QTimer(self); self.timer.timeout.connect(self.refresh); self.timer.start(900); self.refresh()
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
        if a in ("launch-game","boot-empty") and values.get("detailed") in ("quiet-stall","crash-spurs","dma-source","performance-test","low-latency-test","timeline-test","rsx-batch-test","rsx-direct-test","rsx-present-thread-test","rsx-batch-1024-test","rsx-snapshot-batch-test","rsx-color-init-test","rsx-texture-retire-test","fast-spu-discovery","rsx-profiler","rsx-color-retire-test","rsx-inflight-test","rsx-vertex-test"):
            values["detailed"]="spurs"
            QMessageBox.information(self,"Skyforged","Timed diagnostic capture requires Boot test with assets. Using real SPURS without timed capture for this run.")
        if a in ("performance-test","low-latency-test","timeline-test","rsx-batch-test","rsx-direct-test","rsx-present-thread-test","rsx-batch-1024-test","rsx-snapshot-batch-test","rsx-color-init-test","rsx-texture-retire-test","fast-spu-discovery","rsx-profiler","rsx-color-retire-test","rsx-inflight-test","rsx-vertex-test"):
            detail=a
            a="boot-assets"; values.update(variant="optimized",seconds=300,detailed=detail)
            if detail in ("rsx-batch-test","rsx-direct-test","rsx-present-thread-test","rsx-batch-1024-test","rsx-snapshot-batch-test","rsx-color-init-test","rsx-texture-retire-test","fast-spu-discovery","rsx-profiler","rsx-color-retire-test","rsx-inflight-test","rsx-vertex-test"): values["engine"]="dispatch"
        if a=="discovery-test":
            a="boot-assets"; values.update(variant="optimized",seconds=300,detailed="spurs")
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
        if not self.restored:
            for k,v in pref.items():
                w=self.fields.get(k)
                if isinstance(w,QLineEdit):w.setText(str(v))
                elif isinstance(w,QComboBox) and w.findData(v)>=0:w.setCurrentIndex(w.findData(v))
            self.restored=True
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
        self.stack.setVisible(not (busy and s.get("action")=="optimized-build"))
        self.update.setText(str(u.get("status",""))+"\n"+str(u.get("notes","")))
        self.padinfo.setText("Virtual pad ready" if s.get("pad_ready") else "Launch game or boot test first")
        for btn in self.pads:btn.setEnabled(bool(s.get("pad_ready") and not s.get("pad_pending")))
        for btn,a in self.actions:btn.setEnabled(not busy and not u.get("restart") and (a!="update-install" or u.get("available",False)))
        self.cancel.setEnabled(busy and s.get("action")!="update-install")
        pr=s.get("progress") or {}; total=pr.get("total",0); done=pr.get("done",0)
        self.progress.setRange(0,total if total else (0 if busy else 1)); self.progress.setValue(done if total else 0); self.progress.setFormat(str(pr.get("label","%p%")))
        log=s.get("log","")
        if log!=self.last_log:
            self.log.setPlainText(log); self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum()); self.last_log=log
        self.detail.setPlainText(str(s.get("stage_log",""))+"\n"+json.dumps(s.get("controller_live",{}),indent=2))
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
