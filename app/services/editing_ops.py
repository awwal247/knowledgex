# knowledgex/app/services/editing_ops.py
"""Edit engine with no web or database dependencies.

An LLM never touches file bytes. It only proposes an operations list; these
functions apply allowlisted operations with python-docx, openpyxl, python-pptx
or plain text handling, then reopen the result to prove it is still valid.
"""
from __future__ import annotations

import csv
import io
import re

EDITABLE = {"docx", "xlsx", "pptx", "txt", "md", "csv"}

OPS_BY_FORMAT = {
    "docx": {"replace_text", "rewrite_paragraph", "fix_grammar", "delete_paragraph", "insert_paragraph_after"},
    "txt": {"replace_text", "rewrite_paragraph", "fix_grammar", "delete_paragraph", "insert_paragraph_after"},
    "md": {"replace_text", "rewrite_paragraph", "fix_grammar", "delete_paragraph", "insert_paragraph_after"},
    "xlsx": {"set_cell", "append_row", "replace_text"},
    "csv": {"set_cell", "append_row", "replace_text"},
    "pptx": {"replace_slide_text", "replace_text"},
}

MAX_STRUCTURE_CHARS = 18000


class EditError(ValueError):
    """Message is safe to show to the user."""


# ---- Structure view (what the planner sees) --------------------------------

def structure_view(data: bytes, ext: str) -> str:
    if ext == "docx":
        import docx

        doc = docx.Document(io.BytesIO(data))
        lines = [f"[P{i}] {p.text}" for i, p in enumerate(doc.paragraphs) if p.text.strip()]
    elif ext in {"txt", "md"}:
        lines = [f"[P{i}] {p}" for i, p in enumerate(_split_paragraphs(data.decode("utf-8", "replace")))]
    elif ext == "xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data))
        lines = []
        for ws in wb.worksheets:
            lines.append(f"Sheet: {ws.title}")
            for row in ws.iter_rows():
                for cell in row:
                    if cell.value is not None:
                        lines.append(f"{ws.title}!{cell.coordinate} = {cell.value}")
    elif ext == "csv":
        rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig", "replace"))))
        lines = [f"csv!{_col(c + 1)}{r + 1} = {v}" for r, row in enumerate(rows) for c, v in enumerate(row)]
    elif ext == "pptx":
        from pptx import Presentation

        prs = Presentation(io.BytesIO(data))
        lines = []
        for n, slide in enumerate(prs.slides, 1):
            lines.append(f"[Slide {n}]")
            for shape in slide.shapes:
                if shape.has_text_frame and shape.text_frame.text.strip():
                    lines.append(shape.text_frame.text)
    else:
        raise EditError("Editing isn't supported for this file type. Convert it to DOCX, XLSX, PPTX, TXT, MD or CSV first.")
    text = "\n".join(lines)
    return text[:MAX_STRUCTURE_CHARS]


def _split_paragraphs(text: str) -> list[str]:
    return [p for p in re.split(r"\n\s*\n", text) if p.strip()]


def _col(n: int) -> str:
    out = ""
    while n:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


# ---- Applying operations -----------------------------------------------------

def apply_ops(data: bytes, ext: str, ops: list[dict]) -> tuple[bytes, list[dict]]:
    """Return (new_bytes, changes). Each change is {location, before, after}."""
    if ext not in EDITABLE:
        raise EditError("Editing isn't supported for this file type.")
    allowed = OPS_BY_FORMAT[ext]
    for op in ops:
        if op["op"] not in allowed:
            raise EditError(f"The edit '{op['op']}' can't be applied to .{ext} files.")
    if ext in {"docx", "txt", "md"}:
        ops = _order_index_ops(ops)
    handler = {
        "docx": _apply_docx,
        "txt": _apply_text,
        "md": _apply_text,
        "xlsx": _apply_xlsx,
        "csv": _apply_csv,
        "pptx": _apply_pptx,
    }[ext]
    new_bytes, changes = handler(data, ops)
    if not changes:
        raise EditError("The requested change didn't match anything in the document.")
    validate_output(new_bytes, ext)
    return new_bytes, changes


INDEXED_OPS = {"rewrite_paragraph", "fix_grammar", "delete_paragraph", "insert_paragraph_after"}


def _order_index_ops(ops: list[dict]) -> list[dict]:
    """Plans refer to paragraph numbers of the original file. Apply text replacements first,
    then index-based edits from the last paragraph backwards so earlier numbers stay valid."""

    def position(op: dict) -> int:
        try:
            return -int(op.get("index"))
        except (TypeError, ValueError):
            return 0

    plain = [op for op in ops if op["op"] not in INDEXED_OPS]
    indexed = sorted((op for op in ops if op["op"] in INDEXED_OPS), key=position)
    return plain + indexed


def validate_output(data: bytes, ext: str) -> None:
    """Reopen the edited file with the same library family to prove it's valid."""
    try:
        if ext == "docx":
            import docx

            docx.Document(io.BytesIO(data))
        elif ext == "xlsx":
            from openpyxl import load_workbook

            load_workbook(io.BytesIO(data))
        elif ext == "pptx":
            from pptx import Presentation

            Presentation(io.BytesIO(data))
        else:
            data.decode("utf-8")
    except Exception as exc:
        raise EditError("The edited file failed validation, so it was discarded.") from exc


# -- docx --

def _set_paragraph_text(paragraph, text: str) -> None:
    """Replace paragraph text, keeping the first run's formatting."""
    runs = paragraph.runs
    if not runs:
        paragraph.add_run(text)
        return
    runs[0].text = text
    for run in runs[1:]:
        run.text = ""


def _replace_in_paragraph(paragraph, find: str, replace: str) -> bool:
    if find not in paragraph.text:
        return False
    for run in paragraph.runs:  # formatting-preserving when the match is inside one run
        if find in run.text:
            run.text = run.text.replace(find, replace)
            return True
    _set_paragraph_text(paragraph, paragraph.text.replace(find, replace))  # match spans runs
    return True


def _apply_docx(data: bytes, ops: list[dict]):
    import copy

    import docx

    document = docx.Document(io.BytesIO(data))
    changes = []
    for op in ops:
        kind = op["op"]
        paragraphs = document.paragraphs
        if kind == "replace_text":
            find, replace = str(op.get("find", "")), str(op.get("replace", ""))
            if not find:
                raise EditError("A replace edit was missing the text to find.")
            for i, p in enumerate(paragraphs):
                before = p.text
                if _replace_in_paragraph(p, find, replace):
                    changes.append({"location": f"Paragraph {i}", "before": before, "after": p.text})
        elif kind in {"rewrite_paragraph", "fix_grammar"}:
            idx = _index(op, len(paragraphs))
            before = paragraphs[idx].text
            _set_paragraph_text(paragraphs[idx], str(op.get("text", "")))
            changes.append({"location": f"Paragraph {idx}", "before": before, "after": paragraphs[idx].text})
        elif kind == "delete_paragraph":
            idx = _index(op, len(paragraphs))
            target = paragraphs[idx]
            changes.append({"location": f"Paragraph {idx}", "before": target.text, "after": ""})
            target._element.getparent().remove(target._element)
        elif kind == "insert_paragraph_after":
            idx = _index(op, len(paragraphs))
            anchor = paragraphs[idx]
            new_el = copy.deepcopy(anchor._element)
            anchor._element.addnext(new_el)
            from docx.text.paragraph import Paragraph

            new_p = Paragraph(new_el, anchor._parent)
            _set_paragraph_text(new_p, str(op.get("text", "")))
            changes.append({"location": f"After paragraph {idx}", "before": "", "after": new_p.text})
    out = io.BytesIO()
    document.save(out)
    return out.getvalue(), changes


def _index(op: dict, length: int) -> int:
    try:
        idx = int(op.get("index"))
    except (TypeError, ValueError):
        raise EditError("An edit referred to a paragraph that doesn't exist.")
    if not 0 <= idx < length:
        raise EditError("An edit referred to a paragraph that doesn't exist.")
    return idx


# -- txt / md --

def _apply_text(data: bytes, ops: list[dict]):
    text = data.decode("utf-8", "replace")
    paragraphs = _split_paragraphs(text)
    changes = []
    for op in ops:
        kind = op["op"]
        if kind == "replace_text":
            find, replace = str(op.get("find", "")), str(op.get("replace", ""))
            if not find:
                raise EditError("A replace edit was missing the text to find.")
            for i, p in enumerate(paragraphs):
                if find in p:
                    new = p.replace(find, replace)
                    changes.append({"location": f"Paragraph {i}", "before": p, "after": new})
                    paragraphs[i] = new
        elif kind in {"rewrite_paragraph", "fix_grammar"}:
            idx = _index(op, len(paragraphs))
            changes.append({"location": f"Paragraph {idx}", "before": paragraphs[idx], "after": str(op.get("text", ""))})
            paragraphs[idx] = str(op.get("text", ""))
        elif kind == "delete_paragraph":
            idx = _index(op, len(paragraphs))
            changes.append({"location": f"Paragraph {idx}", "before": paragraphs.pop(idx), "after": ""})
        elif kind == "insert_paragraph_after":
            idx = _index(op, len(paragraphs))
            paragraphs.insert(idx + 1, str(op.get("text", "")))
            changes.append({"location": f"After paragraph {idx}", "before": "", "after": str(op.get("text", ""))})
    return ("\n\n".join(paragraphs) + "\n").encode("utf-8"), changes


# -- xlsx --

_CELL = re.compile(r"^[A-Za-z]{1,3}[1-9][0-9]{0,6}$")


def _check_formula(value: str, sheetnames: list[str]) -> None:
    from openpyxl.formula import Tokenizer

    try:
        tokens = Tokenizer(value).items
    except Exception:
        raise EditError("A formula in the edit isn't valid.")
    depth = 0
    for t in tokens:
        if t.subtype == "OPEN" or (t.type == "FUNC" and t.subtype == "OPEN"):
            depth += 1
        elif t.subtype == "CLOSE":
            depth -= 1
        if t.type == "OPERAND" and t.subtype == "RANGE" and "!" in t.value:
            sheet = t.value.split("!")[0].strip("'")
            if sheet not in sheetnames:
                raise EditError(f"A formula refers to a sheet that doesn't exist: {sheet}.")
    if depth != 0:
        raise EditError("A formula in the edit has unbalanced parentheses.")


def _coerce(value):
    """Typed values from text: numbers become numbers; others stay text."""
    if value is None:
        return None
    s = str(value)
    if s.startswith("="):
        return s
    try:
        return int(s) if re.fullmatch(r"-?\d+", s) else float(s) if re.fullmatch(r"-?\d+\.\d+", s) else s
    except ValueError:
        return s


def _apply_xlsx(data: bytes, ops: list[dict]):
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data))
    names = wb.sheetnames
    changes = []
    for op in ops:
        kind = op["op"]
        if kind == "replace_text":
            find, replace = str(op.get("find", "")), str(op.get("replace", ""))
            if not find:
                raise EditError("A replace edit was missing the text to find.")
            for ws in wb.worksheets:
                for row in ws.iter_rows():
                    for cell in row:
                        if isinstance(cell.value, str) and find in cell.value:
                            before = cell.value
                            cell.value = cell.value.replace(find, replace)
                            changes.append({"location": f"{ws.title}!{cell.coordinate}", "before": before, "after": cell.value})
            continue
        sheet = str(op.get("sheet", ""))
        if sheet not in names:
            raise EditError(f"Sheet '{sheet}' doesn't exist.")
        ws = wb[sheet]
        if kind == "set_cell":
            coord = str(op.get("cell", "")).upper()
            if not _CELL.match(coord):
                raise EditError(f"'{coord}' isn't a valid cell reference.")
            value = _coerce(op.get("value"))
            if isinstance(value, str) and value.startswith("="):
                _check_formula(value, names)
            before = ws[coord].value
            ws[coord].value = value
            changes.append({"location": f"{sheet}!{coord}", "before": "" if before is None else str(before), "after": str(value)})
        elif kind == "append_row":
            values = [_coerce(v.strip()) for v in str(op.get("values", "")).split("|")]
            for v in values:
                if isinstance(v, str) and v.startswith("="):
                    _check_formula(v, names)
            ws.append(values)
            changes.append({"location": f"{sheet} row {ws.max_row}", "before": "", "after": " | ".join(map(str, values))})
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue(), changes


# -- csv --

def _apply_csv(data: bytes, ops: list[dict]):
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig", "replace"))))
    changes = []
    for op in ops:
        kind = op["op"]
        if kind == "replace_text":
            find, replace = str(op.get("find", "")), str(op.get("replace", ""))
            if not find:
                raise EditError("A replace edit was missing the text to find.")
            for r, row in enumerate(rows):
                for c, v in enumerate(row):
                    if find in v:
                        row[c] = v.replace(find, replace)
                        changes.append({"location": f"{_col(c + 1)}{r + 1}", "before": v, "after": row[c]})
        elif kind == "set_cell":
            coord = str(op.get("cell", "")).upper()
            m = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]*)", coord)
            if not m:
                raise EditError(f"'{coord}' isn't a valid cell reference.")
            col = 0
            for ch in m.group(1):
                col = col * 26 + ord(ch) - 64
            r, c = int(m.group(2)) - 1, col - 1
            if r >= len(rows):
                raise EditError(f"Row {r + 1} doesn't exist.")
            while len(rows[r]) <= c:
                rows[r].append("")
            before = rows[r][c]
            rows[r][c] = str(op.get("value", ""))
            changes.append({"location": coord, "before": before, "after": rows[r][c]})
        elif kind == "append_row":
            values = [v.strip() for v in str(op.get("values", "")).split("|")]
            rows.append(values)
            changes.append({"location": f"row {len(rows)}", "before": "", "after": " | ".join(values)})
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue().encode("utf-8"), changes


# -- pptx --

def _apply_pptx(data: bytes, ops: list[dict]):
    from pptx import Presentation

    prs = Presentation(io.BytesIO(data))
    changes = []
    for op in ops:
        find, replace = str(op.get("find", "")), str(op.get("replace", ""))
        if not find:
            raise EditError("A replace edit was missing the text to find.")
        only = None
        if op["op"] == "replace_slide_text":
            try:
                only = int(op.get("slide"))
            except (TypeError, ValueError):
                raise EditError("A slide edit didn't say which slide to change.")
            if not 1 <= only <= len(prs.slides):
                raise EditError(f"Slide {only} doesn't exist.")
        for n, slide in enumerate(prs.slides, 1):
            if only is not None and n != only:
                continue
            for shape in slide.shapes:
                if not shape.has_text_frame:
                    continue
                for para in shape.text_frame.paragraphs:
                    for run in para.runs:  # run-level replace keeps fonts, sizes and layout
                        if find in run.text:
                            before = run.text
                            run.text = run.text.replace(find, replace)
                            changes.append({"location": f"Slide {n}", "before": before, "after": run.text})
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue(), changes
