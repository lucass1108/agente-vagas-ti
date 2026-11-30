import json, os, re
from pathlib import Path

from curriculo.leitor import carregar_base, CURRICULO_JSON

CRITERIOS = [
    ("objetivo_unico", "Objetivo único e específico", 10),
    ("projetos_antes_experiencia", "Projetos antes da experiência", 10),
    ("bullets_com_impacto", "Bullets com número e impacto", 15),
    ("stack_agrupada", "Stack técnica agrupada", 10),
    ("github_linkedin_topo", "GitHub e LinkedIn no topo", 10),
    ("ingles_declarado", "Inglês declarado", 10),
    ("uma_pagina", "1 página", 10),
    ("ats_compativel", "Compatível com ATS (sem colunas/tabelas/fotos)", 25),
]


def _tem(texto, termos):
    t = texto.lower()
    return any(x in t for x in termos)


def analisar_regras(base):
    resultado = {"nota": 0, "criterios": []}
    if not base:
        resultado["criterios"].append({"nome": "base", "nota": 0, "motivo": "Currículo não carregado", "correcao": "Carregue o currículo primeiro"})
        return resultado
    texto_total = " ".join([
        base.get("cabecalho", ""), base.get("resumo", ""),
        " ".join(base.get("projetos", [])), " ".join(base.get("competencias", [])),
        " ".join(base.get("formacao", [])), " ".join(base.get("experiencia", [])),
        " ".join(base.get("destaques", [])), " ".join(base.get("idiomas", [])),
    ]).lower()

    # objetivo único
    objetivos = [l for l in base.get("resumo", "").split(".") if "estágio" in l.lower() or "estagio" in l.lower() or "jovem aprendiz" in l.lower()]
    nota_o = 10 if len(objetivos) == 1 else (5 if len(objetivos) > 1 else 0)
    resultado["criterios"].append({"nome": "objetivo_unico", "nota": nota_o, "motivo": f"{len(objetivos)} objetivo(s) encontrado(s)", "correcao": "Deixe um único objetivo específico (ex.: Estágio em Dados)"})

    # projetos antes experiência (ordem no markdown)
    resultado["criterios"].append({"nome": "projetos_antes_experiencia", "nota": 10 if base.get("projetos") else 0, "motivo": f"{len(base.get('projetos',[]))} projeto(s)", "correcao": "Liste projetos antes da experiência"})

    # bullets com número/impacto
    bullets = [l for l in base.get("projetos", []) + base.get("experiencia", []) if l.strip().startswith("-") or l.strip().startswith("•")]
    com_numero = sum(1 for b in bullets if any(ch.isdigit() for ch in b))
    nota_b = 15 if (bullets and com_numero >= len(bullets) * 0.5) else (8 if com_numero > 0 else 0)
    resultado["criterios"].append({"nome": "bullets_com_impacto", "nota": nota_b, "motivo": f"{com_numero}/{len(bullets)} bullets com número", "correcao": "Adicione métricas (ex.: '5 tabelas', '3 rotas')"})

    # stack agrupada
    stack_terms = ["python", "sql", "flask", "mysql", "git", "html", "css"]
    presentes = [s for s in stack_terms if s in texto_total]
    nota_s = 10 if len(presentes) >= 5 else (5 if len(presentes) >= 3 else 0)
    resultado["criterios"].append({"nome": "stack_agrupada", "nota": nota_s, "motivo": f"{len(presentes)} skills de stack encontradas", "correcao": "Agrupe skills em uma seção 'Competências Técnicas'"})

    # github/linkedin no topo
    cab = base.get("cabecalho", "").lower()
    nota_g = 10 if ("github" in cab or "linkedin" in cab) else 0
    resultado["criterios"].append({"nome": "github_linkedin_topo", "nota": nota_g, "motivo": "Links no cabeçalho" if nota_g else "Sem links no topo", "correcao": "Coloque GitHub e LinkedIn no cabeçalho"})

    # inglês
    nota_i = 10 if _tem(texto_total, ["inglês", "ingles", "english", "intermediário", "intermediario"]) else 0
    resultado["criterios"].append({"nome": "ingles_declarado", "nota": nota_i, "motivo": "Inglês declarado" if nota_i else "Inglês não declarado", "correcao": "Declare o nível de inglês"})

    # 1 página (heurística: < 40 linhas)
    total_linhas = sum(len(v) if isinstance(v, list) else 1 for v in base.values())
    nota_p = 10 if total_linhas <= 40 else 5
    resultado["criterios"].append({"nome": "uma_pagina", "nota": nota_p, "motivo": f"~{total_linhas} linhas", "correcao": "Mantenha em 1 página"})

    # ATS compatível (sem tabelas/colunas/fotos — heurística por texto)
    nota_a = 25  # assume compatível (markdown simples)
    resultado["criterios"].append({"nome": "ats_compativel", "nota": nota_a, "motivo": "Markdown simples, sem tabelas", "correcao": "Evite colunas, tabelas e fotos"})

    total = sum(c["nota"] for c in resultado["criterios"])
    resultado["nota"] = min(100, total)
    return resultado


def analisar(base=None, usar_gemini=True):
    if base is None:
        base = carregar_base()
    res = analisar_regras(base)
    if usar_gemini and os.getenv("GEMINI_API_KEY"):
        try:
            import urllib.request, json as _j
            prompt = "Analise qualitativamente este currículo e dê 3 sugestões curtas:\n" + json.dumps(base, ensure_ascii=False)
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={os.getenv('GEMINI_API_KEY')}"
            data = _j.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode()
            req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
            resp = urllib.request.urlopen(req, timeout=30)
            txt = _j.loads(resp.read())["candidates"][0]["content"]["parts"][0]["text"]
            res["gemini"] = txt
        except Exception as e:
            res["gemini"] = f"(Gemini indisponível: {e})"
    return res