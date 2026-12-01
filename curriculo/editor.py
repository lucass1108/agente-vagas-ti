import json, os, difflib, logging
from pathlib import Path

BASE = Path(__file__).parent.parent
from curriculo.versoes import nova_versao


def _diff(antes, depois):
    a = json.dumps(antes, ensure_ascii=False, indent=2).splitlines()
    b = json.dumps(depois, ensure_ascii=False, indent=2).splitlines()
    return "\n".join(difflib.unified_diff(a, b, lineterm="", fromfile="antes", tofile="depois"))


def _gemini_edit(curriculo, instrucao):
    key = os.getenv("GEMINI_API_KEY", "")
    if not key:
        return None
    try:
        import urllib.request
        prompt = (
            "Voce e um editor de curriculo. Aplique a instrucao abaixo ao JSON do curriculo "
            "e retorne APENAS o JSON resultante, sem texto extra. Nao invente dados.\n"
            f"INSTRUCAO: {instrucao}\n"
            f"CURRICULO JSON: {json.dumps(curriculo, ensure_ascii=False)}"
        )
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={key}"
        data = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode()
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
        resp = urllib.request.urlopen(req, timeout=20)
        txt = json.loads(resp.read())["candidates"][0]["content"]["parts"][0]["text"]
        # extrai JSON
        start = txt.find("{")
        end = txt.rfind("}") + 1
        return json.loads(txt[start:end])
    except Exception as e:
        print(f"[aviso] Gemini indisponivel: {e}")
        return None


def _load_respostas():
    p = BASE / "dados" / "curriculo" / "respostas.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _regras(curriculo, instrucao):
    c = json.loads(json.dumps(curriculo))
    low = instrucao.lower()
    resp = _load_respostas()
    # trocar objetivo
    if "objetivo" in low:
        # extrai objetivo da instrução ou usa padrão
        if "estágio" in low or "estagio" in low or "jovem aprendiz" in low:
            # pega a parte após "para" se houver
            if " para " in low:
                idx = low.find(" para ") + 6
                novo_obj = instrucao[idx:].strip().rstrip(".")
            else:
                novo_obj = "Estágio/Jovem Aprendiz em Desenvolvimento Back-end (Python)"
            if c.get("resumo"):
                # mantém o resumo mas garante objetivo no cabeçalho não existe; salva no resumo
                c["resumo"] = novo_obj + ". " + c["resumo"] if novo_obj.lower() not in c["resumo"].lower() else c["resumo"]
        return c
    # resumo mais curto
    if "resumo" in low and ("curto" in low or "curt" in low or "reduz" in low):
        if c.get("resumo"):
            frases = [f for f in c["resumo"].split(".") if f.strip()]
            c["resumo"] = ". ".join(frases[:2]).strip()
            if c["resumo"] and not c["resumo"].endswith("."):
                c["resumo"] += "."
        return c
    # projetos antes da experiência
    if "projetos antes" in low:
        ordem = ["cabecalho", "resumo", "projetos", "competencias", "formacao", "experiencia", "destaques", "idiomas"]
        novo = {k: c.get(k) for k in ordem if k in c}
        for k, v in c.items():
            if k not in novo:
                novo[k] = v
        return novo
    # reescrever bullets do financetracker
    if "financetracker" in low:
        ft = resp.get("financetracker", "")
        for i, p in enumerate(c.get("projetos", [])):
            if "financetracker" in p.lower():
                c["projetos"][i] = f"FinanceTracker — {ft}" if ft and ft != "não sei" else p
        return c
    # reescrever bullets do brutalfit
    if "brutalfit" in low:
        bf = resp.get("brutalfit", "")
        for i, p in enumerate(c.get("projetos", [])):
            if "brutalfit" in p.lower():
                c["projetos"][i] = f"BrutalFit Expo — {bf}" if bf and bf != "não sei" else p
        return c
    # reescrever bullets do sercom
    if "sercom" in low or "sercom/claro" in low:
        sc = resp.get("sercom", "")
        for i, e in enumerate(c.get("experiencia", [])):
            if "sercom" in e.lower() or "claro" in e.lower():
                c["experiencia"][i] = f"Agente de Relacionamento I (Backoffice) — Sercom Contact Center (clientes Claro): {sc}" if sc and sc != "não sei" else e
        return c
    return c


def editar(curriculo, instrucao):
    if os.getenv("GEMINI_API_KEY"):
        print("[INFO] Usando Gemini (texto enviado ao Google).")
    novo = _gemini_edit(curriculo, instrucao)
    if novo is None:
        novo = _regras(curriculo, instrucao)
    proposta = {"antes": curriculo, "depois": novo, "instrucao": instrucao, "diff": _diff(curriculo, novo)}
    return proposta


def mostrar_diff(proposta):
    print("\n===== DIFF =====")
    print(proposta["diff"] or "(sem alterações)")
    print("===============\n")


def confirmar(proposta):
    resp = input("Confirmar alteração? (s/n): ").strip().lower()
    if resp == "s":
        proposta["confirmado"] = True
        nova_versao(proposta["depois"], proposta["instrucao"])
        from curriculo.leitor import salvar_base
        salvar_base(proposta["depois"])
        print("✅ Alteração salva e versão registrada.")
        return True
    print("⏸️ Alteração descartada.")
    return False