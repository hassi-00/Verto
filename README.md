<p align="center">
  <img src="src/verto/assets/verto-256.png" width="96" alt="Verto">
</p>

<h1 align="center">Verto</h1>

<p align="center">
  Convierte libros PDF en EPUB limpios para tu lector de libros electrónicos.<br>
  <em>Turn PDF books into clean EPUBs for your e-reader.</em><br><br>
  <a href="#español">Español</a> · <a href="#english">English</a>
</p>

<p align="center">
  <img src="docs/captura.png" width="460" alt="Ventana de Verto">
</p>

---

## Español

Leer un PDF en un Kindle o un Kobo es incómodo: la letra no se puede agrandar, las páginas no se adaptan a la pantalla y los párrafos salen cortados. **Verto reconstruye el libro como un EPUB de verdad**, el formato que usan los lectores electrónicos, para que el texto fluya y puedas cambiar la letra a tu gusto. (*Verto* es latín: «yo convierto».)

### Descargar y usar

1. Descarga **`Verto-x.y.z-windows.exe`** desde [Releases](../../releases/latest). No hay que instalar nada.
2. Ábrelo y **arrastra tus libros PDF** a la ventana (o haz clic para elegirlos). Puedes poner varios a la vez.
3. Pulsa **Convertir a EPUB**. Cada EPUB se guarda junto a su PDF (o en la carpeta que elijas).
4. ¿No sabes cómo pasarlo al lector? Pulsa *¿Cómo lo paso a mi lector?* en la propia app.

> Windows puede avisar de que la app «no es habitual» porque no está firmada: pulsa *Más información › Ejecutar de todas formas*.

### Qué hace mejor que otros conversores

La mayoría de conversores copian las líneas del PDF tal cual. Verto lee el libro como lo haría una persona:

- **Párrafos reales**: une las líneas usando la tipografía del propio libro, incluso los párrafos que siguen en la página siguiente.
- **Quita los guiones de final de línea**: `pa-` + `ciente` vuelve a ser `paciente`, pero `ciencia-ficción` conserva su guion.
- **Elimina cabeceras, pies y números de página** repetidos.
- **Capítulos e índice navegable**, a partir de los marcadores del PDF o de los títulos.
- Conserva **cursivas, negritas, imágenes y notas al pie** (que pasan al final de cada capítulo).
- Lee **textos a dos columnas** en orden y genera **portada y metadatos** (título, autor, idioma).
- El resultado es **EPUB 3 válido**, compatible con lectores antiguos.

Funciona mejor con libros digitales (novelas, ensayos, manuales). Los PDF escaneados necesitan antes un OCR, por ejemplo con [OCRmyPDF](https://ocrmypdf.readthedocs.io/).

### Opciones avanzadas

En la ventana, *Opciones avanzadas* permite cambiar título y autor, el idioma, la portada (automática, primera página o ninguna), y si se incluyen imágenes, se mueven las notas o se conservan las cabeceras.

---

## English

Reading a PDF on a Kindle or Kobo is painful: you can't enlarge the text, pages don't fit the screen and paragraphs break mid-line. **Verto rebuilds the book as a real EPUB**, the format e-readers use, so the text flows and you can change the font as you like. (*Verto* is Latin for "I turn, I convert".)

### Download and use

1. Download **`Verto-x.y.z-windows.exe`** from [Releases](../../releases/latest). Nothing to install.
2. Open it and **drag your PDF books** into the window (or click to choose them). Several at once is fine.
3. Press **Convert to EPUB**. Each EPUB is saved next to its PDF (or in a folder you choose).
4. Not sure how to put it on your e-reader? Click *How do I put it on my e-reader?* in the app.

> Windows may warn that the app "isn't commonly downloaded" because it is not signed: click *More info › Run anyway*.

### What it does better than other converters

- **Real paragraphs**, joined using the book's own typography, including those that continue on the next page.
- **Hyphenation undone**: `pa-` + `ciente` becomes `paciente`, while `ciencia-ficción` keeps its hyphen.
- **Running headers, footers and page numbers removed.**
- **Chapters and a navigable table of contents**, from the PDF bookmarks or the headings.
- **Italics, bold, images and footnotes** kept (footnotes move to each chapter's end).
- **Two-column layouts** read in order; **cover and metadata** (title, author, language) generated.
- Output is **valid EPUB 3**, with fallbacks for older readers.

Works best with digitally produced books. Scanned PDFs need OCR first (e.g. [OCRmyPDF](https://ocrmypdf.readthedocs.io/)).

---

## Para desarrolladores / For developers

### Línea de comandos / Command line

```bash
pip install git+https://github.com/hassi-00/Verto.git
verto book.pdf                       # writes book.epub next to the PDF
verto *.pdf -o converted/            # several files into a folder
verto book.pdf --pages 7-310         # skip front matter / appendices
verto book.pdf --cover none          # or first-page / cover.jpg
verto book.pdf --toc headings        # ignore the PDF bookmarks
verto book.pdf --inspect             # show what was detected, without converting
verto book.pdf --check               # validate with EPUBCheck (needs Java)
verto                                # open the window
```

| Opción / Option | Qué hace / What it does |
| --- | --- |
| `--toc auto\|outline\|headings\|none` | Origen de los capítulos / where chapters come from |
| `--split-level N` | Nuevo archivo en títulos de nivel ≤ N / new file at headings of level ≤ N (default 2) |
| `--keep-running` | Conservar cabeceras y pies / keep running headers and footers |
| `--no-footnotes` | No mover las notas / leave footnotes in place |
| `--no-images` / `--image-max-px N` | Sin imágenes / reducir las grandes (1600 px) |
| `--password` | PDF cifrados / encrypted PDFs |

### Cómo funciona / How it works

1. **Extract** (`extract.py`): PyMuPDF gives every text span with its font, size and position.
2. **Layout** (`layout.py`): a recursive XY-cut splits pages into columns and bands; images become pseudo-lines; drop caps are reattached.
3. **Analyse** (`analyze.py`): body font, line pitch, justification and indent are measured; repeated top/bottom lines are tagged as headers, footers or page numbers; footnotes are detected.
4. **Paragraphs** (`paragraphs.py`): lines are joined unless gap, indent, a ragged last line or a font change starts a new paragraph; hyphens are resolved against the book's own vocabulary.
5. **Headings** (`headings.py`): the PDF outline is matched to paragraphs; otherwise short, bigger/bold/centred/numbered paragraphs become headings.
6. **Chapters, images, metadata, HTML, EPUB**: XHTML files, nested navigation, an NCX for old readers and a CSS that respects reader settings.

### Compilar / Build

```powershell
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]" pyinstaller
.venv\Scripts\python -m pytest     # tests with synthetic PDF books
.\build_exe.ps1                    # dist\Verto-x.y.z-windows.exe
```

Al publicar una etiqueta `vX.Y.Z`, GitHub Actions compila el `.exe` y lo adjunta a la Release. / Pushing a `vX.Y.Z` tag makes GitHub Actions build the `.exe` and attach it to the Release.

## Licencia / License

AGPL-3.0-or-later © Mohamed Hassi. Verto usa / is built on [PyMuPDF](https://pymupdf.readthedocs.io/) (AGPL).
