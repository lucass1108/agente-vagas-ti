import json, os, re
from pathlib import Path

BASE = Path(__file__).parent.parent
CURRICULO_DIR = BASE / "dados" / "curriculo"
CURRICULO_DIR.mkdir(parents=True, exist_ok=True)
CURRICULO_JSON = CURRICULO_DIR / "curriculo_base.json"


def ler_markdown(texto):
    secoes = {"cabecalho": "", "resumo": "", "projetos": [], "competencias": [], "formacao": [],
              "experiencia": [], "destaques": [], "idiomas": []}
    linhas = texto.splitlines()
    atual = None
    for ln in linhas:
        s = ln.strip()
        if s.startswith("#"):
            titulo = s.lstrip("#").strip().lower()
            if "resumo" in titulo or "perfil" in titulo:
                atual = "resumo"
            elif "projeto" in titulo:
                atual = "projetos"
            elif "compet" in titulo or "skill" in titulo or "tecn" in titulo:
                atual = "competencias"
            elif "forma" in titulo or "educa" in titulo:
                atual = "formacao"
            elif "experi" in titulo:
                atual = "experiencia"
            elif "destaque" in titulo or "conquista" in titulo or "diferencial" in titulo:
                atual = "destaques"
            elif "idioma" in titulo:
                atual = "idiomas"
            else:
                atual = "cabecalho" if atual is None else atual
            continue
        if not s:
            continue
        if atual == "cabecalho" and not secoes["cabecalho"]:
            secoes["cabecalho"] = s
        elif atual in ("resumo",):
            secoes["resumo"] += (" " + s)
        elif atual in ("projetos", "competencias", "formacao", "experiencia", "destaques", "idiomas"):
            secoes[atual].append(s)
    secoes["resumo"] = secoes["resumo"].strip()
    return secoes


def ler_docx(caminho):
    try:
        import docx
    except ImportError:
        raise RuntimeError("python-docx não instalado")
    doc = docx.Document(caminho)
    texto = "\n".join(p.text for p in doc.paragraphs)
    return ler_markdown(texto)


def ler_pdf(caminho):
    try:
        import pdfplumber
    except ImportError:
        raise RuntimeError("pdfplumber não instalado")
    texto = ""
    with pdfplumber.open(caminho) as pdf:
        for page in pdf.pages:
            texto += (page.extract_text() or "") + "\n"
    return ler_markdown(texto)


def ler_curriculo(caminho):
    p = Path(caminho)
    if not p.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {caminho}")
    ext = p.suffix.lower()
    if ext in (".md", ".txt"):
        return ler_markdown(p.read_text(encoding="utf-8"))
    if ext == ".docx":
        return ler_docx(str(p))
    if ext == ".pdf":
        return ler_pdf(str(p))
    raise ValueError(f"Formato não suportado: {ext}")


def salvar_base(dados):
    CURRICULO_JSON.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    return CURRICULO_JSON


def carregar_base():
    if CURRICULO_JSON.exists():
        return json.loads(CURRICULO_JSON.read_text(encoding="utf-8"))
    return None