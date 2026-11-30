import json, os, re
from pathlib import Path

BASE = Path(__file__).parent.parent
try:
    import db as _db
except Exception:
    _db = None


def _skills_curriculo(base):
    texto = " ".join(str(v) for v in base.values() if not isinstance(v, list)) + " " + " ".join(
        " ".join(x) if isinstance(x, list) else str(x) for x in base.values() if isinstance(x, list))
    low = texto.lower()
    skills = ["python", "sql", "flask", "mysql", "git", "html", "css", "linux", "redes", "docker",
              "javascript", "react", "node", "aws", "azure", "power bi", "excel", "java"]
    return [s for s in skills if s in low]


def _skills_vagas():
    try:
        if _db is None:
            return {}
        _db.init_db()
        import sqlite3
        c = sqlite3.connect(str(_db.DB_FILE))
        rows = c.execute("SELECT titulo, empresa FROM vagas").fetchall()
        c.close()
        contagem = {}
        skills = ["python", "sql", "flask", "mysql", "git", "html", "css", "linux", "redes", "docker",
                  "javascript", "react", "node", "aws", "azure", "power bi", "excel", "java", "suporte", "dados"]
        for (t, e) in rows:
            texto = f"{t} {e}".lower()
            for s in skills:
                if s in texto:
                    contagem[s] = contagem.get(s, 0) + 1
        return contagem
    except Exception:
        return {}


def sugestoes(base, vagas_json_path=None):
    res = []
    skills_cur = set(_skills_curriculo(base))
    skills_vagas = _skills_vagas()

    # Lacunas de skills
    total = sum(skills_vagas.values()) or 1
    for skill, count in sorted(skills_vagas.items(), key=lambda x: -x[1]):
        if skill not in skills_cur:
            pct = round(count / max(len(skills_vagas), 1) * 100)
            res.append({"prioridade": "alta", "sugestao": f"'{skill}' aparece em {pct}% das vagas e você não tem no currículo"})

    # Sugestões fixas
    res.append({"prioridade": "media", "sugestao": "Adicione métricas aos bullets (ex.: '5 tabelas', '3 rotas', 'SLA de 95%')"})
    res.append({"prioridade": "media", "sugestao": "Crie um README profissional no GitHub do FinanceTracker com screenshots"})
    res.append({"prioridade": "baixa", "sugestao": "Adicione certificação gratuita (DIO, Fundação Bradesco) de Python/SQL"})
    res.append({"prioridade": "baixa", "sugestao": "Atualize o LinkedIn com banner profissional e seção 'Sobre' com projetos"})

    # Ordena por prioridade
    ordem = {"alta": 0, "media": 1, "baixa": 2}
    res.sort(key=lambda x: ordem.get(x["prioridade"], 3))
    return res