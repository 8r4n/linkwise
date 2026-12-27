"""Reconstitute the pinned Rawhide subset from Fedora HTTPS mirrors or signed Koji builds."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen
from urllib.parse import quote
import shutil
import sys

mirrors = ["coresite-atl.mm.fcix.net", "mirror.fcix.net", "ftp2.osuosl.org/pub"]
kit = Path(sys.argv[1])
machine = sys.argv[2]
target = kit / "repo" / machine
target.mkdir(parents=True)
entries = [line.split() for line in Path(machine + "-snapshot.txt").read_text().splitlines()]
digests = {file: h for h, file, src, arch in entries}
if len(digests) != {"x86_64": 852, "aarch64": 829}[machine]:
    sys.exit("Unexpected snapshot manifest")

def valid(path):
    with path.open("rb") as f:
        h = sha256()
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
        return h.hexdigest()

def fetch(i, row):
    _, file, src, arch = row
    if Path(file).name != file or not src.endswith(".src.rpm"):
        raise ValueError(file)
    package, version, release = src[:-8].rsplit("-", 2)
    rpm = target / file
    if rpm.is_file() and valid(rpm) == digests[file]:
        return
    path = f"fedora/linux/development/rawhide/Everything/{machine}/os/Packages/{file[0].lower()}/{quote(file)}"
    urls = ["https://" + mirrors[(i+j) % len(mirrors)] + "/" + path for j in range(len(mirrors))]
    urls.insert(1, "https://kojipkgs.fedoraproject.org/packages/" +
                quote(f"{package}/{version}/{release}/data/signed/91211fce/{arch}/{file}"))
    tmp = rpm.with_suffix(".partial")
    for url in urls:
        try:
            with urlopen(url, timeout=50) as response, tmp.open("wb") as stream:
                if not response.geturl().startswith("https://"):
                    raise ValueError("Non-HTTPS redirect")
                shutil.copyfileobj(response, stream)
            if valid(tmp) != digests[file]:
                raise ValueError("Unexpected package SHA-256")
            tmp.replace(rpm)
            return
        except (OSError, ValueError) as error:
            tmp.unlink(missing_ok=True)
            last = error
    raise RuntimeError(f"{file} unavailable: {last}")

with ThreadPoolExecutor(max_workers=10) as pool:
    futures = [pool.submit(fetch, i, row) for i, row in enumerate(entries)]
    for count, future in enumerate(as_completed(futures), 1):
        future.result()
        if count % 100 == 0 or count == len(entries):
            print(f"Verified {count} Fedora packages", flush=True)
