"""Independent SDL2 controller detection in the same Linux environment as the game."""
import argparse
import ctypes as C
import ctypes.util
import json
import os
import time
from pathlib import Path
from progress import progress
import evdev_probe
from validate_build import completed_run, write_report

BUTTONS = ("Cross/A", "Circle/B", "Square/X", "Triangle/Y", "Select", "Guide", "Start",
           "L3", "R3", "L1", "R1", "Up", "Down", "Left", "Right")
AXES = ("Left X", "Left Y", "Right X", "Right Y", "L2", "R2")


def sdl_library():
    lib = C.CDLL(ctypes.util.find_library("SDL2-2.0") or "libSDL2-2.0.so.0")
    def bind(name, result, *args):
        f = getattr(lib, name)
        f.restype, f.argtypes = result, list(args)
    p, i, u, b = C.c_void_p, C.c_int, C.c_uint32, C.c_char_p
    for name, result, args in (
        ("SDL_Init", i, (u,)), ("SDL_Quit", None, ()), ("SDL_GetError", b, ()),
        ("SDL_SetHint", i, (b,b)), ("SDL_NumJoysticks", i, ()),
        ("SDL_JoystickNameForIndex", b, (i,)), ("SDL_IsGameController", i, (i,)),
        ("SDL_GameControllerOpen", p, (i,)), ("SDL_GameControllerClose", None, (p,)),
        ("SDL_GameControllerName", b, (p,)), ("SDL_GameControllerUpdate", None, ()),
        ("SDL_GameControllerGetAttached", i, (p,)),
        ("SDL_GameControllerGetButton", C.c_uint8, (p,i)),
        ("SDL_GameControllerGetAxis", C.c_int16, (p,i)),
        ("SDL_GameControllerHasRumble", i, (p,)),
        ("SDL_GameControllerRumble", i, (p,C.c_uint16,C.c_uint16,u)),
        ("SDL_JoystickOpen", p, (i,)), ("SDL_JoystickClose", None, (p,)),
        ("SDL_JoystickUpdate", None, ()), ("SDL_JoystickGetAttached", i, (p,)),
        ("SDL_JoystickNumButtons", i, (p,)), ("SDL_JoystickNumAxes", i, (p,)),
        ("SDL_JoystickGetButton", C.c_uint8, (p,i)), ("SDL_JoystickGetAxis", C.c_int16, (p,i)),
    ):
        bind(name, result, *args)
    return lib


def decoded(raw):
    return raw.decode("utf-8", "replace") if raw else ""


def probe(run, rumble=False):
    live = run / "controller_live.json"
    report = dict(result="started", initialized=False, devices=[], seconds=15,
                  input_observed=False, rumble_requested=rumble)
    lib = None
    opened = []
    ev_handles = {}
    baseline = {}
    try:
        lib = sdl_library()
        lib.SDL_SetHint(b"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", b"1")
        lib.SDL_SetHint(b"SDL_GAMECONTROLLER_USE_BUTTON_LABELS", b"0")
        progress(0, 16, "Initialize SDL2 and Linux evdev discovery")
        report["evdev_devices"], ev_handles = evdev_probe.discover()
        report["evdev_input_observed"] = False
        print(f"Linux evdev candidates: {len(report['evdev_devices'])}", flush=True)
        if lib.SDL_Init(0x00002000 | 0x00000200 | 0x00004000) != 0:
            raise RuntimeError("SDL controller initialization failed: " + decoded(lib.SDL_GetError()))
        report["initialized"] = True
        report["device_count"] = lib.SDL_NumJoysticks()
        if report["device_count"] < 0:
            raise RuntimeError("SDL enumeration failed: " + decoded(lib.SDL_GetError()))
        for idx in range(min(report["device_count"], 32)):
            mapped = bool(lib.SDL_IsGameController(idx))
            handle = lib.SDL_GameControllerOpen(idx) if mapped else lib.SDL_JoystickOpen(idx)
            d = dict(index=idx, name=decoded(lib.SDL_JoystickNameForIndex(idx))[:200],
                     mapped=mapped, opened=bool(handle), buttons_seen=[], axes_seen=[],
                     active_buttons=[], axes={}, rumble_supported=False)
            report["devices"].append(d)
            if not handle:
                d["open_error"] = decoded(lib.SDL_GetError())[:200]
                continue
            opened.append((handle, mapped, d))
            if mapped:
                d["name"] = decoded(lib.SDL_GameControllerName(handle))[:200] or d["name"]
                d["rumble_supported"] = bool(lib.SDL_GameControllerHasRumble(handle))
                if rumble and d["rumble_supported"]:
                    d["rumble_accepted"] = lib.SDL_GameControllerRumble(handle, 12000, 12000, 300) == 0
            print(f"SDL device {idx}: {d['name']} | mapped={mapped} | open={bool(handle)}", flush=True)
        progress(1, 16, "Move sticks and press all buttons (15 seconds)")
        start = time.monotonic()
        tick = 0
        while True:
            evdev_probe.poll(ev_handles)
            report['evdev_input_observed'] = any(d['buttons_seen'] or d['axes_seen'] for d in report['evdev_devices'])
            lib.SDL_GameControllerUpdate()
            lib.SDL_JoystickUpdate()
            for h, mapped, d in opened:
                attached = lib.SDL_GameControllerGetAttached(h) if mapped else lib.SDL_JoystickGetAttached(h)
                d["attached"] = bool(attached)
                if not attached:
                    d["active_buttons"], d["axes"] = [], {}
                    continue
                names = BUTTONS if mapped else tuple(f"Button {n}" for n in range(min(64, max(0,lib.SDL_JoystickNumButtons(h)))))
                axes = AXES if mapped else tuple(f"Axis {n}" for n in range(min(32,max(0,lib.SDL_JoystickNumAxes(h)))))
                get_button = lib.SDL_GameControllerGetButton if mapped else lib.SDL_JoystickGetButton
                get_axis = lib.SDL_GameControllerGetAxis if mapped else lib.SDL_JoystickGetAxis
                pressed = [name for n,name in enumerate(names) if get_button(h,n)]
                values = {name:int(get_axis(h,n)) for n,name in enumerate(axes)}
                if d["index"] not in baseline:
                    baseline[d["index"]] = dict(values)
                active_axes = [name for name,val in values.items() if abs(val - baseline[d["index"]].get(name, 0)) > 9000]
                d["active_buttons"], d["axes"] = pressed, values
                d["buttons_seen"] = sorted(set(d["buttons_seen"]) | set(pressed))
                d["axes_seen"] = sorted(set(d["axes_seen"]) | set(active_axes))
                if pressed or active_axes:
                    report["input_observed"] = True
            elapsed = min(15, int(time.monotonic()-start))
            if elapsed >= tick:
                report["elapsed"] = elapsed
                tmp = live.with_suffix(".tmp")
                tmp.write_text(json.dumps(report), encoding="utf-8")
                tmp.replace(live)
                if elapsed:
                    progress(1+elapsed, 16, f"Controller test: {elapsed}/15 seconds")
                tick = elapsed+1
            if elapsed >= 15:
                break
            time.sleep(0.025)
        report["result"] = "completed"
    except (OSError, RuntimeError, AttributeError) as error:
        report["result"] = "failed"
        report["error"] = str(error)
        raise
    finally:
        evdev_probe.close(ev_handles)
        if lib:
            for h, mapped, d in opened:
                if mapped:
                    if rumble:
                        lib.SDL_GameControllerRumble(h, 0, 0, 0)
                    lib.SDL_GameControllerClose(h)
                else:
                    lib.SDL_JoystickClose(h)
            lib.SDL_Quit()
        write_report(run, "controller_status.json", report)
        write_report(run, "controller_live.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--rumble", action="store_true")
    args = parser.parse_args()
    try:
        probe(completed_run(args.run), args.rumble)
    except (OSError, ValueError, RuntimeError, AttributeError) as e:
        parser.exit(1, f"Controller test: {e}\n")


if __name__ == "__main__":
    main()
