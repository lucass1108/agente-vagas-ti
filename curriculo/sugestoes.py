TECH_LIST = ["python", "sql", "git", "docker", "linux", "api", "flask", "django", "javascript",
             "aws", "power bi", "excel", "react", "node", "mysql", "html", "css", "java"]


def _skills_curriculo(base):
    texto = " ".join(str(v) for v in base.values() if not isinstance(v, list)) + " " + " ".join(
        " ".join(x) if isinstance(x, list) else str(x) for x in base.values() if isinstance(x, list))
    low = texto.lower()
    return [s for s in TECH_LIST if s in low]


def _skills_vagas():
    try:
        import db as _db
        import sqlite3
        _db.init_db()
        c = sqlite3.connect(str(_db.DB_FILE))
        rows = c.execute("SELECT titulo, empresa FROM vagas").fetchall()
        c.close()
        contagem = {}
        for (t, e) in rows:
            texto = f"{t} {e}".lower()
            for s in TECH_LIST:
                if s in texto:
                    contagem[s] = contagem.get(s, 0) + 1
        return contagem, len(rows)
    except Exception:
        return {}, 0


def sugestoes(base, vagas_json_path=None):
    res = []
    skills_cur = set(_skills_curriculo(base))
    skills_vagas, total = _skills_vagas()

    # Lacunas de skills com %
    for skill, count in sorted(skills_vagas.items(), key=lambda x: -x[1]):
        if skill not in skills_cur:
            pct = round(count / max(total, 1) * 100)
            res.append({"prioridade": "alta", "sugestao": f"'{skill}' aparece em {pct}% das vagas e você não tem no currículo"})

    # Sugestões sem números fabricados
    res.append({"prioridade": "media", "sugestao": "Adicione métricas aos bullets: informe o número real; se não tiver, descreva a ação e o resultado sem percentual"})
    res.append({"prioridade": "media", "sugestao": "Crie um README profissional no GitHub do FinanceTracker com screenshots"})
    res.append({"prioridade": "baixa", "sugestao": "Adicione certificação gratuita (DIO, Fundação Bradesco) de Python/SQL"})
    res.append({"prioridade": "baixa", "sugestao": "Atualize o LinkedIn com banner profissional e seção 'Sobre' com projetos"})

    ordem = {"alta": 0, "media": 1, "baixa": 2}
    res.sort(key=lambda x: ordem.get(x["prioridade"], 3))
    return res