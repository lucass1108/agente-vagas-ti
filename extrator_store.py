"""Persistência, deduplicação e exportação do Extrator de Vagas (melhoria #1).

Este módulo só grava candidatura DEPOIS da confirmação explícita do usuário no gate
(`salvar_candidatura_confirmada`). Nunca envia e-mail, nunca chama `marcar_enviadas`
e nunca faz rede externa / LLM.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

import db
import vagas_agent
from extrator_vagas import chave_dedup, hash_vaga_extraida

logger = logging.getLogger("extrator_store")

HISTORICO_FILE = Path(__file__).parent / "dados" / "extrator_historico.json"

_CHAVES_SPEC = (
    "empresa", "cargo", "stack", "senioridade", "modalidade",
    "salario", "local", "requisitos", "ats_keywords", "url",
)
_LISTAS_SPEC = ("stack", "requisitos", "ats_keywords")

_SKILLS_LUCAS = (
    "python", "sql", "mysql", "flask", "git", "excel",
    "html", "css", "linux", "redes",
)
_CIDADES_SP = (
    "sao paulo", "campinas", "santos", "sao jose dos campos", "sao jose",
    "ribeirao preto", "sorocaba", "guarulhos", "osasco", "santo andre",
    "sao bernardo do campo", "jundiai", "piracicaba", "bauru", "marilia",
    "presidente prudente", "araraquara", "franca", "taubate", "cotia",
    "barueri", "diadema", "carapicuiba", "maua", "suzano", "mogi das cruzes",
    "americana", "limeira", "indaiatuba", "itapevi", "jacarei", "atibaia",
    "braganca paulista", "sao carlos", "sao vicente", "praia grande",
)


def _hist_path() -> Path:
    """Lê o global do módulo em tempo de chamada (compatível com monkeypatch)."""
    return Path(HISTORICO_FILE)


def _norm(txt: Any) -> str:
    """NFKD sem acento, lowercase, não-alfanumérico vira espaço, espaços colapsados."""
    s = unicodedata.normalize("NFKD", str(txt or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _str(valor: Any) -> str:
    return str(valor or "").strip()


def _limpar_lista(valor: Any) -> list[str]:
    """Normaliza uma lista de strings (remove vazias, duplicatas e espaços)."""
    if valor is None:
        return []
    if isinstance(valor, str):
        itens = re.split(r"[|,\n;]+", valor)
    elif isinstance(valor, (list, tuple, set)):
        itens = list(valor)
    else:
        itens = [valor]
    saida: list[str] = []
    vistos: set[str] = set()
    for item in itens:
        s = _str(item)
        if s and s not in vistos:
            vistos.add(s)
            saida.append(s)
    return saida


def _resumo_notas(dados: dict, notas: str = "") -> str:
    """Resumo curto para as notas da candidatura (nunca texto bruto gigante)."""
    partes: list[str] = []
    nota = _str(notas)
    if nota:
        partes.append(nota[:240] + ("..." if len(nota) > 240 else ""))
    for campo in ("senioridade", "modalidade", "salario", "local"):
        v = _str(dados.get(campo))
        if v:
            partes.append(v[:80] + ("..." if len(v) > 80 else ""))
    stack = _limpar_lista(dados.get("stack"))[:8]
    if stack:
        partes.append("Stack: " + ", ".join(stack))
    return " | ".join(partes)


def score_estimado(dados: dict) -> int:
    """Heurística local determinística de aderência ao perfil do Lucas (0..100)."""
    d = dados or {}
    valor = 40.0

    senioridade = _norm(d.get("senioridade"))
    bonificacao_senioridade = {
        "estagio": 30,
        "jovem aprendiz": 28,
        "trainee": 18,
        "junior": 12,
        "pleno": 0,
        "senior": -10,
    }
    valor += bonificacao_senioridade.get(senioridade, 0)

    texto_stack = _norm(" ".join([
        " ".join(_limpar_lista(d.get("stack"))),
        _str(d.get("cargo")),
    ]))
    presentes = sum(
        1 for skill in _SKILLS_LUCAS
        if re.search(rf"(?<![a-z]){re.escape(skill)}(?![a-z])", texto_stack)
    )
    valor += min(20, 2 * presentes)

    local = _norm(d.get("local"))
    if (
        re.search(r"\bsp\b", local)
        or "remoto" in local
        or any(re.search(rf"(?<![a-z]){re.escape(cidade)}(?![a-z])", local) for cidade in _CIDADES_SP)
    ):
        valor += 5

    return max(0, min(100, int(valor)))


def listar_historico() -> list[dict]:
    """Lê o histórico em UTF-8; arquivo ausente ou corrompido devolve [] sem tocar o disco."""
    caminho = _hist_path()
    if not caminho.exists():
        return []
    try:
        bruto = json.loads(caminho.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning("Histórico do extrator ilegível (%s): %s", caminho, e)
        return []
    if isinstance(bruto, list):
        return [r for r in bruto if isinstance(r, dict)]
    if isinstance(bruto, dict) and isinstance(bruto.get("registros"), list):
        return [r for r in bruto["registros"] if isinstance(r, dict)]
    logger.warning("Formato inesperado no histórico do extrator (%s)", caminho)
    return []


def _gravar_historico(registros: list[dict]) -> None:
    """Gravação atômica:arquivo .tmp + os.replace."""
    caminho = _hist_path()
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_suffix(caminho.suffix + ".tmp")
    tmp.write_text(
        json.dumps({"versao": 1, "registros": registros}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(tmp, caminho)


def _dedup(h: str, dados: dict, empresa: str, cargo: str, u_canon: str) -> str:
    """Devolve o motivo da duplicata, ou '' se a vaga for nova."""
    historico = listar_historico()
    chave_atual = chave_dedup(dados)

    for r in historico:
        if r.get("hash") == h or (chave_atual and chave_dedup(r.get("dados") or {}) == chave_atual):
            return "mesma vaga (empresa+cargo+local) já salva anteriormente"

    if u_canon:
        for r in historico:
            r_canon = _str(r.get("url_canon")) or db.url_canonica(_str((r.get("dados") or {}).get("url")))
            if r_canon == u_canon:
                return "mesma URL (normalizada) já salva anteriormente"

    try:
        apps = vagas_agent.load_applications()
    except Exception as e:
        logger.warning("Não foi possível ler candidaturas para dedup: %s", e)
        apps = []

    e_norm = _norm(empresa)
    c_norm = _norm(cargo)
    for a in apps:
        if not isinstance(a, dict):
            continue
        if u_canon and db.url_canonica(_str(a.get("link"))) == u_canon:
            return "essa URL já está nas suas candidaturas"

    for a in apps:
        if not isinstance(a, dict):
            continue
        if e_norm and c_norm and _norm(a.get("empresa")) == e_norm and _norm(a.get("vaga")) == c_norm:
            return "essa empresa+cargo já está nas suas candidaturas"

    return ""


def salvar_candidatura_confirmada(dados: dict, status: str = "candidatado", notas: str = "") -> dict:
    """Único ponto de gravação de candidatura — chamar SOMENTE após confirmação no gate."""
    d = dados or {}
    empresa = _str(d.get("empresa"))
    cargo = _str(d.get("cargo"))
    url = _str(d.get("url"))
    h = hash_vaga_extraida(d)

    if not empresa or not cargo:
        return {
            "salvo": False, "duplicada": False, "hash": h,
            "erro": "Empresa e cargo são obrigatórios para salvar a candidatura.",
        }
    if status not in vagas_agent.APPLICATION_STATUSES:
        return {"salvo": False, "duplicada": False, "hash": h, "erro": f"Status inválido: {status}."}

    u_canon = db.url_canonica(url)
    motivo = _dedup(h, d, empresa, cargo, u_canon)
    if motivo:
        return {"salvo": False, "duplicada": True, "hash": h, "motivo": motivo}

    notas_montadas = _resumo_notas(d, notas)
    sc = score_estimado(d)

    try:
        vagas_agent.track_application(
            title=cargo, status=status, notes=notas_montadas,
            link=url, score=sc, empresa=empresa,
        )
    except Exception as e:
        logger.error("Falha ao gravar candidatura: %s", e)
        return {
            "salvo": False, "duplicada": False, "hash": h,
            "erro": f"Falha ao gravar candidatura: {type(e).__name__}",
        }

    dados_limpos = {
        "empresa": empresa,
        "cargo": cargo,
        "stack": _limpar_lista(d.get("stack")),
        "senioridade": _str(d.get("senioridade")),
        "modalidade": _str(d.get("modalidade")),
        "salario": _str(d.get("salario")),
        "local": _str(d.get("local")),
        "requisitos": _limpar_lista(d.get("requisitos")),
        "ats_keywords": _limpar_lista(d.get("ats_keywords")),
        "url": url,
    }
    registro = {
        "hash": h,
        "url_canon": u_canon,
        "dados": dados_limpos,
        "status": status,
        "notas": notas or "",
        "score": sc,
        "salvo_em": datetime.now().isoformat(timespec="seconds"),
    }

    avisos: list[str] = []
    try:
        _gravar_historico(listar_historico() + [registro])
    except OSError as e:
        logger.error("Falha ao gravar histórico do extrator: %s", e)
        avisos.append("candidatura salva, mas histórico do extrator não pôde ser gravado")

    try:
        db.upsert_vaga({
            "titulo": cargo,
            "empresa": empresa,
            "url": url,
            "cidade": _str(d.get("local")),
            "score": sc,
            "fonte": "extrator-manual",
        })
    except Exception as e:
        logger.warning("Best-effort: falha ao registrar vaga no banco do bot: %s", e)
        avisos.append("vaga não pôde ser registrada no banco do bot (candidatura salva)")

    resultado = {"salvo": True, "duplicada": False, "hash": h, "registro": registro}
    if avisos:
        resultado["aviso"] = " ".join(avisos)
    return resultado


def exportar_json(registros: list | None = None) -> str:
    """Serializa os registros (ou o histórico completo) em JSON UTF-8 indentado."""
    regs = listar_historico() if registros is None else registros
    return json.dumps(regs, ensure_ascii=False, indent=2)


def exportar_csv(registros: list | None = None) -> str:
    """CSV ';'-delimitado (Excel PT-BR), com cabeçalho fixo mesmo para lista vazia."""
    regs = listar_historico() if registros is None else registros
    colunas = [
        "data_salvamento", "empresa", "cargo", "senioridade", "modalidade",
        "salario", "local", "url", "stack", "requisitos", "ats_keywords",
        "status", "score", "hash",
    ]
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow(colunas)
    for r in regs:
        d = (r or {}).get("dados") or {}
        writer.writerow([
            _str((r or {}).get("salvo_em")),
            _str(d.get("empresa")),
            _str(d.get("cargo")),
            _str(d.get("senioridade")),
            _str(d.get("modalidade")),
            _str(d.get("salario")),
            _str(d.get("local")),
            _str(d.get("url")),
            " | ".join(_limpar_lista(d.get("stack"))),
            " | ".join(_limpar_lista(d.get("requisitos"))),
            " | ".join(_limpar_lista(d.get("ats_keywords"))),
            _str((r or {}).get("status")),
            _str((r or {}).get("score")),
            _str((r or {}).get("hash")),
        ])
    return buf.getvalue()
