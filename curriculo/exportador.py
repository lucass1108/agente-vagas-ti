import os
from pathlib import Path

BASE = Path(__file__).parent.parent
EXPORT_DIR = BASE / "dados" / "curriculo" / "exportados"
EXPORT_DIR.mkdir(parents=True, exist_ok=True)


def _texto_curriculo(curriculo, idioma="pt"):
    linhas = []
    cab = curriculo.get("cabecalho", "")
    if cab:
        linhas.append(cab)
    if curriculo.get("resumo"):
        linhas.append("")
        linhas.append("RESUMO" if idioma == "pt" else "SUMMARY")
        linhas.append(curriculo["resumo"])
    for sec in ["competencias", "projetos", "experiencia", "formacao", "destaques", "idiomas"]:
        val = curriculo.get(sec, [])
        if not val:
            continue
        linhas.append("")
        linhas.append(sec.upper())
        if isinstance(val, list):
            for item in val:
                linhas.append(f"- {item}")
        else:
            linhas.append(str(val))
    return "\n".join(linhas)


def exportar_docx(curriculo, nome="curriculo", idioma="pt"):
    try:
        import docx
    except ImportError:
        raise RuntimeError("python-docx não instalado")
    doc = docx.Document()
    for sec, val in curriculo.items():
        doc.add_heading(sec.capitalize(), level=1)
        if isinstance(val, list):
            for item in val:
                doc.add_paragraph(item, style="List Bullet")
        else:
            doc.add_paragraph(str(val))
    out = EXPORT_DIR / f"{nome}_{idioma}.docx"
    doc.save(str(out))
    return out


def exportar_pdf(curriculo, nome="curriculo", idioma="pt"):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    texto = _texto_curriculo(curriculo, idioma)
    out = EXPORT_DIR / f"{nome}_{idioma}.pdf"
    c = canvas.Canvas(str(out), pagesize=A4)
    width, height = A4
    y = height - 50
    for line in texto.split("\n"):
        if y < 50:
            c.showPage()
            y = height - 50
        c.drawString(50, y, line[:110])
        y -= 14
    c.save()
    return out