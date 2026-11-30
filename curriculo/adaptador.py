import re


def _keywords(texto):
    termos = ["python", "sql", "flask", "mysql", "git", "html", "css", "linux", "redes",
              "dados", "suporte", "backend", "frontend", "react", "docker", "aws", "excel"]
    low = texto.lower()
    return [t for t in termos if t in low]


def adaptar(curriculo, texto_vaga):
    kws = _keywords(texto_vaga)
    skills_cur = []
    for sec in curriculo.values():
        if isinstance(sec, list):
            for item in sec:
                skills_cur.extend([s for s in kws if s in str(item).lower()])
    compat_antes = len(set(skills_cur))
    # reordena competências: compatíveis primeiro
    comps = curriculo.get("competencias", [])
    compat = [c for c in comps if any(k in c.lower() for k in kws)]
    outros = [c for c in comps if c not in compat]
    novo = dict(curriculo)
    novo["competencias"] = compat + outros
    compat_depois = len(set(skills_cur) | set(kws))
    return {
        "curriculo": novo,
        "compatibilidade_antes": compat_antes,
        "compatibilidade_depois": compat_depois,
        "keywords": kws,
    }