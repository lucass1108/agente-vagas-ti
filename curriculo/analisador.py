import json, os, re, logging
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


def _trecho(base, chave, n=80):
    val = base.get(chave, "")
    if isinstance(val, list):
        return "; ".join(val)[:n]
    return str(val)[:n]


def analisar_regras(base):
    resultado = {"nota": 0, "criterios": []}
    if not base:
        resultado["criterios"].append({"nome": "base", "nota": 0, "motivo": "Currículo não carregado", "correcao": "Carregue o currículo primeiro", "evidencia": ""})
        return resultado
    texto_total = " ".join([
        base.get("cabecalho", ""), base.get("resumo", ""),
        " ".join(base.get("projetos", [])), " ".join(base.get("competencias", [])),
        " ".join(base.get("formacao", [])), " ".join(base.get("experiencia", [])),
        " ".join(base.get("destaques", [])), " ".join(base.get("idiomas", [])),
    ]).lower()

    # objetivo único
    resumo = base.get("resumo", "")
    objetivos = [l for l in [resumo] if "estágio" in l.lower() or "estagio" in l.lower() or "jovem aprendiz" in l.lower()]
    if not objetivos and "objetivo" in base.get("cabecalho", "").lower():
        objetivos = [base.get("cabecalho", "")]
    nota_o = 10 if len(objetivos) == 1 else (5 if len(objetivos) > 1 else 0)
    resultado["criterios"].append({"nome": "objetivo_unico", "nota": nota_o, "motivo": f"{len(objetivos)} objetivo(s) encontrado(s)", "correcao": "Deixe um único objetivo específico (ex.: Estágio em Dados)", "evidencia": base.get("cabecalho", "")[:80]})

    # projetos antes experiência
    tem_projetos = bool(base.get("projetos"))
    nota_p = 10 if tem_projetos else 0
    resultado["criterios"].append({"nome": "projetos_antes_experiencia", "nota": nota_p, "motivo": f"{len(base.get('projetos',[]))} item(s) na seção Projetos", "correcao": "Liste projetos antes da experiência", "evidencia": "; ".join(base.get("projetos", []))[:80]})

    # bullets com número/impacto
    bullets = [l for l in base.get("projetos", []) + base.get("experiencia", []) if l.strip().startswith(("•", "-", "*")) or " - " in l]
    com_numero = sum(1 for b in bullets if any(ch.isdigit() for ch in b))
    # parcial se verbo de ação sem número
    verbos = ["desenvolv", "criei", "implement", "reduz", "aument", "gerenc", "atend"]
    com_verbo = sum(1 for b in bullets if any(v in b.lower() for v in verbos))
    if bullets and com_numero >= max(1, len(bullets) // 2):
        nota_b = 15
    elif com_numero > 0 or com_verbo > 0:
        nota_b = 8
    else:
        nota_b = 0
    resultado["criterios"].append({"nome": "bullets_com_impacto", "nota": nota_b, "motivo": f"{com_numero}/{len(bullets)} bullets com número", "correcao": "Adicione métricas (ex.: '5 tabelas', '3 rotas') ou verbo+resultado", "evidencia": (bullets[0] if bullets else "")[:80]})

    # stack agrupada
    stack_terms = ["python", "sql", "flask", "mysql", "git", "html", "css", "linux"]
    presentes = [s for s in stack_terms if s in texto_total]
    nota_s = 10 if len(presentes) >= 5 else (5 if len(presentes) >= 3 else 0)
    resultado["criterios"].append({"nome": "stack_agrupada", "nota": nota_s, "motivo": f"{len(presentes)} skills de stack encontradas", "correcao": "Agrupe skills em uma seção 'Competências Técnicas'", "evidencia": ", ".join(presentes)})

    # github/linkedin no topo (10 se nas 3 primeiras linhas, 5 se em outro lugar, 0 se ausente)
    all_lines = []
    for v in base.values():
        if isinstance(v, list):
            all_lines.extend(v)
        else:
            all_lines.append(str(v))
    cab_text = " ".join(all_lines[:3]).lower()
    full_text = " ".join(all_lines).lower()
    if "github" in cab_text or "linkedin" in cab_text:
        nota_g = 10
    elif "github" in full_text or "linkedin" in full_text:
        nota_g = 5
    else:
        nota_g = 0
    evid_g = ""
    for ln in all_lines:
        if "github" in ln.lower() or "linkedin" in ln.lower():
            evid_g = ln[:80]
            break
    resultado["criterios"].append({"nome": "github_linkedin_topo", "nota": nota_g, "motivo": "Links no cabeçalho" if nota_g == 10 else ("Links em outra seção" if nota_g == 5 else "Sem links"), "correcao": "Coloque GitHub e LinkedIn no cabeçalho", "evidencia": evid_g})

    # inglês em qualquer seção
    nota_i = 10 if _tem(texto_total, ["inglês", "ingles", "english", "intermediário", "intermediario"]) else 0
    evid_i = ""
    for ln in all_lines:
        if any(x in ln.lower() for x in ["inglês", "ingles", "english", "intermediário", "intermediario"]):
            evid_i = ln[:80]
            break
    resultado["criterios"].append({"nome": "ingles_declarado", "nota": nota_i, "motivo": "Inglês declarado" if nota_i else "Inglês não declarado", "correcao": "Declare o nível de inglês", "evidencia": evid_i})

    # 1 página
    total_linhas = sum(len(v) if isinstance(v, list) else 1 for v in base.values())
    nota_p = 10 if total_linhas <= 40 else 5
    resultado["criterios"].append({"nome": "uma_pagina", "nota": nota_p, "motivo": f"~{total_linhas} linhas", "correcao": "Mantenha em 1 página", "evidencia": ""})

    # ATS compatível
    nota_a = 25
    resultado["criterios"].append({"nome": "ats_compativel", "nota": nota_a, "motivo": "Markdown simples, sem tabelas", "correcao": "Evite colunas, tabelas e fotos", "evidencia": ""})

    total = sum(c["nota"] for c in resultado["criterios"])
    # teto 75 se não tem objetivo
    if nota_o == 0:
        total = min(total, 75)
    resultado["nota"] = min(100, total)
    return resultado


def analisar(base=None, usar_gemini=True):
    if base is None:
        base = carregar_base()
    res = analisar_regras(base)
    if usar_gemini and os.getenv("GEMINI_API_KEY"):
        try:
            import urllib.request
            prompt = "Analise qualitativamente este currículo e dê 3 sugestões curtas:\n" + json.dumps(base, ensure_ascii=False)
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={os.getenv('GEMINI_API_KEY')}"
            data = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode()
            req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
            resp = urllib.request.urlopen(req, timeout=20)
            txt = json.loads(resp.read())["candidates"][0]["content"]["parts"][0]["text"]
            res["gemini"] = txt
        except Exception as e:
            res["gemini"] = f"(Gemini indisponível: {e})"
    return res