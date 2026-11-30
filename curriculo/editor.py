import json, os, difflib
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
        resp = urllib.request.urlopen(req, timeout=30)
        txt = json.loads(resp.read())["candidates"][0]["content"]["parts"][0]["text"]
        # extrai JSON
        start = txt.find("{")
        end = txt.rfind("}") + 1
        return json.loads(txt[start:end])
    except Exception as e:
        print(f"[aviso] Gemini indisponivel: {e}")
        return None


def _regras(curriculo, instrucao):
    c = json.loads(json.dumps(curriculo))
    low = instrucao.lower()
    # trocar objetivo
    if "objetivo" in low and ("troque" in low or "mude" in low or "altere" in low):
        # pede o novo objetivo se não estiver na instrução
        if ":" in instrucao:
            novo = instrucao.split(":", 1)[1].strip()
            if c.get("resumo"):
                c["resumo"] = novo + ". " + c["resumo"]
        return c
    # resumo mais curto
    if "resumo" in low and ("curto" in low or "curt" in low or "reduz" in low):
        if c.get("resumo"):
            frases = [f for f in c["resumo"].split(".") if f.strip()]
            c["resumo"] = ". ".join(frases[:2]).strip()
            if c["resumo"] and not c["resumo"].endswith("."):
                c["resumo"] += "."
        return c
    # projetos antes da experiência: reordena chaves (cosmético, mantém dados)
    if "projetos antes" in low or "projetos antes da experi" in low:
        ordem = ["cabecalho", "resumo", "projetos", "competencias", "formacao", "experiencia", "destaques", "idiomas"]
        novo = {k: c.get(k, c.get(k.replace("ç", "c"), "")) for k in ordem if k in c}
        for k, v in c.items():
            if k not in novo:
                novo[k] = v
        return novo
    # reescrever bullets do sercom
    if "sercom" in low or "sercom/claro" in low:
        for i, e in enumerate(c.get("experiencia", [])):
            if "sercom" in e.lower() or "claro" in e.lower():
                c["experiencia"][i] = e + " (impacto: atendimento de solicitações e cumprimento de SLA)"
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