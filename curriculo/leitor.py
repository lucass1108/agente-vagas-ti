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
    return _parse_pdf_text(texto)


def _parse_pdf_text(texto):
    secoes = {"cabecalho": "", "resumo": "", "projetos": [], "competencias": [], "formacao": [],
              "experiencia": [], "destaques": [], "idiomas": []}
    linhas = texto.splitlines()
    atual = "cabecalho"
    for ln in linhas:
        s = ln.strip()
        if not s:
            continue
        up = s.upper()
        # Inline section headers (e.g., "Idiomas: Inglês intermediário (CNA)")
        inline_handled = False
        for key, target in (("IDIOMA", "idiomas"), ("OBJETIVO", None)):
            if up.startswith(key + ":") or up.startswith(key + " "):
                val = s.split(":", 1)[-1].strip() if ":" in s else s
                if target:
                    if val:
                        secoes[target].append(val)
                else:
                    secoes["cabecalho"] = (secoes["cabecalho"] + " " + s).strip()
                inline_handled = True
                break
        if inline_handled:
            continue
        if up in ("RESUMO", "RESUMO PROFISSIONAL", "PERFIL"):
            atual = "resumo"; continue
        if "COMPET" in up or "SKILL" in up or "TECNIC" in up:
            atual = "competencias"; continue
        if "PROJETO" in up:
            atual = "projetos"; continue
        if "EXPERI" in up or "PROFISSIONAL" in up:
            atual = "experiencia"; continue
        if "FORMA" in up or "EDUCA" in up:
            atual = "formacao"; continue
        if "CURSO" in up or "CERTIF" in up:
            atual = "destaques"; continue
        if "CONQUISTA" in up or "DESTAQUE" in up or "DIFERENCIAL" in up:
            atual = "destaques"; continue
        if "IDIOMA" in up:
            atual = "idiomas"; continue
        if up.startswith("OBJETIVO"):
            secoes["cabecalho"] = (secoes["cabecalho"] + " " + s).strip()
            continue
        # links no cabeçalho
        if "github.com" in s.lower() or "linkedin.com" in s.lower():
            secoes["cabecalho"] = (secoes["cabecalho"] + " " + s).strip()
            continue
        if atual == "cabecalho" and not secoes["cabecalho"]:
            secoes["cabecalho"] = s
        elif atual == "resumo":
            secoes["resumo"] += (" " + s)
        elif atual in ("projetos", "competencias", "formacao", "experiencia", "destaques", "idiomas"):
            secoes[atual].append(s)
    secoes["resumo"] = secoes["resumo"].strip()
    return secoes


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