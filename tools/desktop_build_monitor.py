"""Live Qt build panel backed by real compiler-wrapper telemetry, not estimated percentages."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,
    QProgressBar,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView)

def duration(seconds):
    n=max(0,int(seconds or 0))
    h,m=divmod(n//60,60)
    return f"{h}:{m:02d}:{n%60:02d}" if h else f"{m:02d}:{n%60:02d}"

class BuildPanel(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setObjectName("buildMonitor")
        self.setStyleSheet("#buildMonitor{border:1px solid #495361;border-radius:8px}")
        layout=QVBoxLayout(self)
        heading=QHBoxLayout(); layout.addLayout(heading)
        title=QLabel("LIVE BUILD MONITOR"); title.setStyleSheet("font-weight:700;color:#e1c49b")
        heading.addWidget(title); heading.addStretch()
        self.elapsed=QLabel("00:00"); heading.addWidget(self.elapsed)
        self.stage=QLabel(); self.stage.setWordWrap(True); layout.addWidget(self.stage)
        grid=QGridLayout(); layout.addLayout(grid)
        self.cpu,self.cpu_bar=self.make_metric(grid,0,0,"CPU load")
        self.ram,self.ram_bar=self.make_metric(grid,0,1,"Available RAM")
        self.jobs,self.jobs_bar=self.make_metric(grid,1,0,"Compiler workers")
        self.count=QLabel(); self.count.setWordWrap(True); grid.addWidget(self.count,1,1)
        self.queue=QLabel(); self.queue.setWordWrap(True); layout.addWidget(self.queue)
        self.table=QTableWidget(0,3)
        self.table.setHorizontalHeaderLabels(["Active source / task","Type","Elapsed"])
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setMinimumHeight(90); self.table.setMaximumHeight(190)
        layout.addWidget(self.table)
        self.phases=QLabel(); self.phases.setWordWrap(True); layout.addWidget(self.phases)
        self._rows = None
        self.hide()
    def make_metric(self,grid,row,col,name):
        box=QVBoxLayout(); title=QLabel(name); title.setStyleSheet("color:#a5afbd")
        value=QLabel("—"); value.setStyleSheet("font-size:16px;font-weight:600")
        bar=QProgressBar(); bar.setRange(0,100); bar.setTextVisible(False); bar.setFixedHeight(7)
        box.addWidget(title); box.addWidget(value); box.addWidget(bar); grid.addLayout(box,row,col)
        return value,bar
    def update_state(self,state):
        is_build=state.get("action")=="optimized-build"
        self.setVisible(is_build)
        if not is_build:return
        m=state.get("build_live") or {}
        busy=state.get("busy",False)
        self.elapsed.setText(duration(m.get("elapsed",state.get("elapsed",0))))
        stage="Linking executable" if busy and m.get("linking") else m.get("stage","Preparing build monitor")
        if not busy:stage=str(state.get("result","Finished"))+" · "+stage
        self.stage.setText(stage+" · "+duration(m.get("stage_seconds",0)))
        cpu=m.get("cpu_percent")
        self.cpu.setText("—" if cpu is None else f"{cpu:.1f}%")
        self.cpu_bar.setValue(int(cpu or 0))
        mem=state.get("memory") or {}
        avail=m.get("available_mib",mem.get("available_mib")); total=m.get("total_mib",mem.get("total_mib"))
        self.ram.setText("—" if avail is None or not total else f"{avail/1024:.1f} / {total/1024:.1f} GiB")
        self.ram_bar.setValue(int(100*avail/total) if avail is not None and total else 0)
        active=m.get("active",[])
        # A terminated build may leave a stale last snapshot; never label it as active.
        if not busy:active=[]
        workers=sum(x.get("mode")=="compile" for x in active); requested=m.get("requested_jobs",0)
        self.jobs.setText(f"{workers} / {requested}" if requested else "—")
        self.jobs_bar.setValue(int(100*workers/requested) if requested else 0)
        self.count.setText(f"{m.get('completed',0)} successful compile commands · {m.get('failed',0)} failed\nTotal remaining unknown")
        cache=("ccache enabled" if m.get("ccache") else "ccache not active") if m else "Waiting for telemetry"
        self.queue.setText(f"{m.get('queued',0) if busy else 0} queued (RAM / worker admission) · {cache}")
        rows=[]
        for x in active:
            source=str(x.get("source","")); name="/".join(Path(source).parts[-2:])
            kind="Link" if x.get("mode")=="link" else "PPU / large TU" if x.get("heavy") else "Compile"
            vals=("Native executable" if kind=="Link" else name,kind,duration(x.get("seconds")))
            rows.append((source,vals))
        if rows!=self._rows:
            self.table.setUpdatesEnabled(False)
            try:
                self.table.setRowCount(len(rows))
                for i,(source,vals) in enumerate(rows):
                    for j,value in enumerate(vals):
                        cell=self.table.item(i,j)
                        if cell is None:
                            cell=QTableWidgetItem(); self.table.setItem(i,j,cell)
                        cell.setText(value); cell.setToolTip(source if j==0 else value)
                self._rows=rows
            finally:
                self.table.setUpdatesEnabled(True)
        self.phases.setText("  ·  ".join(str(p.get("name",""))+" "+duration(p.get("seconds")) for p in m.get("phases",[])))
