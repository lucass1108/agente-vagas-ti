#!/usr/bin/env python3
"""Análise inteligente (IA + regras) de vagas para o perfil do Lucas.

- Filtra/pontua deterministicamente (Estado de São Paulo, TI real, prioridade Estágio/JA).
- Se GEMINI_API_KEY estiver configurada, envia APENAS dados de vagas reais ao Gemini para
  selecionar e justificar — sem permitir vagas inventadas (valida IDs).
- Timeout de 20s, tratamento de erros, log em agente.log e fallback para regras.
"""
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path

BASE = Path(__file__).parent
LOG_FILE = BASE / "agente.log"

logger = logging.getLogger("ia_vagas")
logger.setLevel(logging.INFO)
if not any(getattr(h, "baseFilename", None) == str(LOG_FILE) for h in logger.handlers):
    try:
        _h = RotatingFileHandler(str(LOG_FILE), maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        _h.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        logger.addHandler(_h)
    except Exception:
        pass
logger.propagate = True

AVISO_IA = "Com IA, o texto (dados das vagas e seu perfil) é enviado ao Google."
GEMINI_MODEL_DEFAULT = "gemini-2.0-flash"
GEMINI_TIMEOUT = 20

PERFIL_PADRAO = {
    "objetivo": "Estágio ou Jovem Aprendiz em TI (desenvolvimento back-end Python, dados ou suporte), no Estado de São Paulo",
    "formacao": "Estudante de ADS (Análise e Desenvolvimento de Sistemas) — 2º semestre, UNIFECAF",
    "stack": ["Python", "SQL", "MySQL", "Flask", "Git", "GitHub", "HTML", "CSS", "Linux", "Windows", "Excel", "redes básicas"],
    "experiencia": "Backoffice/atendimento na Sercom (clientes Claro) desde jan/2026; projetos próprios FinanceTracker e BrutalFit no GitHub",
    "diferenciais": "Medalha de ouro CUCO/USP, medalhas OBMEP e OMASP, inglês intermediário (CNA)",
    "restricoes": [
        "Somente vagas no Estado de São Paulo (capital, região metropolitana ou interior de SP).",
        "Prioridade máxima para Estágio e Jovem Aprendiz em TI; Júnior/Auxiliar apenas como complemento.",
        "Não inventar vagas, empresas, links, salários, números ou requisitos que não estejam nos dados fornecidos.",
    ],
}


def _va():
    import vagas_agent
    return vagas_agent


def _normaliza_chaves(v):
    """Aceita tanto dict do vagas_agent (titulo/url/descricao) quanto do Streamlit (title/link/description)."""
    vc = dict(v)
    vc["titulo"] = vc.get("titulo") or vc.get("title") or ""
    vc["descricao"] = vc.get("descricao") or vc.get("description") or ""
    vc["url"] = vc.get("url") or vc.get("link") or ""
    vc["fonte"] = vc.get("fonte") or vc.get("source") or ""
    return vc


def preparar_candidatas(vagas, limite=30):
    va = _va()
    cand = []
    vistos = set()
    for v in vagas:
        vc = _normaliza_chaves(v)
        if "score" not in vc or "sp_ok" not in vc or "ti_ok" not in vc:
            vc = va.calcula_score(vc)
        if not vc.get("sp_ok") or not vc.get("ti_ok") or vc.get("score", 0) < va.SCORE_MIN:
            continue
        url = vc.get("url") or vc.get("link") or ""
        chave = url.split("?")[0].rstrip("/") or (vc.get("titulo"), vc.get("empresa"))
        if chave in vistos:
            continue
        vistos.add(chave)
        cand.append(vc)
    cand = va.ordenar_vagas(cand)
    return cand[:limite]


def _explicacao_regras(v):
    """Gera explicação honesta baseada só nos campos reais da vaga."""
    va = _va()
    motivos = []
    label, prio = va.nivel_info(v)
    if prio == 0:
        motivos.append("é estágio, sua prioridade")
    elif prio == 1:
        motivos.append("é jovem aprendiz, compatível com seu momento")
    elif prio == 2:
        motivos.append(f"nível {label.lower()}")

    stack_lucas = ["python", "sql", "mysql", "flask", "html", "css", "git", "linux", "excel", "windows", "dados"]
    texto = va.norm(v.get("titulo", "") + " " + v.get("descricao", ""))
    hits = [s for s in stack_lucas if re.search(va._pat(s), texto)]
    if hits:
        motivos.append("usa tecnologias do seu perfil (" + ", ".join(hits[:4]) + ")")

    cidade = v.get("cidade") or "Estado de São Paulo"
    modal = v.get("modalidade") or va.modalidade_info(v)
    local_txt = f"fica em {cidade}"
    if modal and modal != "Não informado":
        local_txt += f" ({modal.lower()})"
    motivos.append(local_txt)

    atencao = []
    if modal in (None, "Não informado", "Presencial"):
        atencao.append("confirmar se há opção híbrida/remota e o endereço exato")
    desc_n = va.norm(v.get("descricao", ""))
    for tec in ["java", "c#", "dotnet", ".net", "aws", "azure", "docker", "kubernetes", "node", "react"]:
        if re.search(va._pat(tec), desc_n) and tec not in hits:
            atencao.append(f"menciona '{tec}' (não está entre suas skills principais — vale destacar vontade de aprender)")
            break
    if re.search(r"\b[2-9]\s*anos\b", desc_n):
        atencao.append("descrição menciona exigência de anos de experiência — verifique se é para estagiário")

    return ("; ".join(motivos))[:350], "; ".join(atencao)[:250]


def analisar_por_regras(vagas, top_n=10):
    cand = preparar_candidatas(vagas, limite=max(top_n, 10))
    destaques = []
    for v in cand[:top_n]:
        item = dict(v)
        pq, at = _explicacao_regras(v)
        item["motivo_ia"] = pq
        item["atencao_ia"] = at
        destaques.append(item)
    n_est = sum(1 for v in cand if va_nivel_prio(v) == 0)
    n_ja = sum(1 for v in cand if va_nivel_prio(v) == 1)
    if cand:
        resumo = (f"Selecionei {len(destaques)} vagas de TI no Estado de São Paulo do seu perfil "
                  f"(entre as candidatas, {n_est} são estágio e {n_ja} jovem aprendiz). "
                  "Priorizei estágio/jovem aprendiz, compatibilidade com Python/SQL/MySQL e localização em SP.")
    else:
        resumo = "Nenhuma vaga de TI no Estado de São Paulo passou pelos filtros nesta execução."
    return {
        "fonte": "regras",
        "aviso": AVISO_IA,
        "analise_geral": resumo,
        "destaques": destaques,
    }


def va_nivel_prio(v):
    return _va().nivel_info(v)[1]


def _prompt_gemini(cand, perfil):
    lista = []
    for idx, v in enumerate(cand, 1):
        desc = re.sub(r"\s+", " ", (v.get("descricao") or ""))[:320]
        lista.append({
            "id": idx,
            "titulo": v.get("titulo", ""),
            "empresa": v.get("empresa", ""),
            "cidade": v.get("cidade", ""),
            "modalidade": v.get("modalidade") or _va().modalidade_info(v),
            "nivel": _va().nivel_info(v)[0],
            "score_base": v.get("score", 0),
            "trecho_descricao": desc,
        })
    perfil_json = json.dumps(perfil, ensure_ascii=False)
    vagas_json = json.dumps(lista, ensure_ascii=False)
    return f"""Você é um selecionador técnico de vagas de TI para o Lucas.
Analise SOMENTE a lista JSON de vagas reais abaixo. NUNCA invente vagas, IDs, empresas, links, salários ou métricas.

PERFIL DO CANDIDATO (JSON):
{perfil_json}

REGRAS OBRIGATÓRIAS:
1. Use somente vagas da lista, referenciadas pelo campo "id" (inteiro).
2. Todas já são do Estado de São Paulo. Priorize Estágio e Jovem Aprendiz em TI.
3. Escolha até 10 vagas mais compatíveis com o perfil (Python, SQL, MySQL, Flask, suporte/dados, 2º semestre ADS).
4. Em "por_que_combina", explique em 1 frase curta e concreta por que combina com o Lucas (cite skills/nível reais da vaga).
5. Em "atencao", aponte em 1 frase curta um ponto a confirmar (ex.: modalidade, tecnologia pedida diferente do perfil). Se nada, use "".
6. Responda APENAS JSON válido neste formato exato:
{{"analise_geral": "2 frases resumindo as oportunidades para o Lucas em SP", "destaques": [{{"id": 1, "por_que_combina": "...", "atencao": ""}}]}}

VAGAS (JSON):
{vagas_json}
"""


def _extrair_json(texto):
    if not texto:
        raise ValueError("resposta vazia do Gemini")
    t = texto.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        ini, fim = t.find("{"), t.rfind("}")
        if ini >= 0 and fim > ini:
            return json.loads(t[ini:fim + 1])
        raise


def chamar_gemini(prompt, api_key, timeout=GEMINI_TIMEOUT, model=None, tentativas=2):
    model = model or os.getenv("GEMINI_MODEL") or GEMINI_MODEL_DEFAULT
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 2048,
            "responseMimeType": "application/json",
        },
    }).encode("utf-8")
    last_err = None
    for i in range(max(1, tentativas)):
        try:
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            result = json.loads(raw.decode("utf-8"))
            parts = result.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            textos = [p.get("text", "") for p in parts if isinstance(p, dict)]
            return "\n".join(t for t in textos if t)
        except Exception as e:
            last_err = e
            logger.warning(f"Gemini falhou (tentativa {i + 1}/{tentativas}): {type(e).__name__}: {e}")
            if i < tentativas - 1:
                time.sleep(1)
    raise RuntimeError(f"Gemini indisponível: {last_err}")


def analisar_com_gemini(vagas, perfil=None, api_key=None, timeout=GEMINI_TIMEOUT, top_n=10):
    cand = preparar_candidatas(vagas, limite=30)
    if not cand:
        return analisar_por_regras(vagas, top_n=top_n)
    api_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")
    perfil = perfil or PERFIL_PADRAO
    prompt = _prompt_gemini(cand, perfil)
    texto = chamar_gemini(prompt, api_key=api_key, timeout=timeout)
    data = _extrair_json(texto)

    destaques_raw = data.get("destaques", [])
    if not isinstance(destaques_raw, list):
        raise ValueError("Gemini retornou 'destaques' inválido")

    mapa = {i: v for i, v in enumerate(cand, 1)}
    destaques, vistos = [], set()
    for item in destaques_raw:
        if not isinstance(item, dict):
            continue
        try:
            vid = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        # elimina alucinação: só aceita IDs que existem na lista enviada
        if vid not in mapa or vid in vistos:
            logger.warning(f"Ignorado item do Gemini com ID inválido/duplicado: {item.get('id')}")
            continue
        vistos.add(vid)
        v = dict(mapa[vid])
        pq, at_padrao = _explicacao_regras(v)
        motivo = str(item.get("por_que_combina") or "").strip() or pq
        atencao = str(item.get("atencao") or "").strip() or at_padrao
        v["motivo_ia"] = motivo[:350]
        v["atencao_ia"] = atencao[:250]
        destaques.append(v)

    if not destaques:
        raise ValueError("Gemini não retornou nenhum ID válido da lista")

    return {
        "fonte": "gemini",
        "aviso": AVISO_IA,
        "analise_geral": str(data.get("analise_geral") or "").strip()[:600],
        "destaques": destaques[:top_n],
    }


def analisar_com_ia(vagas, usar_gemini=True, api_key=None, timeout=GEMINI_TIMEOUT, top_n=10, perfil=None):
    """Ponto único de entrada: tenta Gemini (se houver chave) e cai para regras sem quebrar."""
    key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")
    base = analisar_por_regras(vagas, top_n=top_n)
    if not usar_gemini:
        return base
    if not key:
        base["mensagem_status"] = "GEMINI_API_KEY não configurada — análise feita por regras (sem envio ao Google)."
        return base
    try:
        res = analisar_com_gemini(vagas, perfil=perfil, api_key=key, timeout=timeout, top_n=top_n)
        logger.info(f"Gemini analisou {len(res['destaques'])} destaques de vagas em SP")
        return res
    except Exception as e:
        logger.error(f"Fallback para regras após falha do Gemini: {type(e).__name__}: {e}")
        base["mensagem_status"] = f"Gemini indisponível ({type(e).__name__}) — usando análise por regras."
        base["erro_ia"] = str(e)[:300]
        return base
