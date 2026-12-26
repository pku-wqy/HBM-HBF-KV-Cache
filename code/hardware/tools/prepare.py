"""Build a private Jammy amd64 EDA root from pinned Ubuntu and ASAP7 archives."""
import argparse
import csv
import ctypes as ct
import ctypes.util
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import urllib.request

HERE = Path(__file__).resolve().parent
REV = "97f13d43256d3c43e76688d90e6d4f708669351c"
ASAP = "https://raw.githubusercontent.com/The-OpenROAD-Project/asap7sc7p5t_28/" + REV + "/"
UBUNTU = "https://archive.ubuntu.com/ubuntu/"


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def expand_lib(archive, target):
    """Decode a verified, single-member 7z without installing a command-line tool."""
    library = ct.util.find_library("archive")
    if not library:
        raise RuntimeError("libarchive.so required (Ubuntu package libarchive13)")
    lib = ct.CDLL(library)
    p = ct.c_void_p
    def bind(name, result, args):
        func = getattr(lib, name)
        func.restype,func.argtypes = result,args
        return func
    create = bind("archive_read_new",p,[])
    enable = bind("archive_read_support_format_7zip",ct.c_int,[p])
    op = bind("archive_read_open_filename",ct.c_int,[p,ct.c_char_p,ct.c_size_t])
    header = bind("archive_read_next_header",ct.c_int,[p,ct.POINTER(p)])
    payload = bind("archive_read_data",ct.c_ssize_t,[p,p,ct.c_size_t])
    release = bind("archive_read_free",ct.c_int,[p])
    obj = create()
    try:
        entry = p()
        if not obj or enable(obj) != 0 or op(obj,os.fsencode(archive),65536) != 0 or header(obj,ct.byref(entry)) != 0:
            raise RuntimeError(f"Cannot decode {archive}")
        buf = ct.create_string_buffer(65536)
        with target.open("wb") as out:
            while True:
                n = payload(obj,buf,len(buf))
                if n == 0: break
                if n < 0: raise RuntimeError(f"Invalid data in {archive}")
                out.write(buf.raw[:n])
        if header(obj,ct.byref(entry)) != 1:
            raise RuntimeError(f"Unexpected additional member in {archive}")
    finally:
        if obj: release(obj)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination",type=Path, help="new, private tool directory")
    parser.add_argument("--cache",type=Path,help="offline archive cache, flat or with debs/ and asap7-lib/")
    args = parser.parse_args()
    target = args.destination.expanduser().resolve()
    if target.exists():
        raise SystemExit("Choose a new directory; target already exists: "+str(target))
    if platform.machine() != "x86_64":
        raise SystemExit("These pinned packages target Ubuntu 22.04 x86_64.")
    target.parent.mkdir(parents=True,exist_ok=True)
    official = json.loads((HERE/"technology.json").read_text())
    with tempfile.TemporaryDirectory(dir=target.parent,prefix=".elar-setup-") as tmp:
        stage = Path(tmp)/"payload"
        (stage/"tools").mkdir(parents=True)
        libs = stage/"asap7-lib/source"
        libs.mkdir(parents=True)
        with (HERE/"manifest.tsv").open() as f:
            rows=list(csv.DictReader(f,delimiter="\t"))
        for row in rows:
            name = row["archive"]
            deb = name.endswith(".deb")
            if args.cache is None:
                archive = Path(tmp)/name
                url = (UBUNTU if deb else ASAP) + row["path"]
                print("Download",url,flush=True)
                with urllib.request.urlopen(url,timeout=60) as stream, archive.open("wb") as out:
                    shutil.copyfileobj(stream,out)
            else:
                archive = args.cache/name
                if not archive.exists():
                    archive = args.cache/("debs" if deb else "asap7-lib")/name
            if digest(archive) != row["sha256"]:
                raise RuntimeError(f"SHA-256 mismatch: {archive}")
            if deb:
                subprocess.run(["dpkg-deb","-x",archive,stage/"tools"],check=True)
            else:
                output = libs/name[:-3]
                expand_lib(archive,output)
                if digest(output) != official["liberty_sha256"][output.name]:
                    raise RuntimeError(f"Liberty mismatch: {output}")
        for filename in ("tool-env.sh","merge-probe-lib.py"):
            shutil.copy2(HERE/filename,stage/filename)
        (stage/"asap7-lib/REVISION").write_text("The-OpenROAD-Project/asap7sc7p5t_28 "+REV+"\n")
        for executable,expected in official["binary_sha256"].items():
            if digest(stage/"tools/usr/bin"/executable) != expected:
                raise RuntimeError(f"Tool mismatch: {executable}")
        stage.rename(target)
    print("Verified tool root:",target)


if __name__=="__main__":
    main()
