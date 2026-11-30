from pathlib import Path

BASE = Path(__file__).parent.parent
EXPORT_DIR = BASE / "dados" / "curriculo" / "exportados"
EXPORT_DIR.mkdir(parents=True, exist_ok=True)


def exportar_docx(curriculo, nome="curriculo"):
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
    out = EXPORT_DIR / f"{nome}.docx"
    doc.save(str(out))
    return out


def exportar_pdf(curriculo, nome="curriculo"):
    # Fallback: gera texto simples em .txt (PDF requer reportlab)
    out = EXPORT_DIR / f"{nome}.txt"
    linhas = []
    for sec, val in curriculo.items():
        linhas.append(f"## {sec}")
        if isinstance(val, list):
            for item in val:
                linhas.append(f"- {item}")
        else:
            linhas.append(str(val))
    out.write_text("\n".join(linhas), encoding="utf-8")
    return out