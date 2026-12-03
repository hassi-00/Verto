"""Verto's window: drag PDF books in, press one button, get EPUBs.

Built with tkinter (ships with Python). Drag and drop uses tkinterdnd2 when it is
available; without it the drop zone still opens a file picker on click.
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import __version__
from .convert import ConversionError, ConversionOptions, convert
from .metadata import clean_meta_author, clean_meta_title

try:  # optional: real drag and drop from Explorer
    from tkinterdnd2 import DND_FILES, TkinterDnD  # type: ignore[import-untyped]
except Exception:  # pragma: no cover - depends on the environment
    TkinterDnD = None  # type: ignore[assignment]
    DND_FILES = ""

# --------------------------------------------------------------------- texts

STRINGS = {
    "en": {
        "subtitle": "Turn PDF books into EPUB for your e-reader",
        "drop": "Drag your PDF books here",
        "drop_click": "or click to choose them",
        "drop_nodnd": "Click to choose your PDF books",
        "col_book": "Book",
        "col_state": "Status",
        "pending": "Ready to convert",
        "working": "Converting…",
        "done": "Done ✓",
        "failed": "Error",
        "remove": "Remove",
        "clear": "Clear list",
        "save_in": "Save EPUBs in",
        "save_same": "Same folder as each PDF",
        "save_other": "Another folder…",
        "advanced": "Advanced options",
        "book_title": "Title",
        "author": "Author",
        "meta_hint": "Title and author are read from the PDF. You can change them when there is only one book in the list.",
        "language": "Language",
        "lang_auto": "Detect automatically",
        "cover": "Cover",
        "cover_auto": "Automatic",
        "cover_first": "First page",
        "cover_none": "No cover",
        "images": "Include images",
        "footnotes": "Move footnotes to the end of each chapter",
        "keep_running": "Keep page headers and footers",
        "convert": "Convert to EPUB",
        "convert_n": "Convert {n} books to EPUB",
        "open_folder": "Open folder",
        "help": "How do I put it on my e-reader?",
        "status_ready": "Add one or more PDF books to start.",
        "status_n": "{n} book(s) ready.",
        "status_working": "Converting {i} of {n}: {name}",
        "status_done": "Finished: {ok} converted, {bad} with errors.",
        "status_all_done": "All done! {ok} EPUB(s) created.",
        "no_pdf": "Add at least one PDF book first.",
        "not_pdf": "These files are not PDFs and were skipped:\n{names}",
        "error": "Error",
        "pick_pdf": "Choose PDF books",
        "pick_folder": "Choose where to save the EPUBs",
        "pdf_files": "PDF files",
        "all_files": "All files",
        "details": "{chapters} chapters",
        "busy_close": "A conversion is running. Close anyway?",
        "help_title": "Put the EPUB on your e-reader",
        "help_text": (
            "Kobo, PocketBook, Tolino and most e-readers\n"
            "  Connect the e-reader to the PC with its USB cable and copy the .epub file into it.\n\n"
            "Kindle\n"
            "  Use Amazon's «Send to Kindle» page (it accepts EPUB files) or the Kindle app on your PC/phone.\n\n"
            "Phone or tablet\n"
            "  Open the .epub with Google Play Books, Apple Books or any EPUB reader."
        ),
        "send_to_kindle": "Open «Send to Kindle»",
        "close": "Close",
    },
    "es": {
        "subtitle": "Convierte libros PDF en EPUB para tu lector de libros electrónicos",
        "drop": "Arrastra aquí tus libros PDF",
        "drop_click": "o haz clic para elegirlos",
        "drop_nodnd": "Haz clic para elegir tus libros PDF",
        "col_book": "Libro",
        "col_state": "Estado",
        "pending": "Listo para convertir",
        "working": "Convirtiendo…",
        "done": "Hecho ✓",
        "failed": "Error",
        "remove": "Quitar",
        "clear": "Vaciar lista",
        "save_in": "Guardar los EPUB en",
        "save_same": "La misma carpeta que cada PDF",
        "save_other": "Otra carpeta…",
        "advanced": "Opciones avanzadas",
        "book_title": "Título",
        "author": "Autor",
        "meta_hint": "El título y el autor se leen del PDF. Puedes cambiarlos cuando solo hay un libro en la lista.",
        "language": "Idioma",
        "lang_auto": "Detectar automáticamente",
        "cover": "Portada",
        "cover_auto": "Automática",
        "cover_first": "Primera página",
        "cover_none": "Sin portada",
        "images": "Incluir imágenes",
        "footnotes": "Mover las notas al pie al final de cada capítulo",
        "keep_running": "Conservar cabeceras y pies de página",
        "convert": "Convertir a EPUB",
        "convert_n": "Convertir {n} libros a EPUB",
        "open_folder": "Abrir carpeta",
        "help": "¿Cómo lo paso a mi lector?",
        "status_ready": "Añade uno o varios libros PDF para empezar.",
        "status_n": "{n} libro(s) preparado(s).",
        "status_working": "Convirtiendo {i} de {n}: {name}",
        "status_done": "Terminado: {ok} convertido(s), {bad} con errores.",
        "status_all_done": "¡Listo! {ok} EPUB creado(s).",
        "no_pdf": "Añade primero al menos un libro PDF.",
        "not_pdf": "Estos archivos no son PDF y se han ignorado:\n{names}",
        "error": "Error",
        "pick_pdf": "Elige libros PDF",
        "pick_folder": "Elige dónde guardar los EPUB",
        "pdf_files": "Archivos PDF",
        "all_files": "Todos los archivos",
        "details": "{chapters} capítulos",
        "busy_close": "Hay una conversión en marcha. ¿Cerrar de todos modos?",
        "help_title": "Pasar el EPUB a tu lector",
        "help_text": (
            "Kobo, PocketBook, Tolino y la mayoría de lectores\n"
            "  Conecta el lector al PC con su cable USB y copia dentro el archivo .epub.\n\n"
            "Kindle\n"
            "  Usa la página «Send to Kindle» de Amazon (admite archivos EPUB) o la app de Kindle del PC o del móvil.\n\n"
            "Móvil o tableta\n"
            "  Abre el .epub con Google Play Libros, Apple Books o cualquier lector de EPUB."
        ),
        "send_to_kindle": "Abrir «Send to Kindle»",
        "close": "Cerrar",
    },
}

LANGUAGES = [("", None), ("es", "Español"), ("en", "English"), ("ca", "Català"), ("fr", "Français"),
             ("de", "Deutsch"), ("it", "Italiano"), ("pt", "Português")]

SEND_TO_KINDLE = "https://www.amazon.com/sendtokindle"

# Colours and fonts
BG = "#f6f7f9"
CARD = "#ffffff"
BORDER = "#e2e5ea"
TEXT = "#111827"
MUTED = "#646c7a"
ACCENT = "#7c3aed"
ACCENT_DARK = "#6d28d9"
ACCENT_SOFT = "#f3eefe"
GREEN = "#16a34a"
RED = "#dc2626"
FONT = "Segoe UI" if sys.platform == "win32" else "TkDefaultFont"


def ui_language() -> str:
    try:
        if sys.platform == "win32":
            import ctypes

            primary = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF  # type: ignore[attr-defined]
            # Spanish, Catalan, Galician, Basque → Spanish
            return "es" if primary in (0x0A, 0x03, 0x56, 0x2D) else "en"
    except Exception:
        pass
    import locale

    try:
        locale.setlocale(locale.LC_CTYPE, "")
        name = (locale.getlocale(locale.LC_CTYPE)[0] or "").lower()
    except Exception:
        name = ""
    name = name or os.environ.get("LANG", "").lower()
    return "es" if name.startswith(("es", "ca", "gl", "eu", "spanish", "catalan")) else "en"


def resource(name: str) -> Path:
    """Path of a bundled file, both from source and inside the PyInstaller exe."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    return base / "assets" / name if (base / "assets" / name).exists() else Path(__file__).parent / "assets" / name


@dataclass
class Book:
    path: Path
    title: str = ""
    author: str = ""
    state: str = "pending"  # pending | working | done | failed
    output: Path | None = None
    message: str = ""
    warnings: list[str] = field(default_factory=list)


# ------------------------------------------------------------------- the app


class App:
    def __init__(self, root: tk.Tk, initial: list[str] | None = None) -> None:
        self.root = root
        self.t = STRINGS[ui_language()]
        self.books: list[Book] = []
        self.queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.busy = False
        self.out_dir: Path | None = None

        root.title(f"Verto {__version__}")
        root.configure(bg=BG)
        root.minsize(620, 640)
        try:
            icon = resource("verto.ico")
            if icon.exists():
                root.iconbitmap(default=str(icon))
        except tk.TclError:
            pass

        self.title_var = tk.StringVar()
        self.author_var = tk.StringVar()
        self.lang_var = tk.StringVar()
        self.cover_var = tk.StringVar()
        self.images_var = tk.BooleanVar(value=True)
        self.footnotes_var = tk.BooleanVar(value=True)
        self.keep_running_var = tk.BooleanVar(value=False)
        self.save_var = tk.StringVar(value="same")
        self.status_var = tk.StringVar(value=self.t["status_ready"])
        self.advanced_open = False

        self._style()
        self._build()
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        if initial:
            self.add_files(initial)
        self._refresh()
        root.after(100, self._poll)

    # ------------------------------------------------------------- styling
    def _style(self) -> None:
        s = ttk.Style(self.root)
        try:
            s.theme_use("clam")
        except tk.TclError:
            pass
        base = (FONT, 10)
        s.configure(".", background=BG, foreground=TEXT, font=base)
        s.configure("Card.TFrame", background=CARD)
        s.configure("Card.TLabel", background=CARD, foreground=TEXT)
        s.configure("Muted.TLabel", background=BG, foreground=MUTED, font=(FONT, 9))
        s.configure("CardMuted.TLabel", background=CARD, foreground=MUTED, font=(FONT, 9))
        s.configure("Title.TLabel", background=BG, foreground=TEXT, font=(FONT, 18, "bold"))
        s.configure("Section.TLabel", background=BG, foreground=TEXT, font=(FONT, 10, "bold"))
        s.configure("Status.TLabel", background=BG, foreground=MUTED, font=(FONT, 9))
        s.configure("TCheckbutton", background=CARD, foreground=TEXT)
        s.map("TCheckbutton", background=[("active", CARD)])
        s.configure("TRadiobutton", background=BG, foreground=TEXT)
        s.map("TRadiobutton", background=[("active", BG)])
        s.configure("Accent.TButton", background=ACCENT, foreground="white", font=(FONT, 11, "bold"),
                    padding=(18, 10), borderwidth=0, focusthickness=0)
        s.map("Accent.TButton", background=[("disabled", "#c4b5fd"), ("active", ACCENT_DARK)],
              foreground=[("disabled", "white")])
        s.configure("TButton", background=CARD, foreground=TEXT, padding=(10, 5), bordercolor=BORDER,
                    lightcolor=CARD, darkcolor=CARD)
        s.map("TButton", background=[("active", "#f1f3f6"), ("disabled", BG)])
        s.configure("Link.TButton", background=BG, foreground=ACCENT, borderwidth=0, padding=(0, 2),
                    font=(FONT, 9, "underline"), lightcolor=BG, darkcolor=BG, bordercolor=BG)
        s.map("Link.TButton", background=[("active", BG)], foreground=[("active", ACCENT_DARK)])
        s.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT, rowheight=28,
                    bordercolor=BORDER, borderwidth=1)
        s.configure("Treeview.Heading", background=BG, foreground=MUTED, font=(FONT, 9), relief="flat")
        s.map("Treeview", background=[("selected", ACCENT_SOFT)], foreground=[("selected", TEXT)])
        s.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=BORDER, bordercolor=BORDER,
                    lightcolor=ACCENT, darkcolor=ACCENT, thickness=6)
        s.configure("TCombobox", fieldbackground=CARD, background=CARD)
        s.configure("TEntry", fieldbackground=CARD)

    # -------------------------------------------------------------- layout
    def _build(self) -> None:
        t = self.t
        outer = ttk.Frame(self.root, padding=(22, 18, 22, 16))
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)

        # Header
        head = ttk.Frame(outer)
        head.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        try:
            self.logo = tk.PhotoImage(file=str(resource("verto-48.png")))
            ttk.Label(head, image=self.logo).pack(side="left", padx=(0, 12))
        except tk.TclError:
            self.logo = None
        titles = ttk.Frame(head)
        titles.pack(side="left")
        ttk.Label(titles, text="Verto", style="Title.TLabel").pack(anchor="w")
        ttk.Label(titles, text=t["subtitle"], style="Muted.TLabel").pack(anchor="w")

        # Drop zone
        self.drop = tk.Canvas(outer, height=120, bg=BG, highlightthickness=0, cursor="hand2")
        self.drop.grid(row=1, column=0, sticky="ew")
        self.drop.bind("<Configure>", lambda e: self._draw_drop())
        self.drop.bind("<Button-1>", lambda e: self._pick_files())
        self.drop.bind("<Enter>", lambda e: self._draw_drop(hover=True))
        self.drop.bind("<Leave>", lambda e: self._draw_drop())
        if TkinterDnD is not None and hasattr(self.drop, "drop_target_register"):
            self.drop.drop_target_register(DND_FILES)  # type: ignore[attr-defined]
            self.drop.dnd_bind("<<DropEnter>>", lambda e: (self._draw_drop(hover=True), e.action)[1])  # type: ignore[attr-defined]
            self.drop.dnd_bind("<<DropLeave>>", lambda e: (self._draw_drop(), e.action)[1])  # type: ignore[attr-defined]
            self.drop.dnd_bind("<<Drop>>", self._on_drop)  # type: ignore[attr-defined]

        # Book list
        lst = ttk.Frame(outer)
        lst.grid(row=2, column=0, sticky="nsew", pady=(12, 0))
        lst.columnconfigure(0, weight=1)
        lst.rowconfigure(0, weight=1)
        outer.rowconfigure(2, weight=1)
        self.tree = ttk.Treeview(lst, columns=("state",), show="tree headings", height=5, selectmode="extended")
        self.tree.heading("#0", text=t["col_book"], anchor="w")
        self.tree.heading("state", text=t["col_state"], anchor="w")
        self.tree.column("#0", stretch=True, width=340)
        self.tree.column("state", stretch=False, width=210)
        self.tree.tag_configure("done", foreground=GREEN)
        self.tree.tag_configure("failed", foreground=RED)
        self.tree.tag_configure("working", foreground=ACCENT)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(lst, orient="vertical", command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<Double-1>", self._on_double)
        self.tree.bind("<Delete>", lambda e: self._remove_selected())
        if TkinterDnD is not None and hasattr(self.tree, "drop_target_register"):
            self.tree.drop_target_register(DND_FILES)  # type: ignore[attr-defined]
            self.tree.dnd_bind("<<Drop>>", self._on_drop)  # type: ignore[attr-defined]

        btns = ttk.Frame(outer)
        btns.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        self.remove_btn = ttk.Button(btns, text=t["remove"], command=self._remove_selected)
        self.remove_btn.pack(side="left")
        self.clear_btn = ttk.Button(btns, text=t["clear"], command=self._clear)
        self.clear_btn.pack(side="left", padx=(6, 0))

        # Where to save
        save = ttk.Frame(outer)
        save.grid(row=4, column=0, sticky="ew", pady=(14, 0))
        ttk.Label(save, text=t["save_in"], style="Section.TLabel").pack(anchor="w")
        row = ttk.Frame(save)
        row.pack(anchor="w", pady=(2, 0))
        ttk.Radiobutton(row, text=t["save_same"], value="same", variable=self.save_var,
                        command=self._save_changed).pack(side="left")
        self.other_radio = ttk.Radiobutton(row, text=t["save_other"], value="other", variable=self.save_var,
                                           command=self._save_changed)
        self.other_radio.pack(side="left", padx=(16, 0))

        # Advanced (collapsed)
        self.adv_btn = ttk.Button(outer, text="▸  " + t["advanced"], style="Link.TButton", command=self._toggle_advanced)
        self.adv_btn.grid(row=5, column=0, sticky="w", pady=(12, 0))
        self.adv = tk.Frame(outer, bg=CARD, highlightbackground=BORDER, highlightthickness=1, padx=14, pady=12)
        self._build_advanced(self.adv)

        # Convert
        bottom = ttk.Frame(outer)
        bottom.grid(row=7, column=0, sticky="ew", pady=(14, 0))
        bottom.columnconfigure(0, weight=1)
        self.convert_btn = ttk.Button(bottom, text=t["convert"], style="Accent.TButton", command=self._start)
        self.convert_btn.grid(row=0, column=0, sticky="ew")
        self.progress = ttk.Progressbar(bottom, mode="determinate", style="Horizontal.TProgressbar")
        self.progress.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        self.progress.grid_remove()  # shown once a conversion starts
        foot = ttk.Frame(bottom)
        foot.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        foot.columnconfigure(0, weight=1)
        ttk.Label(foot, textvariable=self.status_var, style="Status.TLabel", wraplength=420).grid(row=0, column=0, sticky="w")
        self.open_btn = ttk.Button(foot, text=t["open_folder"], command=self._open_folder)
        self.open_btn.grid(row=0, column=1, padx=(6, 0))
        ttk.Button(bottom, text=t["help"], style="Link.TButton", command=self._show_help).grid(
            row=3, column=0, sticky="w", pady=(6, 0))

    def _build_advanced(self, box: tk.Frame) -> None:
        t = self.t
        box.columnconfigure(1, weight=1)
        ttk.Label(box, text=t["book_title"], style="Card.TLabel").grid(row=0, column=0, sticky="w", pady=3)
        self.title_entry = ttk.Entry(box, textvariable=self.title_var)
        self.title_entry.grid(row=0, column=1, sticky="ew", padx=(10, 0))
        ttk.Label(box, text=t["author"], style="Card.TLabel").grid(row=1, column=0, sticky="w", pady=3)
        self.author_entry = ttk.Entry(box, textvariable=self.author_var)
        self.author_entry.grid(row=1, column=1, sticky="ew", padx=(10, 0))
        ttk.Label(box, text=t["meta_hint"], style="CardMuted.TLabel", wraplength=500).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(0, 8))

        ttk.Label(box, text=t["language"], style="Card.TLabel").grid(row=3, column=0, sticky="w", pady=3)
        self.lang_names = [t["lang_auto"]] + [name for _, name in LANGUAGES[1:]]
        lang = ttk.Combobox(box, state="readonly", values=self.lang_names, textvariable=self.lang_var, width=26)
        lang.grid(row=3, column=1, sticky="w", padx=(10, 0))
        lang.current(0)
        ttk.Label(box, text=t["cover"], style="Card.TLabel").grid(row=4, column=0, sticky="w", pady=3)
        self.cover_keys = ["auto", "first-page", "none"]
        cover = ttk.Combobox(box, state="readonly", textvariable=self.cover_var, width=26,
                             values=[t["cover_auto"], t["cover_first"], t["cover_none"]])
        cover.grid(row=4, column=1, sticky="w", padx=(10, 0))
        cover.current(0)
        self.cover_box = cover

        ttk.Checkbutton(box, text=t["images"], variable=self.images_var).grid(row=5, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Checkbutton(box, text=t["footnotes"], variable=self.footnotes_var).grid(row=6, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(box, text=t["keep_running"], variable=self.keep_running_var).grid(row=7, column=0, columnspan=2, sticky="w")

    def _draw_drop(self, hover: bool = False) -> None:
        c = self.drop
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 10:
            return
        fill = ACCENT_SOFT if hover else CARD
        r = 14
        x0, y0, x1, y1 = 2, 2, w - 2, h - 2
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
               x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
        c.create_polygon(pts, smooth=True, fill=fill, outline=ACCENT if hover else "#c9cdd4", dash=(6, 4), width=2)
        has_dnd = TkinterDnD is not None
        c.create_text(w / 2, h / 2 - (10 if has_dnd else 0), text="⬇  " + (self.t["drop"] if has_dnd else self.t["drop_nodnd"]),
                      fill=ACCENT if hover else TEXT, font=(FONT, 12, "bold"))
        if has_dnd:
            c.create_text(w / 2, h / 2 + 16, text=self.t["drop_click"], fill=MUTED, font=(FONT, 9))

    # ------------------------------------------------------------ actions
    def add_files(self, paths: list[str]) -> None:
        skipped = []
        known = {b.path.resolve() for b in self.books}
        for raw in paths:
            p = Path(raw)
            if p.is_dir():
                candidates = sorted(p.glob("*.pdf")) + sorted(p.glob("*.PDF"))
            else:
                candidates = [p]
            for f in candidates:
                if f.suffix.lower() != ".pdf" or not f.is_file():
                    skipped.append(f.name)
                    continue
                if f.resolve() in known:
                    continue
                known.add(f.resolve())
                book = Book(f)
                try:
                    import pymupdf

                    with pymupdf.open(str(f)) as doc:
                        meta = doc.metadata or {}
                    book.title = clean_meta_title(meta.get("title")) or ""
                    book.author = clean_meta_author(meta.get("author")) or ""
                except Exception:
                    pass
                self.books.append(book)
        if skipped:
            messagebox.showinfo("Verto", self.t["not_pdf"].format(names="\n".join(skipped[:10])))
        self._refresh()

    def _on_drop(self, event) -> str:
        self._draw_drop()
        if not self.busy:
            self.add_files(list(self.root.tk.splitlist(event.data)))
        return getattr(event, "action", "copy")

    def _pick_files(self) -> None:
        if self.busy:
            return
        t = self.t
        paths = filedialog.askopenfilenames(title=t["pick_pdf"], filetypes=[(t["pdf_files"], "*.pdf"), (t["all_files"], "*.*")])
        if paths:
            self.add_files(list(paths))

    def _remove_selected(self) -> None:
        if self.busy:
            return
        ids = {int(i) for i in self.tree.selection()}
        self.books = [b for n, b in enumerate(self.books) if n not in ids]
        self._refresh()

    def _clear(self) -> None:
        if not self.busy:
            self.books.clear()
            self._refresh()

    def _save_changed(self) -> None:
        if self.save_var.get() == "other":
            folder = filedialog.askdirectory(title=self.t["pick_folder"])
            if folder:
                self.out_dir = Path(folder)
            else:
                self.save_var.set("same")
                self.out_dir = None
        else:
            self.out_dir = None
        label = self.t["save_other"] if self.out_dir is None else f"{self.t['save_other'].rstrip('…')}: {self.out_dir.name}"
        self.other_radio.configure(text=label)

    def _toggle_advanced(self) -> None:
        self.advanced_open = not self.advanced_open
        arrow = "▾" if self.advanced_open else "▸"
        self.adv_btn.configure(text=f"{arrow}  {self.t['advanced']}")
        if self.advanced_open:
            self.adv.grid(row=6, column=0, sticky="ew", pady=(6, 0))
        else:
            self.adv.grid_remove()

    def _on_double(self, _event) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        book = self.books[int(sel[0])]
        if book.state == "done" and book.output:
            self._reveal(book.output)
        elif book.state == "failed":
            messagebox.showerror(self.t["error"], book.message)

    def _options(self, book: Book) -> ConversionOptions:
        single = len(self.books) == 1
        lang_index = self.lang_names.index(self.lang_var.get()) if self.lang_var.get() in self.lang_names else 0
        cover_index = self.cover_box.current()
        return ConversionOptions(
            title=(self.title_var.get().strip() if single else book.title) or None,
            author=(self.author_var.get().strip() if single else book.author) or None,
            language=LANGUAGES[lang_index][0] or None,
            cover=self.cover_keys[cover_index if cover_index >= 0 else 0],
            images=self.images_var.get(),
            keep_running=self.keep_running_var.get(),
            footnotes=self.footnotes_var.get(),
        )

    def _output_for(self, book: Book) -> Path:
        folder = self.out_dir or book.path.parent
        return folder / (book.path.stem + ".epub")

    def _start(self) -> None:
        if self.busy:
            return
        todo = [b for b in self.books if b.state != "done"]
        if not self.books:
            messagebox.showinfo("Verto", self.t["no_pdf"])
            return
        if not todo:  # everything converted already: convert again
            for b in self.books:
                b.state = "pending"
            todo = list(self.books)
        jobs = [(b, self._output_for(b), self._options(b)) for b in todo]
        self.busy = True
        self.progress.configure(maximum=len(jobs), value=0)
        self.progress.grid()
        self._refresh()
        threading.Thread(target=self._work, args=(jobs,), daemon=True).start()

    def _work(self, jobs: list[tuple[Book, Path, ConversionOptions]]) -> None:
        for i, (book, out, options) in enumerate(jobs, 1):
            self.queue.put(("start", (i, len(jobs), book)))
            try:
                out.parent.mkdir(parents=True, exist_ok=True)
                result = convert(str(book.path), str(out), options)
                self.queue.put(("done", (book, result)))
            except ConversionError as exc:
                self.queue.put(("failed", (book, str(exc))))
            except Exception as exc:  # show anything unexpected instead of hanging
                self.queue.put(("failed", (book, f"{type(exc).__name__}: {exc}")))
        self.queue.put(("finished", None))

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "start":
                    i, n, book = payload  # type: ignore[misc]
                    book.state = "working"
                    self.status_var.set(self.t["status_working"].format(i=i, n=n, name=book.path.name))
                elif kind == "done":
                    book, result = payload  # type: ignore[misc]
                    book.state = "done"
                    book.output = Path(result.output)
                    book.message = self.t["details"].format(chapters=result.chapters, pages=result.pages)
                    book.warnings = list(result.warnings)
                    self.progress.configure(value=float(self.progress.cget("value")) + 1)
                elif kind == "failed":
                    book, msg = payload  # type: ignore[misc]
                    book.state = "failed"
                    book.message = msg
                    self.progress.configure(value=float(self.progress.cget("value")) + 1)
                elif kind == "finished":
                    self.busy = False
                    ok = sum(b.state == "done" for b in self.books)
                    bad = sum(b.state == "failed" for b in self.books)
                    key = "status_all_done" if bad == 0 else "status_done"
                    self.status_var.set(self.t[key].format(ok=ok, bad=bad))
                self._refresh(keep_status=True)
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    # ------------------------------------------------------------- views
    def _refresh(self, keep_status: bool = False) -> None:
        t = self.t
        selected = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        for n, b in enumerate(self.books):
            state = {
                "pending": t["pending"],
                "working": t["working"],
                "done": f"{t['done']}  {b.message}",
                "failed": f"{t['failed']}: {b.message}"[:60],
            }[b.state]
            name = b.title or b.path.stem
            if b.author:
                name = f"{name} — {b.author}"
            self.tree.insert("", "end", iid=str(n), text="  " + name, values=(state,), tags=(b.state,))
        for iid in selected:
            if self.tree.exists(iid):
                self.tree.selection_add(iid)

        n = len(self.books)
        single = n == 1
        if single and not self.busy:
            b = self.books[0]
            if not self.title_var.get() or self._meta_for != b.path:
                self.title_var.set(b.title)
                self.author_var.set(b.author)
            self._meta_for = b.path
        elif not single:
            self.title_var.set("")
            self.author_var.set("")
            self._meta_for = None
        for entry in (self.title_entry, self.author_entry):
            entry.configure(state="normal" if single and not self.busy else "disabled")

        self.convert_btn.configure(
            text=t["convert"] if n <= 1 else t["convert_n"].format(n=n),
            state="disabled" if self.busy or n == 0 else "normal",
        )
        for w in (self.remove_btn, self.clear_btn):
            w.configure(state="disabled" if self.busy or n == 0 else "normal")
        done = [b for b in self.books if b.state == "done"]
        self.open_btn.configure(state="normal" if done and not self.busy else "disabled")
        if not keep_status and not self.busy:
            self.status_var.set(t["status_ready"] if n == 0 else t["status_n"].format(n=n))

    _meta_for: Path | None = None

    def _open_folder(self) -> None:
        done = [b for b in self.books if b.state == "done" and b.output]
        if done:
            self._reveal(done[-1].output)  # type: ignore[arg-type]

    def _reveal(self, path: Path) -> None:
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", "/select,", str(path)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path.parent)])
        except Exception as exc:
            messagebox.showerror(self.t["error"], str(exc))

    def _show_help(self) -> None:
        t = self.t
        win = tk.Toplevel(self.root, bg=BG, padx=22, pady=18)
        win.title(t["help_title"])
        win.transient(self.root)
        win.resizable(False, False)
        ttk.Label(win, text=t["help_title"], style="Section.TLabel").pack(anchor="w", pady=(0, 8))
        ttk.Label(win, text=t["help_text"], justify="left", wraplength=460).pack(anchor="w")
        row = ttk.Frame(win)
        row.pack(anchor="w", pady=(14, 0))
        ttk.Button(row, text=t["send_to_kindle"], command=lambda: webbrowser.open(SEND_TO_KINDLE)).pack(side="left")
        ttk.Button(row, text=t["close"], command=win.destroy).pack(side="left", padx=(8, 0))
        win.grab_set()

    def _on_close(self) -> None:
        if self.busy and not messagebox.askyesno("Verto", self.t["busy_close"]):
            return
        self.root.destroy()


def _dpi_aware() -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # type: ignore[attr-defined]
        except Exception:
            pass


def run_gui(initial: list[str] | None = None) -> None:
    _dpi_aware()
    root = TkinterDnD.Tk() if TkinterDnD is not None else tk.Tk()
    App(root, initial)
    root.mainloop()


def main() -> int:  # entry point for verto-gui and the Windows exe
    run_gui(sys.argv[1:] or None)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
