# PyInstaller spec for Verto.exe (run through build_exe.ps1)
import os

from PyInstaller.utils.hooks import collect_all

ROOT = os.path.dirname(SPECPATH)
dnd_datas, dnd_bins, dnd_hidden = collect_all("tkinterdnd2")

a = Analysis(
    [os.path.join(ROOT, "packaging", "verto_app.py")],
    pathex=[os.path.join(ROOT, "src")],
    binaries=dnd_bins,
    datas=[(os.path.join(ROOT, "src", "verto", "assets"), os.path.join("verto", "assets"))] + dnd_datas,
    hiddenimports=dnd_hidden,
    excludes=["pymupdf.layout", "pymupdf4llm", "onnxruntime", "numpy", "PIL", "pytest"],
)

# PyMuPDF ships AI layout models and development headers that Verto never uses.
UNUSED = (os.path.join("pymupdf", "layout"), "mupdf-devel")
a.datas = [d for d in a.datas if not any(u in d[0] for u in UNUSED)]
a.binaries = [b for b in a.binaries if not any(u in b[0] for u in UNUSED)]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Verto",
    icon=os.path.join(ROOT, "src", "verto", "assets", "verto.ico"),
    console=False,
    upx=False,
)
