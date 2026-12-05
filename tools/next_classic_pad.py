"""Port Classic's guest-facing cellPad implementation onto Next's SDL3 host backend."""
import re
from next_startup_patch import once

PROFILE="classic-pad-direct-v2"
SENSOR_EXPORTS=("cellPadInfoSensorMode","cellPadSetSensorMode")
FUNCTIONS=("cellPadGetData","cellPadGetInfo","cellPadGetInfo2","cellPadPeriphGetInfo",
           "cellPadSetPortSetting","cellPadInfoPressMode","cellPadSetPressMode",
           "cellPadInfoSensorMode","cellPadSetSensorMode","cellPadGetCapabilityInfo","cellPadClearBuf")

def function(src,name):
    matches=list(re.finditer(r"(?m)^s32 "+name+r"\([^\n]*\)\n\{",src))
    if len(matches)!=1:
        raise ValueError("Classic/Next pad function missing or ambiguous: "+name)
    start=matches[0].start()
    end=src.index("\n}",matches[0].end())+2
    return src[start:end]

def transform(next_src,classic_src):
    # The Next host backend, rumble, SDL3 and its public host APIs remain
    # intact. The PS3-facing protocol is copied from the real Classic SDK.
    from next_controller_patch import transform as host_transform
    src=host_transform(next_src)
    start=classic_src.index("static int s_port_reported[")
    end=classic_src.index("\n}",classic_src.index("static u32 pad_status_take(",start))+2
    helpers=classic_src[start:end]
    clock_start=classic_src.index("static double pad_clock(")
    clock_end=classic_src.index("\n}",clock_start)+2
    helpers+="\nextern u32 cellGcm_flip_request_count(void);\n"+classic_src[clock_start:clock_end]
    src=once(src,"static void pad_poll_backend(void)\n{",helpers+"\n\nstatic void pad_poll_backend(void)\n{")
    src=once(src,"    pad_glyph_update(&glyph);","    pad_glyph_update(&glyph);\n    pad_track_assign();")
    src=once(src,"        pad_apply_map();\n        return;","        pad_apply_map();\n        pad_track_assign();\n        return;")
    src=once(src,"    memset(s_host_state, 0, sizeof(s_host_state));\n\n    pad_init_backend();",
        """    memset(s_host_state, 0, sizeof(s_host_state));
    memset(s_data_fresh, 0, sizeof(s_data_fresh));
    for (int i=0; i<PAD_MAX_HOST_PORTS; ++i) {
        s_host_state[i].analog_lx=s_host_state[i].analog_ly=128;
        s_host_state[i].analog_rx=s_host_state[i].analog_ry=128;
    }

    pad_init_backend();""")
    src=once(src,"    /* Do an initial poll to detect connected controllers */\n    pad_poll_backend();",
        """    /* Do an initial poll to detect connected controllers */
    pad_poll_backend();
    for (int i=0; i<PAD_MAX_HOST_PORTS; ++i) {
        s_port_reported[i]=s_host_state[i].connected || i==0;
        s_port_changed[i]=0;
    }
    fprintf(stderr,"[cellPad] Classic guest protocol active\n");""".replace('active\n");','active\\n");'))
    for name in FUNCTIONS:
        new=function(classic_src,name)
        if name in SENSOR_EXPORTS:
            if re.search(r'(?m)^s32 '+name+r'\(',src):
                raise ValueError('Unexpected Next sensor export: '+name)
            src+='\n'+new+'\n'
            continue
        old=function(src,name)
        # Classic uses the 127-slot libio table, unlike Next's header alias.
        new=new.replace("CELL_MAX_PADS","127u").replace("PS3_LOG_FIRST(_n, 2)","(_n++ < 2)")
        if name=="cellPadGetInfo2":
            new=once(new,"{\n    if (!s_pad_initialized)","{\n    pad_trace(1,0);\n    if (!s_pad_initialized)")
        if name=="cellPadGetData":
            new=once(new,"{\n    { static int _once","{\n    pad_trace(0,port_no);\n    { static int _once")
            new=once(new,"    /* Poll fresh state */\n    pad_poll_backend();","    /* Poll fresh state */\n    pad_poll_backend();\n    sky_pad_observe();")
            new=once(new,"                  held[i]--;","                  if (data->len > 0) held[i]--;")
            # Preserve Next's host-only stick/mouse and title input hooks.
            new=once(new,"    /* PAD_FILE=<path>","    if (g_pad_title_hook && port_no == 0) {\n        unsigned m=g_pad_title_hook();\n        data->button[CELL_PAD_BTN_OFFSET_DIGITAL1] |= (u16)(m & 255);\n        data->button[CELL_PAD_BTN_OFFSET_DIGITAL2] |= (u16)((m >> 8) & 255);\n    }\n\n    /* PAD_FILE=<path>")
            new=once(new,"    /* Pressure-sensitive buttons (only meaningful if PRESS_ON) */","    if (port_no == 0) pad_host_overlay(data);\n\n    /* Pressure-sensitive buttons (only meaningful if PRESS_ON) */")
            # Retain Next's guest-memory readback and host diagnostic counters.
            tail=old[old.index("    if (port_no == 0) {\n        g_pad0_reads++"):]
            at=new.index("    {\n        unsigned int ea = (unsigned int)(uintptr_t)data_guest;")
            new=new[:at]+tail
        src=once(src,old,new)
    return src

def prepare_nids(sdk,port):
    """Generate the canonical Next table and register the two real Classic exports."""
    import subprocess
    import sys
    import tempfile
    from next_startup_patch import write
    with tempfile.TemporaryDirectory() as tmp:
        from pathlib import Path
        generated=Path(tmp)/"ppu_hle_nids.cpp"
        subprocess.run([sys.executable,str(sdk/"tools/gen_hle_nids.py"),
                        "--out",str(generated),"--all"],check=True)
        table=generated.read_text()
    result=subprocess.check_output([sys.executable,"-c",
        "from nid_database import compute_nid; import sys; print(' '.join(str(compute_nid(n)) for n in sys.argv[1:]))",
        *SENSOR_EXPORTS],cwd=sdk/"tools",text=True)
    ids=[int(x) for x in result.split()]
    if len(ids)!=len(SENSOR_EXPORTS):
        raise ValueError("Missing Classic sensor NIDs")
    anchor='extern "C" void ppu_hle_register_all(void) {'
    declarations=[]
    registrations=[]
    for name,nid in zip(SENSOR_EXPORTS,ids):
        if name in table or f"0x{nid:08X}u" in table:
            raise ValueError("Sensor export already registered: "+name)
        declarations.append('extern "C" void '+name+'(void);')
        registrations.append(f'    ps3_hle_register(0x{nid:08X}u, "{name}", (void*){name});')
    table=once(table,anchor,"\n".join(declarations)+"\n"+anchor+"\n"+"\n".join(registrations))
    write(port/"generated/ppu_hle_nids.cpp",table)
