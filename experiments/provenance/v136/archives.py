from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
from pathlib import Path
import hashlib, sys

for index, name in enumerate(["sample.txt", "nested/sample.txt"]):
    path = Path(sys.argv[1]) / f"sample{index}.zip"
    with ZipFile(path, "x") as z:
        info = ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
        info.external_attr = 0o100644 << 16
        z.writestr(info, b"amber\n", compress_type=ZIP_DEFLATED)
    print(index, hashlib.sha256(path.read_bytes()).hexdigest())
