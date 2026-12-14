"""Transfer only allowlisted files to a fresh, isolated offline verification batch."""
import tarfile
import io
from pathlib import Path
import hashlib
import sys

HERE = Path(__file__).resolve().parent


def archive(dest, sources):
    with tarfile.open(dest,"x:gz") as tar:
        def add(name, data):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info,io.BytesIO(data))
        lines = []
        for name,p in sorted(sources.items()):
            assert p.is_file() and not p.is_symlink() and not Path(name).is_absolute() and ".." not in Path(name).parts
            data = p.read_bytes()
            add("source/"+name,data)
            lines.append(hashlib.sha256(data).hexdigest()+"  source/"+name+"\n")
        add("inputs.sha256","".join(lines).encode())


def prepare(source,dest):
    files={p:HERE/p for p in ("conditions.py","registered.json","sensitivity.py","launch.sh")}
    files["prepared/index.json"]=source/"index.json"
    for p in source.glob("*/model.smv"):
        files["prepared/"+str(p.relative_to(source))]=p
    if len(files)!=21:
        raise ValueError("different file set")
    archive(dest,files)


if __name__=="__main__":
    prepare(*(Path(p) for p in sys.argv[1:]))
