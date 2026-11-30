"""Read-only Linux evdev gamepad discovery. Never inspect keyboard key events."""
import os
import struct
import time
from pathlib import Path

EVENT = struct.Struct("@llHHi")


def bits(path):
    try:
        # Linux sysfs prints native-word chunks most significant first.
        words = path.read_text().split()
        width = struct.calcsize("L")*8
        value = 0
        for word in words:
            value = (value << width) | int(word,16)
        return value
    except (OSError,ValueError):
        return 0


def text(path):
    try:
        return path.read_text().strip()[:200]
    except OSError:
        return ""


def discover():
    devices, handles = [], {}
    for entry in sorted(Path("/sys/class/input").glob("event*")):
        dev = entry/"device"
        key, absolute = bits(dev/"capabilities/key"), bits(dev/"capabilities/abs")
        # Require a gamepad/joystick button and at least one absolute axis.
        # Composite devices' keyboard-only event nodes are excluded.
        if not absolute or not ((key >> 0x130)&0xffff or (key >> 0x120)&0xffff):
            continue
        node = Path("/dev/input")/entry.name
        d = dict(node=str(node), name=text(dev/"name"),
                 vendor=text(dev/"id/vendor"), product=text(dev/"id/product"),
                 present=node.exists(), opened=False, buttons_seen=[], axes_seen=[])
        devices.append(d)
        try:
            fd = os.open(node,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC)
        except OSError as e:
            d["open_errno"] = e.errno
        else:
            d["opened"]=True
            handles[fd]=d
    return devices,handles


def poll(handles):
    for fd,d in handles.items():
        try:
            data = os.read(fd,EVENT.size*128)
        except BlockingIOError:
            continue
        except OSError as e:
            d["read_errno"]=e.errno
            continue
        for _,_,kind,code,value in EVENT.iter_unpack(data[:len(data)//EVENT.size*EVENT.size]):
            if kind==1 and 0x120<=code<=0x13f and value==1:
                d["buttons_seen"]=sorted(set(d["buttons_seen"])|{code})
            elif kind==3:
                d["axes_seen"]=sorted(set(d["axes_seen"])|{code})


def close(handles):
    for fd in handles:
        os.close(fd)
