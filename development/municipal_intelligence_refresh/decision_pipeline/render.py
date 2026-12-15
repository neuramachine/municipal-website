"""Create a reusable source bundle. Run native rendering outside the web process."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from store import HERE, WORK, digest, dump, require, sha

OFFICE = {"doc", "docx", "odt", "xls", "xlsx", "ppt", "pptx", "rtf", "ods", "odp"}
IMAGES = {"png", "jpg", "jpeg", "tif", "tiff", "bmp"}
MAX_PIXELS = 15_000_000


def run(args, seconds):
    proc = subprocess.Popen(
        args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True
    )
    try:
        out, err = proc.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise ValueError("Converter timed out. Check the original and retry in isolation.")
    require(proc.returncode == 0, (err or out).decode(errors="replace")[-400:] or "Converter failed")


def convert(path, fmt, tmp):
    if fmt == "pdf" or fmt in IMAGES:
        return path, "original"
    if fmt in OFFICE:
        exe = shutil.which("soffice") or str(
            Path.home()
            / ".cache/codex-runtimes/codex-primary-runtime/dependencies/bin/override/soffice"
        )
        require(Path(exe).is_file(), "LibreOffice unavailable. Install a local converter and retry.")
        # Each job owns its profile. Never connect to the user's running office session.
        profile = tmp / "profile"
        (profile / "user").mkdir(parents=True)
        (profile / "user/registrymodifications.xcu").write_text(
            '<oor:items xmlns:oor="http://openoffice.org/2001/registry"><item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item></oor:items>'
        )
        run(
            [
                exe,
                "-env:UserInstallation=" + profile.as_uri(),
                "--headless",
                "--norestore",
                "--convert-to",
                "pdf",
                "--outdir",
                str(tmp),
                str(path),
            ],
            100,
        )
        dest = tmp / (path.stem + ".pdf")
        require(dest.exists(), "No PDF produced. Check password, Office format and converter.")
        return dest, "LibreOffice print conversion"
    if fmt in ("html", "htm", "txt", "csv", "json"):
        dest = tmp / "print.pdf"
        run([shutil.which("node") or "node", str(HERE / "print.cjs"), str(path), fmt, str(dest)], 50)
        return (
            dest,
            "Offline browser print. No scripts or external resources. Check for missing content.",
        )
    raise ValueError("Unsupported file type. A source-preserving converter is needed.")


def build(folder, path, fmt, expected):
    import pymupdf

    require(path.is_file() and digest(path) == expected, "Original bytes do not match the catalogue")
    folder.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        tmp = Path(scratch)
        printable, method = convert(path, fmt, tmp)
        pages = []
        with pymupdf.open(printable) as pdf:
            require(not pdf.needs_pass and len(pdf) > 0, "Empty or locked file")
            require(fmt in IMAGES or pdf.is_pdf, "File signature does not match the advertised format")
            for n, page in enumerate(pdf, 1):
                rect = page.rect
                require(0 < rect.width < 40000 and 0 < rect.height < 40000, "Unusable page size")
                zoom = min(2.25, (MAX_PIXELS / (rect.width * rect.height)) ** 0.5)
                name = f"page-{n}"
                raw = page.get_text()
                image = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False, annots=True)
                image.save(tmp / (name + ".png"))
                del image
                (tmp / (name + ".txt")).write_text(raw, encoding="utf-8")
                info = {
                    "page": n,
                    "points": [rect.width, rect.height],
                    "dpi": round(72 * zoom, 2),
                    "chars": len(raw.strip()),
                    "image_sha": digest(tmp / (name + ".png")),
                    "text_sha": sha(raw.encode()),
                }
                for ext in (".png", ".txt"):
                    file = tmp / (name + ext)
                    file.replace(folder / file.name)
                pages.append(info)
        require(digest(path) == expected, "Source changed while rendering")
        data = {"sha": expected, "method": method, "renderer": pymupdf.VersionBind, "pages": pages}
        (tmp / "manifest.json").write_text(dump(data))
        (tmp / "manifest.json").replace(folder / "manifest.json")


class BlankConversion(ValueError):
    """A conversion produced no visible page content."""


def check_conversion(data, work=WORK):
    # Preserve image-only evidence and individual blank pages. A printout
    # entirely made of solid-colour pages cannot stand in for an original.
    if data["method"] == "original" or any(p["chars"] for p in data["pages"]):
        return
    import pymupdf

    folder = work / "pages" / data["sha"]
    for p in data["pages"]:
        if not pymupdf.Pixmap(str(folder / f"page-{p['page']}.png")).is_unicolor:
            return
    raise BlankConversion(
        "The conversion produced only blank pages. Check the original and obtain a readable copy "
        "before translation."
    )


def manifest(doc, work=WORK, verify=False):
    folder = work / "pages" / doc["sha"]
    path = folder / "manifest.json"
    raw = path.read_bytes()
    require(not doc["manifest"] or sha(raw) == doc["manifest"], "Page manifest changed")
    data = json.loads(raw)
    require(data["sha"] == doc["sha"] and data["pages"], "Wrong source binding")
    if verify:
        for n, p in enumerate(data["pages"], 1):
            require(
                p["page"] == n
                and digest(folder / f"page-{n}.png") == p["image_sha"]
                and digest(folder / f"page-{n}.txt") == p["text_sha"],
                f"Evidence changed on page {n}",
            )
    return data


def render(doc, work=WORK):
    folder = work / "pages" / doc["sha"]
    if (folder / "manifest.json").exists():
        return manifest(doc, work, True)
    # Serialise the converter across processes, including in concurrent CLI calls.
    import fcntl

    with (work / "render.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not (folder / "manifest.json").exists():
            run(
                [
                    sys.executable,
                    str(HERE / "render.py"),
                    str(folder),
                    doc["path"],
                    doc["format"],
                    doc["sha"],
                ],
                600,
            )
        return manifest(doc, work, True)


if __name__ == "__main__" and sys.argv[1] == "--preview":
    import pymupdf

    path = Path(sys.argv[2])
    require(digest(path) == sys.argv[4], "Source changed")
    with pymupdf.open(path) as pdf:
        p = pdf[int(sys.argv[3]) - 1]
        rect = p.rect
        zoom = min(2.25, (MAX_PIXELS / (rect.width * rect.height)) ** 0.5)
        sys.stdout.buffer.write(
            p.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")
        )
elif __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4])
