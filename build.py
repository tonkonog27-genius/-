from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

with ZipFile("api.zip", "w") as archive:
    for name in ("api.py", "ymq.py"):
        info = ZipInfo(name)
        info.external_attr = 0o644 << 16
        archive.writestr(info, (Path("app") / name).read_bytes(), compress_type=ZIP_DEFLATED)
