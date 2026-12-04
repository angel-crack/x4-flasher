#!/usr/bin/env python3
"""Builds firmware/manifest.json from every firmware/*.bin.

Name, version and build date come from the esp_app_desc_t embedded in each
image, so dropping a .bin into firmware/ is all it takes to list it.
Optional sidecar firmware/<file>.json can override fields ({"name", "notes"}).
"""
import json, struct, sys, hashlib
from pathlib import Path
from datetime import datetime

FW_DIR = Path(sys.argv[1] if len(sys.argv) > 1 else "firmware")
CHIPS = {0: "ESP32", 2: "ESP32-S2", 5: "ESP32-C3", 9: "ESP32-S3", 13: "ESP32-C6"}


def cstr(b):
    return b.split(b"\0", 1)[0].decode("utf-8", "replace").strip()


def describe(path):
    data = path.read_bytes()
    if len(data) < 0x20 + 176 or data[0] != 0xE9:
        return None
    chip = CHIPS.get(struct.unpack_from("<H", data, 12)[0])
    d = data[0x20:]
    info = {"file": path.name, "size": len(data), "chip": chip,
            "sha256": hashlib.sha256(data).hexdigest(),
            "md5": hashlib.md5(data).hexdigest()}
    if struct.unpack_from("<I", d, 0)[0] != 0xABCD5432:
        return None  # bootloader or other non-app image
    info.update(version=cstr(d[16:48]), project=cstr(d[48:80]),
                built=f"{cstr(d[96:112])} {cstr(d[80:96])}")
    return info


def sort_key(b):
    for fmt, val in (("%Y-%m-%dT%H:%M:%S%z", b.get("committed", "")), ("%b %d %Y %H:%M:%S", b.get("built", ""))):
        try:
            return datetime.strptime(val, fmt).replace(tzinfo=None)
        except ValueError:
            pass
    return datetime.fromtimestamp(0)


builds = []
for p in sorted(FW_DIR.glob("*.bin")):
    info = describe(p)
    if not info:
        print(f"skip {p.name}: not an ESP app image", file=sys.stderr)
        continue
    side = p.with_suffix(".json")
    extra = json.loads(side.read_text()) if side.exists() else {}
    info["name"] = extra.get("name") or info.get("project") or p.stem
    if extra.get("version"):
        info["version"] = extra["version"]
    elif info.get("project") == "arduino-lib-builder":
        # Arduino builds carry the core's hash and build date, not the app's.
        info.pop("version", None)
        info.pop("built", None)
    if extra.get("committed"):
        info["committed"] = extra["committed"]
    info["notes"] = extra.get("notes", "")
    dt = sort_key(info)
    info["date"] = dt.strftime("%Y-%m-%d %H:%M") if dt.year > 1970 else ""
    builds.append(info)

builds.sort(key=sort_key, reverse=True)
(FW_DIR / "manifest.json").write_text(json.dumps({"builds": builds}, indent=2) + "\n")
print(f"manifest.json: {len(builds)} build(s)")
