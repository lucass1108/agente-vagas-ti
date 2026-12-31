"""Radar de Candidaturas — funil completo, retornos por e-mail (read-only), importação via ponte e alertas.

Etapa 1 do Plano Copiloto de Carreira (Lucas, 31/12/2026):
- acompanhar candidaturas (17 Gupy + Programa de Estágio Claro 2027), registrar etapa/prazo/retorno e
  alertar teste, entrevista ou prazo apertando — sem duplicidade, sem e-mail real em testes e sem senhas novas.

Arquitetura e segurança:
- **stdlib apenas** (`db` é stdlib puro). NÃO importa `vagas_agent`, `streamlit`, `requests` no topo.
- Fonte única de candidaturas: banco **SQLite privado** `dados/funil_candidaturas.db` acessado
  **exclusivamente** pelo adaptador `funil_store.py` (tabelas `candidaturas` + `candidatura_eventos` +
  `funil_meta`). `candidaturas.json` é importado uma única vez (com backup e movido para `dados/backups/`);
  nunca há dual-write JSON+SQLite. `exportar_json` em `funil_store` gera cópia explícita quando pedido.
- Campos novos são opcionais e retrocompatíveis com o registro existente:
  `id` (str estável determinística), `etapa` (chave de `ETAPAS_FUNIL` ou texto curto), `prazo` (`YYYY-MM-DD` ou `""`),
  `data_entrevista` (`YYYY-MM-DD` ou `YYYY-MM-DDTHH:MM` ou `""`), `ultimo_retorno` (str curto), `historico`
  (lista de `{"data": iso, "tipo": str, "texto": str}` com no máximo 20 itens), `origem` (str), `plataforma` (str).
- Estado auxiliar APENAS de controle em `ESTADO_FILE` (`dados/radar_estado.json`, gitignored):
  `alertas_emitidos` (dict chave->iso), `uids_vistos` (lista de str, cap 3000), `meta_gupy` (int, default 17),
  `ultimo_hash_entrada` (str), `ultimo_ciclo_em` (iso). Nunca guarda senha.
- Dedup ESTRITO (nunca substring de `track_application`):
  1) Claro 2027 (link com `01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2` ou `vembrilharaqui` ou empresa "Claro" com
     "2027"/"programa de estagio" no título) -> chave fixa `"claro-estagio-2027"` (nunca duplica por trilha);
  2) URL de vaga específica (`db.url_canonica(link)` com prefixo `"url:"`) — homepage/portal genérico NÃO conta
     como URL específica (senão duas vagas com link `https://gupy.io/` colidiriam);
  3) `db.chave_equivalencia(titulo, empresa)` com prefixo `"eq:"` (só quando empresa E título existem);
  4) fallback determinístico por hash da empresa+link/texto (nunca funde vagas diferentes sem dados).
- Progressão sem regressão por e-mail/import antigo: status terminais (`rejeitado`, `aprovado`) nunca são
  rebaixados por merge automático; demais status não voltam de rank maior para menor (ver `STATUS_RANK`),
  a menos que `permitir_regressao=True` (edição manual explícita do Lucas/UI usa `permitir_regressao=True`).
  Quando status/etapa AVANÇA sem prazo novo informado, limpa `prazo` antigo (`""`) — prazo de teste não fica
  pendurado depois que avançou para entrevista. Se avança para além de entrevista (`proposta`/`aprovado`)
  limpa `data_entrevista` antiga se não vier nova.
- Nota `Radar - Candidaturas.md` vai para o vault e é copiada automaticamente à ponte privada pela tarefa
  `PonteObsidian-CanalMuse-2min`. O Markdown NUNCA pode conter linhas `TOKEN=...`, `EMAIL_PASSWORD=...`,
  `Modo admin (chave: ...)` nem strings de chaves reais (filtro `sincronizar_obsidian.motivo_segredo_conteudo`).
  Para evitar churn de git a cada 30 min em ciclo ocioso, a nota usa apenas DATA (`DD/MM/YYYY`) no rodapé e
  `sincronizar_obsidian` só reescreve quando o conteúdo muda.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html as _html
import io
import json
import os
import re
import sys
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

import db
import funil_store

BASE = Path(__file__).resolve().parent


def _pasta_vault() -> Path:
    env = os.environ.get("VAULT_PATH")
    return Path(env) if env else BASE


PONTE_DIR_PADRAO = Path.home() / "ponte-obsidian"
ESTADO_FILE = BASE / "dados" / "radar_estado.json"
IMPORT_JSON_LOCAL = BASE / "dados" / "radar_import.json"
NOTA_FILE = _pasta_vault() / "Radar - Candidaturas.md"
META_GUPY_PADRAO = 17

ETAPAS_FUNIL = {
    "inscricao": "Inscrição",
    "triagem": "Triagem / Em análise",
    "teste": "Teste / Avaliação online",
    "entrevista": "Entrevista",
    "dinamica": "Dinâmica de grupo",
    "proposta": "Proposta / Oferta",
    "admissional": "Exame / Admissional",
    "contratado": "Contratado / Aprovado",
    "reprovado": "Não selecionado / Encerrado",
    "desistencia": "Desistência",
}

# Mapa etapa <-> status de vagas_agent.APPLICATION_STATUSES (inclui "teste" e "proposta")
ETAPA_PARA_STATUS = {
    "inscricao": "candidatado",
    "triagem": "em_analise",
    "teste": "teste",
    "entrevista": "entrevista",
    "dinamica": "entrevista",
    "proposta": "proposta",
    "admissional": "aprovado",
    "contratado": "aprovado",
    "reprovado": "rejeitado",
    "desistencia": "rejeitado",
}
STATUS_PARA_ETAPA = {
    "nao_candidatado": "inscricao",
    "candidatado": "inscricao",
    "em_analise": "triagem",
    "teste": "teste",
    "entrevista": "entrevista",
    "proposta": "proposta",
    "aprovado": "contratado",
    "rejeitado": "reprovado",
}
STATUS_RANK = {
    "nao_candidatado": 0,
    "candidatado": 1,
    "em_analise": 2,
    "teste": 3,
    "entrevista": 4,
    "proposta": 5,
    "aprovado": 6,
}
STATUS_TERMINAIS = {"rejeitado", "aprovado"}
ETAPA_RANK = {
    "inscricao": 1,
    "triagem": 2,
    "teste": 3,
    "entrevista": 4,
    "dinamica": 4,
    "proposta": 5,
    "admissional": 6,
    "contratado": 7,
    "reprovado": 99,
    "desistencia": 99,
}

# Dados oficiais verificados em vembrilharaqui.com.br (Programa de Estágio Claro 2027)
CLARO_2027 = {
    "id": "claro-estagio-2027",
    "empresa": "Claro",
    "vaga": "Programa de Estágio Claro 2027",
    "link": "https://app.eureca.me/programas/01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2",
    "prazo": "2027-01-14",
    "etapa": "inscricao",
    "status": "nao_candidatado",
    "plataforma": "Claro",
    "local": "São Paulo - SP",
    "modalidade": "Híbrido (3x presencial em São Paulo + 2x remoto)",
    "bolsa": "R$ 2.200 + 13ª bolsa + VR R$ 1.452",
    "pre_requisito": "Conclusão prevista do curso entre jul/2028 e dez/2028 (exigência do edital)",
    "inscricao_confirmada": False,
    "proximo_passo": "Concluir inscrição e etapas online até 14/01/2027",
}

# Constantes locais (espelhando vagas_agent.APPLICATION_STATUSES + teste/proposta)
STATUS_VALIDOS = {
    "nao_candidatado", "candidatado", "em_analise", "teste", "entrevista", "proposta", "rejeitado", "aprovado",
}
STATUS_LABELS = {
    "nao_candidatado": "Não candidatado",
    "candidatado": "Candidatado",
    "em_analise": "Em análise",
    "teste": "Teste / Avaliação",
    "entrevista": "Entrevista",
    "proposta": "Proposta / Oferta",
    "aprovado": "Aprovado",
    "rejeitado": "Rejeitado",
}
STATUS_ICONS = {
    "nao_candidatado": "⬜",
    "candidatado": "📤",
    "em_analise": "🔎",
    "teste": "📝",
    "entrevista": "🎤",
    "proposta": "💼",
    "aprovado": "✅",
    "rejeitado": "❌",
}

_MESES_PT = {
    "janeiro": 1, "jan": 1,
    "fevereiro": 2, "fev": 2,
    "marco": 3, "mar": 3,
    "abril": 4, "abr": 4,
    "maio": 5, "mai": 5,
    "junho": 6, "jun": 6,
    "julho": 7, "jul": 7,
    "agosto": 8, "ago": 8,
    "setembro": 9, "set": 9,
    "outubro": 10, "out": 10,
    "novembro": 11, "nov": 11,
    "dezembro": 12, "dez": 12,
}
_MESES_IMAP = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


# ---------------------------------------------------------------- helpers
def _norm(txt: str) -> str:
    s = unicodedata.normalize("NFKD", txt or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _hoje_date(hoje=None) -> date:
    if isinstance(hoje, datetime):
        return hoje.date()
    if isinstance(hoje, date):
        return hoje
    if isinstance(hoje, str) and hoje.strip():
        try:
            return date.fromisoformat(hoje.strip()[:10])
        except ValueError:
            pass
    return date.today()


def _agora_iso(hoje=None) -> str:
    if isinstance(hoje, datetime):
        return hoje.replace(microsecond=0).isoformat()
    if isinstance(hoje, date):
        return datetime(hoje.year, hoje.month, hoje.day).isoformat(timespec="seconds")
    return datetime.now().replace(microsecond=0).isoformat()


def _hoje_iso(hoje=None) -> str:
    return _hoje_date(hoje).isoformat()


def _iso_valida(s: str) -> bool:
    try:
        date.fromisoformat((s or "")[:10])
        return len((s or "")) >= 10
    except Exception:
        return False


def _fmt_br(iso_str: str) -> str:
    s = (iso_str or "").strip()
    if not s:
        return ""
    # datetime form
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?", s)
    if m:
        y, mo, d, hh, mm = m.groups()
        out = f"{d}/{mo}/{y}"
        if hh is not None and mm is not None:
            out += f" {hh}:{mm}"
        return out
    return s


def _celula(txt, limite: int = 120) -> str:
    s = str(txt or "")
    s = s.replace("\r", " ").replace("\n", " ")
    s = s.replace("|", "\\|")
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > limite:
        s = s[: max(0, limite - 1)].rstrip() + "…"
    return s


def _limpar_texto(txt: str, limite: int = 300) -> str:
    s = str(txt or "").replace("\r", " ").replace("\n", " ")
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > limite:
        s = s[: max(0, limite - 1)].rstrip() + "…"
    return s


def _status_icon_label(status: str) -> str:
    st = normalizar_status(status) or status or ""
    icon = STATUS_ICONS.get(st, "•")
    label = STATUS_LABELS.get(st, st or "?")
    return f"{icon} {label}"


def _sanitize_err(err: Exception, secret: str = "") -> str:
    msg = f"{type(err).__name__}: {err}"
    if secret:
        msg = msg.replace(secret, "***")
    return msg[:500]


def _json_atomico(path: Path, dados: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _texto_atomico(path: Path, conteudo: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(conteudo, encoding="utf-8")
    os.replace(tmp, path)

# ---------------------------------------------------------------- caminhos / estado

def caminho_candidaturas(apps_path=None) -> Path:
    """Resolve `candidaturas.json` (respeita `VAULT_PATH` como `vagas_agent._VAULT`)."""
    if apps_path is not None:
        return Path(apps_path)
    return _pasta_vault() / "candidaturas.json"


def fontes_json_padrao() -> list[Path]:
    """Arquivos JSON idempotentes lidos automaticamente pelo radar (nunca apagados pelo radar).

    1) `radar_candidaturas_muse.json` na pasta da ponte privada (`RADAR_PONTE_DIR` ou
       `~/ponte-obsidian` — Muse grava no PC ou comita na raiz do repo PRIVADO da ponte;
       a tarefa de 2 min traz ao PC via pull);
    2) `dados/radar_import.json` (import manual local).
    """
    ponte = Path(os.environ.get("RADAR_PONTE_DIR") or str(PONTE_DIR_PADRAO))
    return [ponte / "radar_candidaturas_muse.json", Path(IMPORT_JSON_LOCAL)]


def carregar_estado(estado_path=None) -> dict:
    """Lê estado auxiliar (ou dict padrão vazio se ausente/corrompido)."""
    path = Path(estado_path) if estado_path is not None else ESTADO_FILE
    padrao = {
        "alertas_emitidos": {},
        "uids_vistos": [],
        "meta_gupy": META_GUPY_PADRAO,
        "ultimo_hash_entrada": "",
        "ultimo_ciclo_em": "",
    }
    try:
        if not path.exists():
            return dict(padrao)
        dados = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(dados, dict):
            return dict(padrao)
        out = dict(padrao)
        out.update(dados)
        if not isinstance(out.get("alertas_emitidos"), dict):
            # compat: lista de chaves
            if isinstance(out.get("alertas_emitidos"), list):
                out["alertas_emitidos"] = {str(k): "" for k in out["alertas_emitidos"]}
            else:
                out["alertas_emitidos"] = {}
        if not isinstance(out.get("uids_vistos"), list):
            out["uids_vistos"] = []
        out["uids_vistos"] = [str(x) for x in out["uids_vistos"] if str(x).strip()]
        try:
            out["meta_gupy"] = int(out.get("meta_gupy") or META_GUPY_PADRAO)
        except Exception:
            out["meta_gupy"] = META_GUPY_PADRAO
        return out
    except Exception:
        return dict(padrao)


def salvar_estado(estado: dict, estado_path=None) -> None:
    """Grava estado atomicamente (.tmp + os.replace), sem segredos."""
    path = Path(estado_path) if estado_path is not None else ESTADO_FILE
    dados = dict(estado or {})
    # saneamento
    ae = dados.get("alertas_emitidos")
    if not isinstance(ae, dict):
        ae = {}
    # limpa entradas antigas (>120 dias)
    corte = (_hoje_date() - timedelta(days=120)).isoformat()
    ae_limpo = {}
    for k, v in ae.items():
        ks = str(k)
        vs = str(v or "")
        if vs and len(vs) >= 10:
            try:
                if vs[:10] < corte:
                    continue
            except Exception:
                pass
        ae_limpo[ks] = vs
    dados["alertas_emitidos"] = ae_limpo
    uids = dados.get("uids_vistos")
    if not isinstance(uids, list):
        uids = []
    # dedup preservando ordem, cap 3000
    visto = set()
    uids_limpos = []
    for u in uids:
        us = str(u).strip()
        if not us or us in visto:
            continue
        visto.add(us)
        uids_limpos.append(us)
    if len(uids_limpos) > 3000:
        uids_limpos = uids_limpos[-3000:]
    dados["uids_vistos"] = uids_limpos
    dados["meta_gupy"] = int(dados.get("meta_gupy") or META_GUPY_PADRAO)
    _json_atomico(path, dados)


def funil_db_path(apps_path=None) -> Path:
    """Caminho do banco SQLite privado do funil correspondente a `apps_path` (via adaptador único)."""
    return funil_store.caminho_db(apps_path=caminho_candidaturas(apps_path))


def carregar_apps(apps_path=None) -> list[dict]:
    """Lê o funil do SQLite privado via `funil_store` (migra `candidaturas.json` legado uma única vez)."""
    return funil_store.listar(apps_path=caminho_candidaturas(apps_path))


def salvar_apps(apps: list[dict], apps_path=None) -> None:
    """Grava o funil exclusivamente no SQLite via `funil_store` (sem dual-write em JSON)."""
    funil_store.salvar_todos(
        [dict(x) for x in (apps or []) if isinstance(x, dict)],
        apps_path=caminho_candidaturas(apps_path),
    )


# ---------------------------------------------------------------- normalização

def normalizar_data_iso(valor, hoje=None) -> str:
    """Converte data PT-BR/ISO para `YYYY-MM-DD` (ou `""` se vazio/inválido).

    Aceita `YYYY-MM-DD`, `YYYY-MM-DDTHH:MM...`, `DD/MM/YYYY`, `DD/MM/YY`, `DD/MM` (ano corrente com virada
    de ano se >7 dias no passado -> ano seguinte) e `14 de janeiro [de 2027]` / `14 de jan`.
    """
    if valor is None:
        return ""
    s = str(valor).strip()
    if not s:
        return ""
    hoje_d = _hoje_date(hoje)

    # ISO datetime/date
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            return d.isoformat()
        except ValueError:
            return ""

    # DD/MM/YYYY or DD-MM-YYYY or DD/MM/YY
    m = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})$", s)
    if m:
        dd, mm, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if yy < 100:
            yy += 2000
        try:
            return date(yy, mm, dd).isoformat()
        except ValueError:
            return ""

    # DD/MM (sem ano)
    m = re.match(r"^(\d{1,2})[/-](\d{1,2})$", s)
    if m:
        dd, mm = int(m.group(1)), int(m.group(2))
        try:
            cand = date(hoje_d.year, mm, dd)
        except ValueError:
            return ""
        if cand < (hoje_d - timedelta(days=7)):
            try:
                cand = date(hoje_d.year + 1, mm, dd)
            except ValueError:
                return ""
        return cand.isoformat()

    # PT-BR por extenso: "14 de janeiro de 2027" / "14 de jan" / "5 de março"
    s_norm = _norm(s)
    m = re.match(r"^(\d{1,2})\s+de\s+([a-z]+)(?:\s+de\s+(\d{4}))?$", s_norm)
    if m:
        dd = int(m.group(1))
        mes_nome = m.group(2)
        yy = int(m.group(3)) if m.group(3) else None
        mm = _MESES_PT.get(mes_nome)
        if not mm:
            # tenta prefixo
            for k, v in _MESES_PT.items():
                if mes_nome.startswith(k) or k.startswith(mes_nome):
                    mm = v
                    break
        if not mm:
            return ""
        if yy is None:
            try:
                cand = date(hoje_d.year, mm, dd)
            except ValueError:
                return ""
            if cand < (hoje_d - timedelta(days=7)):
                try:
                    cand = date(hoje_d.year + 1, mm, dd)
                except ValueError:
                    return ""
            return cand.isoformat()
        try:
            return date(yy, mm, dd).isoformat()
        except ValueError:
            return ""

    return ""


def normalizar_status(valor: str) -> str:
    """Normaliza status/label PT-BR para chave de APPLICATION_STATUSES (inclui 'teste' e 'proposta').

    Ex.: 'Em análise'/'analise' -> 'em_analise'; 'Teste'/'avaliação' -> 'teste'; 'Entrevista' -> 'entrevista';
    'Proposta'/'oferta' -> 'proposta'; 'Reprovado'/'não selecionado' -> 'rejeitado';
    'Aprovado'/'contratado' -> 'aprovado'; 'Não candidatado'/'pendente' -> 'nao_candidatado';
    'Candidatado'/'inscrito' -> 'candidatado'. Se vazio ou irreconhecível, devolve "".
    """
    s = _norm(valor)
    if not s:
        return ""
    # diretos
    mapa = {
        "nao candidatado": "nao_candidatado",
        "nao_candidatado": "nao_candidatado",
        "pendente": "nao_candidatado",
        "candidatado": "candidatado",
        "inscrito": "candidatado",
        "inscricao confirmada": "candidatado",
        "inscricao": "candidatado",
        "aplicado": "candidatado",
        "em analise": "em_analise",
        "em_analise": "em_analise",
        "analise": "em_analise",
        "triagem": "em_analise",
        "teste": "teste",
        "avaliacao": "teste",
        "avaliacao online": "teste",
        "assessment": "teste",
        "prova": "teste",
        "entrevista": "entrevista",
        "dinamica": "entrevista",
        "dinamica de grupo": "entrevista",
        "proposta": "proposta",
        "oferta": "proposta",
        "aprovado": "aprovado",
        "contratado": "aprovado",
        "admissional": "aprovado",
        "rejeitado": "rejeitado",
        "reprovado": "rejeitado",
        "nao selecionado": "rejeitado",
        "encerrado": "rejeitado",
        "desistencia": "rejeitado",
    }
    if s in mapa:
        return mapa[s]
    # heurísticas
    if "nao selecion" in s or "reprov" in s or "rejeit" in s or "desist" in s:
        return "rejeitado"
    if "aprov" in s or "contrat" in s or "admiss" in s:
        return "aprovado"
    if "proposta" in s or "oferta" in s:
        return "proposta"
    if "entrevist" in s or "dinam" in s:
        return "entrevista"
    if "teste" in s or "avaliac" in s or "assessment" in s or "prova" in s:
        return "teste"
    if "analise" in s or "triag" in s:
        return "em_analise"
    if "candidat" in s or "inscri" in s or "aplic" in s:
        return "candidatado"
    if "nao candidat" in s or "pendente" in s:
        return "nao_candidatado"
    return ""


def normalizar_etapa(valor: str) -> str:
    s = _norm(valor)
    if not s:
        return ""
    if s in ETAPAS_FUNIL:
        return s
    mapa = {
        "inscricao": "inscricao",
        "triagem": "triagem",
        "em analise": "triagem",
        "analise": "triagem",
        "teste": "teste",
        "avaliacao": "teste",
        "avaliacao online": "teste",
        "entrevista": "entrevista",
        "dinamica": "dinamica",
        "dinamica de grupo": "dinamica",
        "proposta": "proposta",
        "oferta": "proposta",
        "admissional": "admissional",
        "exame admissional": "admissional",
        "contratado": "contratado",
        "aprovado": "contratado",
        "reprovado": "reprovado",
        "nao selecionado": "reprovado",
        "encerrado": "reprovado",
        "desistencia": "desistencia",
    }
    if s in mapa:
        return mapa[s]
    for k in ETAPAS_FUNIL:
        if k in s:
            return k
    return ""


# ---------------------------------------------------------------- parser puro de e-mail

def _extrair_urls(texto: str) -> list[str]:
    urls = []
    for m in re.finditer(r"https?://[^\s<>\"'\)\]]+", texto or "", flags=re.IGNORECASE):
        u = m.group(0).rstrip(".,;:)")
        u = _html.unescape(u)
        if u:
            urls.append(u)
    return urls


def _escolher_url_vaga(texto: str) -> str:
    urls = _extrair_urls(texto)
    # prefer specific gupy job / eureca program / other specific
    prioridade = []
    for u in urls:
        ul = u.lower()
        score = 0
        if _url_especifica_vaga(u):
            score += 10
        if "gupy.io/jobs/" in ul or "gupy.io/job/" in ul:
            score += 20
        if "eureca.me/programas/" in ul:
            score += 20
        if "linkedin.com/jobs/view/" in ul:
            score += 15
        if "vagas.com.br/vagas/" in ul or "empregandobrasil" in ul:
            score += 10
        if score > 0:
            prioridade.append((score, u))
    if prioridade:
        prioridade.sort(key=lambda x: (-x[0],))
        return db.url_canonica(prioridade[0][1])
    # fallback: any specific
    for u in urls:
        if _url_especifica_vaga(u):
            return db.url_canonica(u)
    return ""


def _extrair_empresa(remetente: str, assunto: str, corpo: str, link: str) -> tuple[str, str]:
    """Retorna (empresa, plataforma)."""
    rem = remetente or ""
    rem_l = rem.lower()
    txt = f"{assunto}\n{corpo}".lower()
    link_l = (link or "").lower()

    # Claro / Eureca
    claro_ctx = ("claro" in rem_l or "claro.com.br" in rem_l or "vembrilharaqui" in txt or "programa de estagio claro" in _norm(assunto + " " + corpo) or "claro 2027" in txt or "01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2" in link_l)
    eureca_ctx = ("eureca" in rem_l or "eureca.me" in txt or "eureca.me" in link_l)
    if claro_ctx:
        return "Claro", "Claro"
    if eureca_ctx:
        # pode ser outro programa da eureca; tente extrair nome do programa
        # mas se só eureca genérico, use Claro? não. Mantém empresa vazia e plataforma Eureca.
        # tente extrair empresa do assunto
        empresa = _extrair_empresa_generica(remetente, assunto, corpo)
        return (empresa or "Empresa via Eureca"), "Eureca"

    # Gupy
    gupy_ctx = ("gupy" in rem_l or "gupy.io" in txt or "gupy.io" in link_l)
    if gupy_ctx:
        empresa = _extrair_empresa_gupy(remetente, assunto, corpo, link)
        return (empresa or "Empresa via Gupy"), "Gupy"

    empresa = _extrair_empresa_generica(remetente, assunto, corpo)
    return (empresa or "Empresa não identificada"), "Outro"


def _extrair_empresa_gupy(remetente: str, assunto: str, corpo: str, link: str) -> str:
    # subdomínio do link
    m = re.search(r"https?://([a-z0-9\-]+)\.gupy\.io/", (link or "") + " " + (corpo or ""), flags=re.IGNORECASE)
    if m:
        sub = m.group(1).lower()
        if sub not in {"portal", "www", "app", "mail", "email", "static", "cdn"}:
            nome = sub.replace("-", " ").strip().title()
            if nome:
                return nome

    # padrões no assunto/corpo
    padroes = [
        r"(?:candidatura|inscri[cç][aã]o|vaga|processo\s+seletivo)\s+(?:para\s+|em\s+|na\s+|no\s+)?[^\n\-–—|]+?\s+(?:na|no|da|do|em)\s+([A-Z][A-Za-z0-9À-ÿ&\.\- ]{2,60})",
        r"(?:na|no|da|do)\s+([A-Z][A-Za-z0-9À-ÿ&\.\- ]{2,60})\s+(?:para\s+a\s+vaga|no\s+processo|para\s+o\s+processo)",
        r"Processo\s+seletivo\s*[-–—|]\s*([^|\-–—\n]+?)\s*[-–—|]",
    ]
    texto = (assunto or "") + "\n" + (corpo or "")[:2000]
    for pat in padroes:
        mm = re.search(pat, texto, flags=re.IGNORECASE)
        if mm:
            nome = _limpar_texto(mm.group(1), 60).strip(" -–—|:")
            nome_norm = _norm(nome)
            if nome_norm and nome_norm not in {"gupy", "vaga", "processo seletivo", "uma vaga", "sua candidatura"}:
                return nome

    # remetente nome antes de <>
    nome = _nome_remetente(remetente)
    if nome and "gupy" not in _norm(nome):
        return nome
    return ""


def _extrair_empresa_generica(remetente: str, assunto: str, corpo: str) -> str:
    # assunto tipo "Processo seletivo - Empresa - Cargo"
    m = re.search(r"(?:processo\s+seletivo|vaga|candidatura)\s*[-–—|:]\s*([^|\-–—\n]+?)\s*[-–—|:]", assunto or "", flags=re.IGNORECASE)
    if m:
        nome = _limpar_texto(m.group(1), 60).strip(" -–—|:")
        if nome and _norm(nome) not in {"processo seletivo", "vaga", "candidatura"}:
            return nome
    nome = _nome_remetente(remetente)
    if nome:
        return nome
    return ""


def _nome_remetente(remetente: str) -> str:
    r = (remetente or "").strip()
    if not r:
        return ""
    # "Nome <email>"
    m = re.match(r"\s*\"?([^\"<]+?)\"?\s*<[^>]+>", r)
    nome = m.group(1).strip() if m else r.split("@")[0].replace(".", " ").replace("_", " ").strip()
    nome_limpo = re.sub(r"(?i)\b(no[- ]?reply|noreply|nao[- ]?responda|donotreply|recrutamento|rh|talent|carreiras|jobs|team)\b", "", nome)
    nome_limpo = re.sub(r"\s+", " ", nome_limpo).strip(" -–—|:")
    if not nome_limpo or len(nome_limpo) < 3:
        return ""
    # se sobrou só genérico
    if _norm(nome_limpo) in {"", "mail", "email", "contato"}:
        return ""
    return nome_limpo[:60]


def _extrair_prazo_do_texto(texto: str, ref: date) -> str:
    t = texto or ""
    # gatilhos de prazo
    gatilhos = [
        r"(?:at[ée]\s+(?:o\s+dia\s+)?)",
        r"(?:prazo(?:\s+final)?\s*:?\s*(?:at[ée])?\s*)",
        r"(?:inscri[cç][oõ]es\s+(?:at[ée]|até)\s*)",
        r"(?:v[áa]lido\s+at[ée]\s*)",
        r"(?:concluir\s+at[ée]\s*)",
        r"(?:realizar\s+at[ée]\s*)",
        r"(?:deadline\s*:?\s*)",
        r"(?:enviar\s+at[ée]\s*)",
        r"(?:responder\s+at[ée]\s*)",
    ]
    # data patterns
    data_pat = r"(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{1,2}\s+de\s+[A-Za-zçÇáéíóúãõâêô]+(?:\s+de\s+\d{4})?|\d{1,2}[/-]\d{1,2}|amanh[ãa]|hoje)"
    for g in gatilhos:
        m = re.search(g + r"(" + data_pat + r")", t, flags=re.IGNORECASE)
        if m:
            raw = m.group(1).strip()
            return _normalizar_data_relativa_ou_iso(raw, ref)
    # "testes online até 14/01/2027" / "inscrições e testes online até 14/01/2027"
    m = re.search(r"(?:testes?\s+online|avalia[cç][aã]o|inscri[cç][oõ]es).{0,60}?at[ée]\s+(" + data_pat + r")", t, flags=re.IGNORECASE)
    if m:
        return _normalizar_data_relativa_ou_iso(m.group(1).strip(), ref)
    return ""


def _normalizar_data_relativa_ou_iso(raw: str, ref: date) -> str:
    s = (raw or "").strip().lower()
    if s == "hoje":
        return ref.isoformat()
    if s in {"amanha", "amanhã"}:
        return (ref + timedelta(days=1)).isoformat()
    return normalizar_data_iso(raw, ref)


def _extrair_data_entrevista(texto: str, ref: date) -> str:
    t = texto or ""
    # procura contexto de entrevista/dinamica/agendada
    # padrão com data e hora
    padroes = [
        r"(?:entrevista|din[aâ]mica|conversa|bate[- ]papo|agendad[ao]).{0,80}?(?:dia\s+|para\s+|em\s+|no\s+dia\s+)?(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+de\s+[A-Za-zçÇáéíóúãõâêô]+(?:\s+de\s+\d{4})?|\d{1,2}[/-]\d{1,2})(?:\s*,?\s*(?:[àa]s?\s*|às\s*)?(\d{1,2})[:hH](\d{2}))?",
        r"(?:dia\s+|para\s+|em\s+)(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+de\s+[A-Za-zçÇáéíóúãõâêô]+(?:\s+de\s+\d{4})?)(?:\s*,?\s*(?:[àa]s?\s*|às\s*)?(\d{1,2})[:hH](\d{2}))?.{0,40}?(?:entrevista|din[aâ]mica)",
    ]
    for pat in padroes:
        m = re.search(pat, t, flags=re.IGNORECASE)
        if m:
            d = _normalizar_data_relativa_ou_iso(m.group(1), ref)
            if not d:
                continue
            hh = m.group(2)
            mm = m.group(3) if m.lastindex and m.lastindex >= 3 else None
            if hh is not None:
                try:
                    hhi = int(hh)
                    mmi = int(mm) if mm is not None else 0
                    if 0 <= hhi <= 23 and 0 <= mmi <= 59:
                        return f"{d}T{hhi:02d}:{mmi:02d}"
                except Exception:
                    pass
            return d
    # data isolada perto de "às 14h" após menção entrevista
    m = re.search(r"(?:entrevista|din[aâ]mica).{0,120}?(\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?)\s*(?:[àa]s?\s*|às\s*)(\d{1,2})(?:[:hH](\d{2}))?", t, flags=re.IGNORECASE)
    if m:
        d = _normalizar_data_relativa_ou_iso(m.group(1), ref)
        if d:
            hhi = int(m.group(2))
            mmi = int(m.group(3)) if m.group(3) else 0
            if 0 <= hhi <= 23 and 0 <= mmi <= 59:
                return f"{d}T{hhi:02d}:{mmi:02d}"
    return ""


def interpretar_email_candidatura(
    assunto: str,
    corpo: str = "",
    remetente: str = "",
    data_email: str = "",
    hoje=None,
) -> dict | None:
    """Interpreta e-mail de retorno de candidatura (Gupy, Eureca, Claro e ATS/empresas em geral)."""
    assunto_s = str(assunto or "")
    corpo_s = str(corpo or "")
    rem_s = str(remetente or "")
    texto = f"{assunto_s}\n{corpo_s}"
    texto_norm = _norm(texto)
    assunto_norm = _norm(assunto_s)
    rem_norm = _norm(rem_s)

    # data de referência
    ref = _hoje_date(hoje)
    if data_email:
        try:
            # RFC822
            from email.utils import parsedate_to_datetime
            dt = parsedate_to_datetime(str(data_email))
            if dt is not None:
                ref = dt.date()
        except Exception:
            # tenta ISO
            try:
                ref = date.fromisoformat(str(data_email)[:10])
            except Exception:
                pass

    # filtro newsletter/marketing
    newsletter_patterns = [
        r"vagas?\s+(para\s+voce|selecionad|recomendad|similares|em\s+destaque|que\s+combinam)",
        r"alerta\s+de\s+vagas?",
        r"novas\s+vagas?\s+(em|para|de|no|na)",
        r"oportunidades\s+(de\s+emprego\s+)?para\s+voce",
        r"curriculo\s+em\s+destaque",
        r"receba\s+vagas?",
        r"top\s+vagas?",
        r"vagas?\s+da\s+semana",
        r"vem\s+ver\s+(essas\s+)?vagas?",
    ]
    tem_sinal_candidatura = bool(re.search(
        r"(sua\s+candidatura|candidatura\s+para|inscri[cç][aã]o\s+confirmada|recebemos\s+sua\s+candidatura|processo\s+seletivo|atualiza[cç][aã]o\s+do\s+processo|status\s+da\s+sua\s+candidatura|convite\s+para|foi\s+aprovad|nao\s+foi\s+selecionad|nao\s+seguira|entrevista|teste\s+online|avaliacao\s+online|proposta|oferta\s+de\s+estagio)",
        texto_norm,
    ))
    is_newsletter = any(re.search(p, assunto_norm) for p in newsletter_patterns)
    if not is_newsletter:
        # também assuntos genéricos de marketing
        if re.search(r"oportunidades\s+que\s+combinam|job\s+alert|jobs\s+for\s+you", assunto_norm):
            is_newsletter = True
    if is_newsletter and not tem_sinal_candidatura:
        return None
    # newsletters sem sinal forte mesmo com "candidatura" solta? se é claramente newsletter, exige sinal forte
    if is_newsletter and tem_sinal_candidatura:
        # se só menciona "candidatura" em contexto genérico mas assunto é "vagas para voce", mantém bloqueio
        # mas se tem "sua candidatura" / "processo seletivo" específico, deixa passar
        forte = bool(re.search(r"(sua\s+candidatura|candidatura\s+para|recebemos\s+sua\s+candidatura|inscri[cç][aã]o\s+confirmada|status\s+da\s+sua\s+candidatura|atualiza[cç][aã]o\s+sobre\s+sua\s+candidatura)", texto_norm))
        if not forte:
            return None

    # detectar intenção
    link = _escolher_url_vaga(texto)
    empresa, plataforma = _extrair_empresa(rem_s, assunto_s, corpo_s, link)
    # Se Claro 2027 detectado sem link, usa link oficial
    texto_claro_2027 = ("claro 2027" in texto_norm or "programa de estagio claro" in texto_norm or "vembrilharaqui" in texto_norm or "01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2" in texto.lower())
    if texto_claro_2027 and empresa == "Claro" and not link:
        link = CLARO_2027["link"]

    # extrair vaga
    vaga = ""
    # "candidatura para X" / "vaga X" / "Estágio de TI - Python"
    m = re.search(r"(?:candidatura\s+(?:para|à|a)\s+(?:vaga\s+(?:de\s+)?)?|inscri[cç][aã]o\s+(?:para|na|no)\s+(?:vaga\s+(?:de\s+)?)?|vaga\s+(?:de\s+)?)([A-Za-z0-9À-ÿ\s\-/\(\)\.]{4,90}?)(?:\s+(?:na|no|da|do|em)\s+[A-Z]|\s*[-–—|]\s*|\s*[\.!\n]|$)", assunto_s + "\n" + corpo_s[:500], flags=re.IGNORECASE)
    if m:
        cand = _limpar_texto(m.group(1), 90).strip(" -–—|:.")
        cand_norm = _norm(cand)
        if cand_norm and cand_norm not in {"", "vaga", "uma vaga", "sua candidatura"} and len(cand_norm) > 3:
            vaga = cand
    if not vaga:
        # assunto "Processo seletivo - Empresa - Cargo"
        m = re.search(r"processo\s+seletivo\s*[-–—|]\s*[^|\-–—\n]+?\s*[-–—|]\s*([^|\n]{4,90})", assunto_s, flags=re.IGNORECASE)
        if m:
            vaga = _limpar_texto(m.group(1), 90).strip(" -–—|:.")
    if texto_claro_2027 and not vaga:
        vaga = CLARO_2027["vaga"]

    # intenções
    rejeicao = bool(re.search(r"(nao\s+foi\s+selecionad|nao\s+seguira|nao\s+seguiremos|nao\s+avancara|nao\s+avancaremos|nao\s+iremos\s+prosseguir|nao\s+prosseguira|decidimos\s+por\s+outro|outros\s+candidatos|optamos\s+por\s+outro|encerramos\s+o\s+processo|nao\s+daremos\s+continuidade|infelizmente.{0,80}(processo|candidatura|vaga|nao|momento)|desclassificad)", texto_norm))
    # evitar falso positivo "não perca o prazo"
    if rejeicao and re.search(r"nao\s+perca\s+o\s+prazo|nao\s+deixe\s+de\s+fazer", texto_norm) and not re.search(r"nao\s+foi\s+selecionad|nao\s+seguira|nao\s+avancara|outros\s+candidatos|infelizmente.{0,40}(processo|candidatura|vaga)", texto_norm):
        rejeicao = False

    proposta = bool(re.search(r"(proposta\s+(de\s+trabalho|de\s+estagio|de\s+emprego|salarial|de\s+contratacao)|oferta\s+de\s+(estagio|emprego|trabalho)|carta\s+proposta)", texto_norm))
    aprovado = bool(re.search(r"(voce\s+foi\s+aprovad|aprovad[oa]\s+no\s+processo|parabens.{0,60}aprovad|aprovad[oa].{0,40}etapa\s+final)", texto_norm))
    admissional = bool(re.search(r"(exame\s+admissional|admissional|documentacao\s+admissional)", texto_norm))
    entrevista_kw = bool(re.search(r"\bentrevista\b", texto_norm))
    dinamica = bool(re.search(r"(dinamica\s+de\s+grupo|\bdinamica\b)", texto_norm))
    teste = bool(re.search(r"(teste\s+online|teste\s+de\s+logica|teste\s+tecnico|testes?\s+online|link\s+do\s+teste|link\s+para\s+o\s+teste|faca\s+o\s+teste|realize\s+o\s+teste|avaliacao\s+online|avaliacao\s+de\s+estagio|\bassessment\b|prova\s+online|realize\s+a\s+avaliacao|convite\s+para\s+teste|convite\s+para\s+avaliacao)", texto_norm))
    em_analise = bool(re.search(r"(em\s+analise|em\s+triagem|\btriagem\b|analisando\s+(sua|seu)|etapa\s+de\s+analise|proxima\s+etapa\s+do\s+processo|avancou\s+para\s+a\s+proxima\s+etapa)", texto_norm))
    confirmacao = bool(re.search(r"(candidatura\s+confirmada|inscricao\s+confirmada|recebemos\s+sua\s+candidatura|candidatura\s+foi\s+recebida|obrigado\s+por\s+se\s+candidatar|obrigado\s+pela\s+sua\s+candidatura|cadastro\s+realizado|inscricao\s+realizada|candidatura\s+recebida)", texto_norm))

    # confirmação + convite para teste: "inscrição confirmada ... testes online até ..." 
    # Se confirma inscrição e convida a fazer teste/ação de teste -> teste
    convite_acao_teste = bool(re.search(r"(faca\s+o\s+teste|realize\s+o\s+teste|realize\s+a\s+avaliacao|link\s+do\s+teste|link\s+para\s+o\s+teste|convite\s+para\s+teste|convite\s+para\s+avaliacao|voce\s+foi\s+convidad[oa]\s+para\s+(realizar|fazer)\s+o\s+teste)", texto_norm))
    if confirmacao and teste and convite_acao_teste:
        # ação explícita de teste ganha
        pass
    elif confirmacao and teste and not convite_acao_teste:
        # só informa que testes existem até data (sem convite de ação explícita) => manter confirmacao
        teste = False

    status = ""
    etapa = ""
    prazo = ""
    data_entrevista = ""
    proximo_passo = ""
    ultimo_retorno = ""
    confianca = "media"

    if rejeicao:
        status, etapa, confianca = "rejeitado", "reprovado", "alta"
        ultimo_retorno = "Retorno recebido: candidatura não selecionada para esta vaga"
        proximo_passo = "Registrar aprendizado e seguir com outras candidaturas"
    elif proposta:
        status, etapa, confianca = "proposta", "proposta", "alta"
        ultimo_retorno = "Recebida proposta/oferta relacionada ao processo seletivo"
        proximo_passo = "Avaliar proposta e responder"
    elif aprovado or admissional:
        status, etapa, confianca = "aprovado", ("admissional" if admissional else "contratado"), "alta"
        ultimo_retorno = "Aprovação/comunicação positiva no processo seletivo" + (" (admissional)" if admissional else "")
        proximo_passo = "Enviar documentos / realizar exame admissional" if admissional else "Confirmar próximos passos da contratação"
    elif entrevista_kw or dinamica:
        status = "entrevista"
        etapa = "dinamica" if dinamica else "entrevista"
        data_entrevista = _extrair_data_entrevista(texto, ref)
        confianca = "alta"
        if data_entrevista:
            ultimo_retorno = f"{'Dinâmica de grupo' if dinamica else 'Entrevista'} agendada para {_fmt_br(data_entrevista)}"
            proximo_passo = f"Participar da {'dinâmica' if dinamica else 'entrevista'} em {_fmt_br(data_entrevista)}"
        else:
            # convite sem data
            ultimo_retorno = f"Convite para {'dinâmica de grupo' if dinamica else 'entrevista'} (aguardando agendamento)"
            proximo_passo = "Escolher horário e agendar a entrevista" if not dinamica else "Confirmar horário da dinâmica"
    elif teste:
        status, etapa, confianca = "teste", "teste", "alta"
        prazo = _extrair_prazo_do_texto(texto, ref)
        ultimo_retorno = "Convite para teste/avaliação online"
        if prazo:
            ultimo_retorno += f" (prazo { _fmt_br(prazo) })"
            proximo_passo = f"Fazer teste/avaliação até {_fmt_br(prazo)}"
        else:
            proximo_passo = "Fazer teste/avaliação online"
    elif em_analise:
        status, etapa, confianca = "em_analise", "triagem", "media"
        ultimo_retorno = "Processo seletivo em análise/triagem"
        proximo_passo = "Aguardar retorno da próxima etapa"
    elif confirmacao:
        status, etapa, confianca = "candidatado", "inscricao", "alta"
        ultimo_retorno = "Candidatura/inscrição confirmada"
        # se o corpo menciona prazo de testes (informativo) capture
        prazo_info = _extrair_prazo_do_texto(texto, ref)
        if prazo_info:
            ultimo_retorno += f" (testes/etapa até {_fmt_br(prazo_info)})"
        proximo_passo = "Aguardar retorno sobre próximas etapas"
    else:
        # ATS conhecido com sinal genérico
        ats_conhecido = plataforma in {"Gupy", "Eureca", "Claro"} or "gupy" in rem_norm or "eureca" in rem_norm
        sinal_generico = bool(re.search(r"(candidatura|processo\s+seletivo|atualizacao|atualizacao\s+do\s+processo)", texto_norm))
        if ats_conhecido and sinal_generico:
            status, etapa, confianca = "em_analise", "triagem", "baixa"
            ultimo_retorno = "Atualização de processo seletivo (detalhe não identificado automaticamente)"
            proximo_passo = "Abrir o e-mail/plataforma e conferir a atualização"
        else:
            return None

    # prazo: só se não foi capturado e é contexto de teste/inscrição com gatilho
    if not prazo and status in {"teste", "candidatado", "nao_candidatado"}:
        prazo = _extrair_prazo_do_texto(texto, ref)

    # se entrevista e extraiu prazo mas não data_entrevista, não confunda
    # (prazo de entrevista geralmente é data_entrevista; já tratado)

    # limpar retorno
    ultimo_retorno = _limpar_texto(ultimo_retorno, 220)

    return {
        "empresa": empresa or "",
        "vaga": vaga or "",
        "link": link or "",
        "status": status,
        "etapa": etapa,
        "prazo": prazo or "",
        "data_entrevista": data_entrevista or "",
        "ultimo_retorno": ultimo_retorno,
        "proximo_passo": proximo_passo or "",
        "plataforma": plataforma or "Outro",
        "confianca": confianca,
    }


# ---------------------------------------------------------------- IMAP read-only

def _imap_since(d: date) -> str:
    return f"{d.day:02d}-{_MESES_IMAP[d.month - 1]}-{d.year}"


def _decode_header_value(msg, name: str) -> str:
    try:
        val = msg.get(name, "")
        if val is None:
            return ""
        # policy=default already decodes; str() is enough
        return str(val)
    except Exception:
        try:
            raw = msg.get(name)
            return str(raw) if raw else ""
        except Exception:
            return ""


def _extrair_texto_email(msg, max_chars: int = 20000) -> str:
    # msg is email.message.EmailMessage (policy default)
    partes = []
    try:
        if msg.is_multipart():
            # prefer text/plain
            for part in msg.walk():
                ctype = (part.get_content_type() or "").lower()
                disp = str(part.get("Content-Disposition") or "").lower()
                if "attachment" in disp:
                    continue
                if ctype == "text/plain":
                    try:
                        txt = part.get_content()
                    except Exception:
                        payload = part.get_payload(decode=True) or b""
                        charset = part.get_content_charset() or "utf-8"
                        txt = payload.decode(charset, errors="replace")
                    if txt:
                        partes.append(str(txt))
            if not partes:
                for part in msg.walk():
                    ctype = (part.get_content_type() or "").lower()
                    disp = str(part.get("Content-Disposition") or "").lower()
                    if "attachment" in disp:
                        continue
                    if ctype == "text/html":
                        try:
                            h = part.get_content()
                        except Exception:
                            payload = part.get_payload(decode=True) or b""
                            charset = part.get_content_charset() or "utf-8"
                            h = payload.decode(charset, errors="replace")
                        h = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", str(h))
                        h = re.sub(r"(?i)<br\s*/?>", "\n", h)
                        h = re.sub(r"(?i)</p>", "\n", h)
                        h = re.sub(r"<[^>]+>", " ", h)
                        h = _html.unescape(h)
                        partes.append(h)
        else:
            ctype = (msg.get_content_type() or "").lower()
            try:
                txt = msg.get_content()
            except Exception:
                payload = msg.get_payload(decode=True) or b""
                charset = msg.get_content_charset() or "utf-8"
                txt = payload.decode(charset, errors="replace")
            txt = str(txt or "")
            if ctype == "text/html":
                txt = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", txt)
                txt = re.sub(r"(?i)<br\s*/?>", "\n", txt)
                txt = re.sub(r"(?i)</p>", "\n", txt)
                txt = re.sub(r"<[^>]+>", " ", txt)
                txt = _html.unescape(txt)
            partes.append(txt)
    except Exception:
        try:
            payload = msg.get_payload(decode=True)
            if isinstance(payload, bytes):
                partes.append(payload.decode("utf-8", errors="replace"))
        except Exception:
            pass
    out = "\n".join(p for p in partes if p).strip()
    if len(out) > max_chars:
        out = out[:max_chars]
    return out


def _imap_fetch_bytes(imap, msg_id: str, query: str) -> bytes:
    mid = str(msg_id).encode("ascii", errors="ignore")
    typ, data = imap.fetch(mid, query)
    raw = b""
    if not data:
        return raw
    for item in data:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray)):
            raw += bytes(item[1])
        elif isinstance(item, (bytes, bytearray)):
            # sometimes response lines
            pass
    return raw


def buscar_emails_radar_imap(
    email_user: str = "",
    email_password: str = "",
    dias: int = 60,
    max_msgs: int = 300,
    timeout: int = 20,
    estado: dict | None = None,
    imap_factory=None,
    max_bytes_msg: int = 150_000,
    hoje=None,
) -> tuple[list[dict], dict]:
    """Lê INBOX em modo 100% somente leitura (`select("INBOX", readonly=True)` + `BODY.PEEK[...]`)."""
    import imaplib
    import email as _email
    import email.policy as _email_policy
    from email.utils import parsedate_to_datetime  # noqa: F401 (used in interpretar)

    estado = estado or {}
    senha = email_password or os.environ.get("EMAIL_PASSWORD", "")
    meta = {
        "imap_usado": False,
        "processados": 0,
        "relevantes": 0,
        "motivo": "",
        "erro": None,
        "uids_vistos_novos": [],
    }
    if not str(senha).strip():
        meta["motivo"] = "EMAIL_PASSWORD ausente no ambiente local"
        return [], meta

    vistos = set(str(x) for x in (estado.get("uids_vistos") or []) if str(x).strip())
    eventos: list[dict] = []
    vistos_novos: list[str] = []
    imap = None
    try:
        imap = imap_factory() if imap_factory is not None else imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=timeout)
        meta["imap_usado"] = True
        user = email_user or os.environ.get("EMAIL_USER") or "lucasbarbosapedro1108@gmail.com"
        imap.login(user, senha)
        imap.select("INBOX", readonly=True)

        ref = _hoje_date(hoje)
        since = _imap_since(ref - timedelta(days=max(1, int(dias))))

        ids: set[int] = set()
        buscas = [
            ("FROM", "gupy"),
            ("FROM", "eureca"),
            ("FROM", "claro"),
            ("SUBJECT", "candidatura"),
        ]
        for campo, valor in buscas:
            try:
                typ, data = imap.search(None, "SINCE", since, campo, valor)
                if not data:
                    continue
                blob = data[0] if isinstance(data, (list, tuple)) else data
                if not blob:
                    continue
                if isinstance(blob, bytes):
                    partes = blob.split()
                elif isinstance(blob, str):
                    partes = blob.split()
                else:
                    partes = []
                for p in partes:
                    try:
                        ids.add(int(p))
                    except Exception:
                        pass
            except Exception:
                continue

        ids_ord = sorted(ids)
        if max_msgs and len(ids_ord) > max_msgs:
            ids_ord = ids_ord[-max_msgs:]

        for msg_id in ids_ord:
            uid_ref = f"seq:{msg_id}"
            if uid_ref in vistos:
                continue

            # header first
            try:
                raw_hdr = _imap_fetch_bytes(imap, str(msg_id), "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID SUBJECT)])")
            except Exception:
                raw_hdr = b""
            meta["processados"] += 1
            vistos_novos.append(uid_ref)
            vistos.add(uid_ref)

            if not raw_hdr:
                continue
            try:
                msg_hdr = _email.message_from_bytes(raw_hdr, policy=_email_policy.default)
            except Exception:
                continue
            assunto = _decode_header_value(msg_hdr, "Subject")
            remetente = _decode_header_value(msg_hdr, "From")
            data_hdr = _decode_header_value(msg_hdr, "Date")
            message_id = _decode_header_value(msg_hdr, "Message-ID")

            assunto_norm = _norm(assunto)
            rem_norm = _norm(remetente)
            candidato = False
            if any(x in rem_norm for x in ("gupy", "eureca", "claro")):
                candidato = True
            if any(k in assunto_norm for k in ("candidatura", "processo seletivo", "estagio", "entrevista", "teste", "inscricao", "avaliacao")):
                candidato = True
            # evita baixar corpo de newsletters óbvias mesmo de ATS
            if candidato and any(re.search(p, assunto_norm) for p in [r"vagas?\s+para\s+voce", r"alerta\s+de\s+vagas?", r"novas\s+vagas?\s+(em|para|de)", r"vagas?\s+recomendad", r"vagas?\s+similares"]):
                if not re.search(r"(sua\s+candidatura|candidatura\s+para|inscricao\s+confirmada|recebemos\s+sua\s+candidatura|status\s+da\s+sua\s+candidatura)", assunto_norm):
                    candidato = False
            if not candidato:
                continue

            # baixa corpo
            try:
                raw_msg = _imap_fetch_bytes(imap, str(msg_id), "(BODY.PEEK[])")
            except Exception:
                raw_msg = b""
            if not raw_msg:
                continue
            if len(raw_msg) > max_bytes_msg:
                raw_msg = raw_msg[:max_bytes_msg]
            try:
                msg_full = _email.message_from_bytes(raw_msg, policy=_email_policy.default)
            except Exception:
                continue
            # prefer values from full msg
            assunto = _decode_header_value(msg_full, "Subject") or assunto
            remetente = _decode_header_value(msg_full, "From") or remetente
            data_hdr = _decode_header_value(msg_full, "Date") or data_hdr
            message_id = _decode_header_value(msg_full, "Message-ID") or message_id
            corpo = _extrair_texto_email(msg_full, max_chars=20000)

            ev = interpretar_email_candidatura(assunto, corpo, remetente, data_hdr, hoje=ref)
            if ev is None:
                continue
            ev["origem"] = "imap-email"
            ev["message_id"] = message_id or ""
            ev["uid_ref"] = uid_ref
            eventos.append(ev)

    except Exception as e:
        meta["erro"] = _sanitize_err(e, senha)
        # mantém progresso parcial
    finally:
        if imap is not None:
            try:
                imap.logout()
            except Exception:
                pass

    meta["uids_vistos_novos"] = vistos_novos
    meta["relevantes"] = len(eventos)
    return eventos, meta


# ---------------------------------------------------------------- dedup e merge

def _url_especifica_vaga(url: str) -> bool:
    """True só para URL de vaga/candidatura/programa específico (não homepage nem busca genérica)."""
    u = (url or "").strip()
    if not u:
        return False
    if not re.match(r"^https?://", u, flags=re.IGNORECASE):
        return False
    try:
        from urllib.parse import urlsplit
        p = urlsplit(u)
    except Exception:
        return False
    path = (p.path or "").strip("/")
    if not path:
        return False
    segmentos = [s for s in path.split("/") if s]
    if not segmentos:
        return False
    genericos = {
        "vagas", "jobs", "job", "job-search", "programas", "carreiras", "carreira",
        "oportunidades", "search", "pt", "en", "br",
    }
    if len(segmentos) == 1:
        seg = segmentos[0].lower()
        if seg in genericos:
            return False
        # slug/id único: só aceita se parecer específico (tem dígito ou hífen e comprimento razoável)
        if len(seg) > 8 and (any(ch.isdigit() for ch in seg) or "-" in seg):
            return True
        return False
    # >=2 segmentos: geralmente específico (ex /jobs/123, /programas/uuid, /vagas/slug)
    # mas cuidado com /pt/jobs? não, isso seria 2 segs e pode ser busca genérica em alguns sites.
    # regra prática: se último segmento é genérico e só 2 segs como /pt/jobs, rejeita
    if len(segmentos) == 2:
        a, b = segmentos[0].lower(), segmentos[1].lower()
        if a in {"pt", "en", "es", "br"} and b in genericos:
            return False
        if b in {"search", "results"}:
            return False
    # caso /jobs/view/123 é 3 segs => True
    return True


def chave_candidatura(item: dict) -> str:
    """Chave estrita e determinística de dedup (ver regras no docstring do módulo)."""
    vaga = str(item.get("vaga") or item.get("titulo") or item.get("cargo") or "")
    empresa = str(item.get("empresa") or "")
    link = str(item.get("link") or item.get("url") or "")
    empresa_n = _norm(empresa)
    titulo_n = _norm(vaga)
    link_l = link.lower()

    # Claro 2027
    claro_id = "01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2"
    if (claro_id in link_l) or ("vembrilharaqui" in link_l) or (
        "claro" in empresa_n and ("2027" in titulo_n or "programa de estagio" in titulo_n)
    ):
        return "claro-estagio-2027"

    if _url_especifica_vaga(link):
        return "url:" + db.url_canonica(link)

    eq = db.chave_equivalencia(vaga, empresa)
    if eq:
        return "eq:" + eq

    base = f"{empresa_n}|{titulo_n}|{db.url_canonica(link)}"
    return "raw:" + hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]


def _id_estavel(chave: str) -> str:
    return "app-" + hashlib.sha256(chave.encode("utf-8")).hexdigest()[:10]


def _normalizar_item_base(novo: dict, hoje=None, *, para_novo: bool) -> dict:
    hoje_d = _hoje_date(hoje)
    agora = _agora_iso(hoje)
    # aceita aliases de entrada
    vaga = str(novo.get("vaga") or novo.get("titulo") or novo.get("cargo") or "").strip()
    empresa = str(novo.get("empresa") or novo.get("company") or "").strip()
    link_raw = str(novo.get("link") or novo.get("url") or "").strip()
    # limpa link: se for URL específica, canônica; senão mantém como está (mas canônica não estraga)
    if link_raw:
        try:
            link = db.url_canonica(link_raw) if re.match(r"^https?://", link_raw, flags=re.IGNORECASE) else link_raw
        except Exception:
            link = link_raw
    else:
        link = ""

    status = normalizar_status(str(novo.get("status") or ""))
    etapa = normalizar_etapa(str(novo.get("etapa") or ""))
    if not status and etapa:
        status = ETAPA_PARA_STATUS.get(etapa, "")
    if not etapa and status:
        etapa = STATUS_PARA_ETAPA.get(status, "")
    if para_novo and not status:
        # default para novo
        status = "candidatado"
        if not etapa:
            etapa = STATUS_PARA_ETAPA.get(status, "inscricao")
    if status and not etapa:
        etapa = STATUS_PARA_ETAPA.get(status, "")

    prazo = normalizar_data_iso(novo.get("prazo"), hoje=hoje_d)
    data_entrevista = _normalizar_data_hora(novo.get("data_entrevista"), hoje_d)
    ultimo_retorno = _limpar_texto(novo.get("ultimo_retorno") or novo.get("retorno") or "", 300)
    proximo_passo = _limpar_texto(novo.get("proximo_passo") or "", 300)
    notas = str(novo.get("notas") or "")
    origem = str(novo.get("origem") or novo.get("source") or "").strip()
    plataforma = str(novo.get("plataforma") or "").strip()
    if not plataforma:
        link_l = link.lower()
        emp_n = _norm(empresa)
        if "01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2" in link_l or "vembrilharaqui" in link_l or (emp_n == "claro" and ("2027" in _norm(vaga) or "programa de estagio" in _norm(vaga))):
            plataforma = "Claro"
        elif "gupy" in link_l or "gupy" in _norm(origem):
            plataforma = "Gupy"
        elif "eureca" in link_l:
            plataforma = "Eureca"
        elif plataforma == "":
            plataforma = "Outro" if (link or empresa or vaga) else ""

    item = {}
    # preserva campos extras úteis do novo (local/modalidade/score/data_candidatura etc.)
    for k, v in novo.items():
        if k in {"titulo", "cargo", "url", "retorno", "company", "source"}:
            continue
        item[k] = v
    item["vaga"] = vaga
    item["empresa"] = empresa or ("N/A" if para_novo else "")
    item["link"] = link
    item["status"] = status or ("candidatado" if para_novo else "")
    item["etapa"] = etapa or (STATUS_PARA_ETAPA.get(item["status"], "") if item["status"] else "")
    item["prazo"] = prazo
    item["data_entrevista"] = data_entrevista
    item["ultimo_retorno"] = ultimo_retorno
    item["proximo_passo"] = proximo_passo
    item["notas"] = notas
    item["origem"] = origem or ("radar" if para_novo else "")
    item["plataforma"] = plataforma
    if para_novo:
        item.setdefault("data_candidatura", hoje_d.isoformat())
        item.setdefault("data_atualizacao", agora)
        item.setdefault("score", 0)
    # normaliza id/historico depois
    return item


def _normalizar_data_hora(valor, hoje=None) -> str:
    if valor is None:
        return ""
    s = str(valor).strip()
    if not s:
        return ""
    ref = _hoje_date(hoje)
    # ISO datetime
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})", s)
    if m:
        try:
            d = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)))
            return d.strftime("%Y-%m-%dT%H:%M")
        except ValueError:
            pass
    # ISO date only
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", s)
    if m:
        return normalizar_data_iso(s, ref)
    # DD/MM/YYYY HH:MM or DD/MM/YYYY às HHhMM
    m = re.match(r"^(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?(?:\s*,?\s*(?:[àa]s?\s*|às\s*)?(\d{1,2})[:hH](\d{2})?)?$", s)
    if m:
        dd, mm = int(m.group(1)), int(m.group(2))
        yy = int(m.group(3)) if m.group(3) else None
        hh = m.group(4)
        mi = m.group(5)
        if yy is None:
            # sem ano
            try:
                cand = date(ref.year, mm, dd)
            except ValueError:
                return ""
            if cand < (ref - timedelta(days=7)):
                try:
                    cand = date(ref.year + 1, mm, dd)
                except ValueError:
                    return ""
            d_iso = cand.isoformat()
        else:
            if yy < 100:
                yy += 2000
            try:
                d_iso = date(yy, mm, dd).isoformat()
            except ValueError:
                return ""
        if hh is not None:
            hhi = int(hh)
            mmi = int(mi) if mi is not None else 0
            if 0 <= hhi <= 23 and 0 <= mmi <= 59:
                return f"{d_iso}T{hhi:02d}:{mmi:02d}"
        return d_iso
    # DD de mês ...
    m = re.match(r"^(\d{1,2})\s+de\s+([A-Za-zçÇáéíóúãõâêô]+)(?:\s+de\s+(\d{4}))?(?:\s*,?\s*(?:[àa]s?\s*|às\s*)?(\d{1,2})[:hH](\d{2})?)?$", s, flags=re.IGNORECASE)
    if m:
        dd = int(m.group(1))
        mes_nome = _norm(m.group(2))
        yy = int(m.group(3)) if m.group(3) else None
        hh = m.group(4)
        mi = m.group(5)
        mmn = _MESES_PT.get(mes_nome)
        if not mmn:
            return ""
        if yy is None:
            try:
                cand = date(ref.year, mmn, dd)
            except ValueError:
                return ""
            if cand < (ref - timedelta(days=7)):
                try:
                    cand = date(ref.year + 1, mmn, dd)
                except ValueError:
                    return ""
            d_iso = cand.isoformat()
        else:
            try:
                d_iso = date(yy, mmn, dd).isoformat()
            except ValueError:
                return ""
        if hh is not None:
            hhi = int(hh)
            mmi = int(mi) if mi is not None else 0
            if 0 <= hhi <= 23 and 0 <= mmi <= 59:
                return f"{d_iso}T{hhi:02d}:{mmi:02d}"
        return d_iso
    # fallback date only
    d = normalizar_data_iso(s, ref)
    return d


def _historia_append(item: dict, tipo: str, texto: str, hoje=None) -> None:
    hist = item.get("historico")
    if not isinstance(hist, list):
        hist = []
    hist = [dict(x) for x in hist if isinstance(x, dict)]
    hist.append({"data": _agora_iso(hoje), "tipo": str(tipo), "texto": _limpar_texto(texto, 220)})
    if len(hist) > 20:
        hist = hist[-20:]
    item["historico"] = hist


def _mesmo_item_existente(existente: dict, novo_norm: dict, chave_novo: str) -> bool:
    chave_exist = chave_candidatura(existente)
    # chave match (including claro)
    if chave_exist == chave_novo:
        return True
    # id match
    id_exist = str(existente.get("id") or "").strip()
    id_novo = str(novo_norm.get("id") or "").strip()
    if id_exist and id_novo and id_exist == id_novo:
        # allow id match unless it's a spurious collision; ids are derived from key so rare
        return True
    # URL específica canônica igual
    link_exist = str(existente.get("link") or existente.get("url") or "")
    link_novo = str(novo_norm.get("link") or "")
    if link_exist and link_novo and _url_especifica_vaga(link_exist) and _url_especifica_vaga(link_novo):
        if db.url_canonica(link_exist) == db.url_canonica(link_novo):
            return True
    return False


def mesclar_candidatura(
    apps: list[dict],
    novo: dict,
    hoje=None,
    permitir_regressao: bool = False,
) -> tuple[list[dict], str]:
    """Mescla um item em `apps` (devolve `(lista_nova, acao)` com acao em 'adicionado'|'atualizado'|'sem_mudanca')."""
    hoje_d = _hoje_date(hoje)
    agora = _agora_iso(hoje)
    novo_norm = _normalizar_item_base(novo, hoje=hoje_d, para_novo=True)
    chave = chave_candidatura(novo_norm)
    novo_norm["id"] = str(novo_norm.get("id") or _id_estavel(chave))

    # encontra existente
    idx = None
    for i, app in enumerate(apps or []):
        if not isinstance(app, dict):
            continue
        if _mesmo_item_existente(app, novo_norm, chave):
            idx = i
            break

    if idx is None:
        item = dict(novo_norm)
        # defaults finais
        if not item.get("empresa"):
            item["empresa"] = "N/A"
        if not item.get("status"):
            item["status"] = "candidatado"
        if not item.get("etapa"):
            item["etapa"] = STATUS_PARA_ETAPA.get(item["status"], "inscricao")
        item["id"] = _id_estavel(chave_candidatura(item))
        item.setdefault("data_candidatura", hoje_d.isoformat())
        item["data_atualizacao"] = agora
        if not isinstance(item.get("historico"), list):
            item["historico"] = []
        if not item["historico"]:
            _historia_append(item, "criacao", f"Registrado no radar ({item.get('origem') or 'radar'})", hoje=hoje_d)
        # limpa aliases residuais
        for k in ("titulo", "cargo", "url", "retorno", "company", "source"):
            item.pop(k, None)
        nova_lista = [dict(x) for x in (apps or []) if isinstance(x, dict)]
        nova_lista.append(item)
        return nova_lista, "adicionado"

    # merge em existente
    existente = dict(apps[idx])
    antes = json.dumps(existente, ensure_ascii=False, sort_keys=True)

    # campos que preservamos
    notas_exist = str(existente.get("notas") or "")
    data_cand_exist = str(existente.get("data_candidatura") or "").strip()
    data_atual_exist = str(existente.get("data_atualizacao") or "").strip()
    historico_exist = existente.get("historico") if isinstance(existente.get("historico"), list) else []
    id_exist = str(existente.get("id") or "").strip()

    # status/etapa
    status_atual = normalizar_status(str(existente.get("status") or "")) or str(existente.get("status") or "")
    etapa_atual = normalizar_etapa(str(existente.get("etapa") or "")) or str(existente.get("etapa") or "")
    status_novo = normalizar_status(str(novo_norm.get("status") or ""))
    etapa_nova = normalizar_etapa(str(novo_norm.get("etapa") or ""))

    status_final = status_atual or "nao_candidatado"
    etapa_final = etapa_atual or STATUS_PARA_ETAPA.get(status_final, "inscricao")
    status_avancou = False
    etapa_avancou = False

    # aplica status
    if status_novo:
        if permitir_regressao:
            if status_novo != status_final:
                status_avancou = STATUS_RANK.get(status_novo, 0) > STATUS_RANK.get(status_final, 0)
                status_final = status_novo
        else:
            if status_final in STATUS_TERMINAIS:
                # não rebaixa terminal
                pass
            elif status_novo in STATUS_TERMINAIS:
                status_avancou = True
                status_final = status_novo
            else:
                r_novo = STATUS_RANK.get(status_novo, 0)
                r_atual = STATUS_RANK.get(status_final, 0)
                if r_novo > r_atual:
                    status_avancou = True
                    status_final = status_novo
                # se menor ou igual, mantém

    # aplica etapa
    etapa_explicita = bool(novo_norm.get("etapa")) and (normalizar_etapa(str(novo_norm.get("etapa"))) in ETAPAS_FUNIL)
    if etapa_nova:
        if permitir_regressao:
            if etapa_nova != etapa_final:
                etapa_avancou = ETAPA_RANK.get(etapa_nova, 0) > ETAPA_RANK.get(etapa_final, 0)
                etapa_final = etapa_nova
        else:
            # não regride etapa se status terminal
            if status_final in STATUS_TERMINAIS and status_atual in STATUS_TERMINAIS:
                # terminal mantém etapa terminal correspondente
                etapa_final = STATUS_PARA_ETAPA.get(status_final, etapa_final)
            else:
                r_novo_e = ETAPA_RANK.get(etapa_nova, 0)
                r_atual_e = ETAPA_RANK.get(etapa_final, 0)
                if r_novo_e > r_atual_e:
                    etapa_avancou = True
                    etapa_final = etapa_nova
                elif etapa_explicita and status_avancou:
                    # se status avançou e etapa explicita é coerente, aceita mesmo se rank não maior? não, mantém regra.
                    pass
                # se menor e não permitir_regressao: mantém

    # coerência status/etapa
    if status_avancou and not etapa_explicita:
        etapa_final = STATUS_PARA_ETAPA.get(status_final, etapa_final)
    # se status final é terminal, alinhar etapa terminal
    if status_final == "rejeitado" and ETAPA_RANK.get(etapa_final, 0) != 99 and not permitir_regressao:
        # se veio de evento de rejeição (status avançou para rejeitado terminal? rejeitado é terminal)
        if status_novo == "rejeitado":
            etapa_final = "reprovado"
    if status_final == "aprovado" and status_novo == "aprovado" and etapa_nova in {"admissional", "contratado"}:
        etapa_final = etapa_nova
    elif status_final == "aprovado" and not etapa_explicita and status_avancou:
        etapa_final = STATUS_PARA_ETAPA.get(status_final, "contratado")

    # prazo
    prazo_atual = normalizar_data_iso(existente.get("prazo"), hoje=hoje_d) or str(existente.get("prazo") or "")
    prazo_novo = normalizar_data_iso(novo_norm.get("prazo"), hoje=hoje_d)
    prazo_final = prazo_atual
    if prazo_novo:
        prazo_final = prazo_novo
    elif (status_avancou or etapa_avancou) and not prazo_novo:
        prazo_final = ""
    # rejeitado limpa prazo se não veio novo
    if status_final == "rejeitado" and not prazo_novo and not permitir_regressao:
        prazo_final = ""

    # data_entrevista
    de_atual = _normalizar_data_hora(existente.get("data_entrevista"), hoje=hoje_d) or str(existente.get("data_entrevista") or "")
    de_novo = _normalizar_data_hora(novo_norm.get("data_entrevista"), hoje=hoje_d)
    de_final = de_atual
    if de_novo:
        de_final = de_novo
    elif status_avancou and status_final in {"proposta", "aprovado", "rejeitado"} and not de_novo:
        de_final = ""
    if status_final == "rejeitado" and not de_novo and not permitir_regressao:
        de_final = ""

    # campos textuais
    ultimo_retorno = str(existente.get("ultimo_retorno") or "")
    if str(novo_norm.get("ultimo_retorno") or "").strip():
        ultimo_retorno = _limpar_texto(novo_norm.get("ultimo_retorno"), 300)
    proximo_passo = str(existente.get("proximo_passo") or "")
    if str(novo_norm.get("proximo_passo") or "").strip():
        proximo_passo = _limpar_texto(novo_norm.get("proximo_passo"), 300)

    # notas: preserva se existente não-vazio
    notas_final = notas_exist
    notas_novo = str(novo_norm.get("notas") or "")
    if not notas_exist and notas_novo:
        notas_final = notas_novo
    elif permitir_regressao and "notas" in novo and notas_novo != notas_exist:
        # manual pode atualizar notas (inclusive limpar? manual usa atualizar_candidatura_manual)
        # aqui no merge normal não sobrescreve
        notas_final = notas_exist

    # montar item final
    item = dict(existente)
    # atualiza campos básicos se vierem
    if str(novo_norm.get("vaga") or "").strip():
        item["vaga"] = str(novo_norm.get("vaga")).strip()
    if str(novo_norm.get("empresa") or "").strip() and str(novo_norm.get("empresa")).strip() != "N/A":
        item["empresa"] = str(novo_norm.get("empresa")).strip()
    elif not str(item.get("empresa") or "").strip():
        item["empresa"] = str(novo_norm.get("empresa") or "N/A")
    if str(novo_norm.get("link") or "").strip():
        item["link"] = str(novo_norm.get("link")).strip()
    if str(novo_norm.get("plataforma") or "").strip():
        item["plataforma"] = str(novo_norm.get("plataforma")).strip()
    if str(novo_norm.get("origem") or "").strip() and not str(item.get("origem") or "").strip():
        item["origem"] = str(novo_norm.get("origem")).strip()

    item["status"] = status_final
    item["etapa"] = etapa_final
    item["prazo"] = prazo_final
    item["data_entrevista"] = de_final
    item["ultimo_retorno"] = ultimo_retorno
    item["proximo_passo"] = proximo_passo
    item["notas"] = notas_final
    item["data_candidatura"] = data_cand_exist or str(existente.get("data_candidatura") or "") or hoje_d.isoformat()
    # preserva campos úteis (inclui distancia para métricas semanais pedidas pelo Lucas)
    for k in ("score", "local", "modalidade", "distancia"):
        if k in novo_norm and novo_norm.get(k) not in (None, ""):
            item[k] = novo_norm[k]
        elif k in existente:
            item[k] = existente[k]

    item["id"] = id_exist or _id_estavel(chave_candidatura(item))

    # limpa aliases
    for k in ("titulo", "cargo", "url", "retorno", "company", "source"):
        item.pop(k, None)

    depois_base = json.dumps({k: v for k, v in item.items() if k not in {"data_atualizacao", "historico"}}, ensure_ascii=False, sort_keys=True)
    antes_base = json.dumps({k: v for k, v in existente.items() if k not in {"data_atualizacao", "historico"}}, ensure_ascii=False, sort_keys=True)

    mudou = depois_base != antes_base
    if mudou:
        item["data_atualizacao"] = agora
        hist = historico_exist[:] if isinstance(historico_exist, list) else []
        item["historico"] = [dict(x) for x in hist if isinstance(x, dict)]
        mudancas = []
        if status_final != (normalizar_status(str(existente.get("status") or "")) or str(existente.get("status") or "")):
            mudancas.append(f"status: {existente.get('status')} -> {status_final}")
        if etapa_final != (normalizar_etapa(str(existente.get("etapa") or "")) or str(existente.get("etapa") or "")):
            mudancas.append(f"etapa: {existente.get('etapa')} -> {etapa_final}")
        if prazo_final != prazo_atual:
            mudancas.append(f"prazo: {prazo_atual or '-'} -> {prazo_final or '-'}")
        if de_final != de_atual:
            mudancas.append(f"data_entrevista: {de_atual or '-'} -> {de_final or '-'}")
        if ultimo_retorno != str(existente.get("ultimo_retorno") or ""):
            mudancas.append("ultimo_retorno atualizado")
        if proximo_passo != str(existente.get("proximo_passo") or ""):
            mudancas.append("proximo_passo atualizado")
        if not mudancas:
            mudancas.append("dados atualizados")
        _historia_append(item, "atualizacao", "; ".join(mudancas), hoje=hoje_d)
    else:
        # sem mudança: preserva data_atualizacao e historico exatamente
        item["data_atualizacao"] = data_atual_exist or str(existente.get("data_atualizacao") or "")
        item["historico"] = historico_exist

    nova_lista = [dict(x) for x in (apps or []) if isinstance(x, dict)]
    nova_lista[idx] = item
    return nova_lista, ("atualizado" if mudou else "sem_mudanca")


def seed_claro_2027(apps: list[dict], hoje=None) -> tuple[list[dict], str]:
    """Garante presença do Programa de Estágio Claro 2027 (se ausente, insere com status `nao_candidatado`)."""
    hoje_d = _hoje_date(hoje)
    for i, app in enumerate(apps or []):
        if not isinstance(app, dict):
            continue
        if chave_candidatura(app) == "claro-estagio-2027":
            # completa só id/plataforma se faltarem
            mudou = False
            novo = dict(app)
            chave = "claro-estagio-2027"
            if not str(novo.get("id") or "").strip():
                novo["id"] = _id_estavel(chave)
                mudou = True
            if not str(novo.get("plataforma") or "").strip():
                novo["plataforma"] = "Claro"
                mudou = True
            if not str(novo.get("link") or "").strip():
                novo["link"] = CLARO_2027["link"]
                mudou = True
            if mudou:
                nova_lista = [dict(x) for x in (apps or []) if isinstance(x, dict)]
                nova_lista[i] = novo
                return nova_lista, "atualizado"
            return [dict(x) for x in (apps or []) if isinstance(x, dict)], "sem_mudanca"

    # inserir
    item = dict(CLARO_2027)
    item["id"] = _id_estavel("claro-estagio-2027")
    item["data_candidatura"] = hoje_d.isoformat()
    item["data_atualizacao"] = _agora_iso(hoje_d)
    item["origem"] = "seed"
    item["ultimo_retorno"] = ""
    item["notas"] = str(item.get("notas") or "")
    item["historico"] = []
    _historia_append(item, "criacao", "Programa Claro 2027 registrado no radar (seed oficial)", hoje=hoje_d)
    nova_lista = [dict(x) for x in (apps or []) if isinstance(x, dict)]
    nova_lista.append(item)
    return nova_lista, "adicionado"


def importar_de_json(caminho, hoje=None, permitir_regressao: bool = False) -> tuple[list[dict], dict]:
    """Lê JSON externo da Muse/manual e normaliza para lista de itens prontos para `mesclar_candidatura`."""
    path = Path(caminho)
    meta = {"lido": False, "total": 0, "meta_gupy": None, "erro": "", "caminho": str(path)}
    try:
        dados = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        meta["erro"] = f"{type(e).__name__}: {e}"
        return [], meta

    itens_raw = None
    if isinstance(dados, list):
        itens_raw = dados
    elif isinstance(dados, dict):
        for k in ("candidaturas", "itens", "items", "apps"):
            if isinstance(dados.get(k), list):
                itens_raw = dados.get(k)
                break
        if itens_raw is None:
            # talvez dict único
            if any(k in dados for k in ("vaga", "empresa", "link", "titulo", "cargo")):
                itens_raw = [dados]
            else:
                itens_raw = []
        mg = dados.get("meta_gupy")
        try:
            if mg is not None:
                meta["meta_gupy"] = int(mg)
        except Exception:
            pass
    else:
        itens_raw = []

    itens = []
    for raw in itens_raw or []:
        if not isinstance(raw, dict):
            continue
        # normaliza aliases para o formato esperado por mesclar_candidatura
        n = dict(raw)
        if "cargo" in n and not n.get("vaga"):
            n["vaga"] = n.get("cargo")
        if "titulo" in n and not n.get("vaga"):
            n["vaga"] = n.get("titulo")
        if "company" in n and not n.get("empresa"):
            n["empresa"] = n.get("company")
        if "url" in n and not n.get("link"):
            n["link"] = n.get("url")
        if "retorno" in n and not n.get("ultimo_retorno"):
            n["ultimo_retorno"] = n.get("retorno")
        # infere plataforma
        link = str(n.get("link") or n.get("url") or "")
        origem = str(n.get("origem") or n.get("fonte") or "")
        if not n.get("plataforma"):
            if "gupy" in link.lower() or "gupy" in _norm(origem) or "gupy" in _norm(str(n.get("fonte") or "")):
                n["plataforma"] = "Gupy"
            elif "eureca" in link.lower() or "vembrilharaqui" in link.lower():
                n["plataforma"] = "Claro" if ("claro" in _norm(str(n.get("empresa") or "")) or "claro" in _norm(str(n.get("vaga") or "")) or "vembrilharaqui" in link.lower()) else "Eureca"
        if not n.get("origem"):
            n["origem"] = "import-json"
        # normaliza data_entrevista/prazo aceitando DD/MM/YYYY
        if n.get("prazo"):
            n["prazo"] = normalizar_data_iso(n.get("prazo"), hoje=hoje) or str(n.get("prazo") or "")
        if n.get("data_entrevista"):
            n["data_entrevista"] = _normalizar_data_hora(n.get("data_entrevista"), hoje=hoje) or str(n.get("data_entrevista") or "")
        itens.append(n)

    meta["lido"] = True
    meta["total"] = len(itens)
    return itens, meta


def atualizar_candidatura_manual(
    identificador: str,
    status: str | None = None,
    etapa: str | None = None,
    prazo: str | None = None,
    data_entrevista: str | None = None,
    ultimo_retorno: str | None = None,
    proximo_passo: str | None = None,
    notas: str | None = None,
    apps_path=None,
    permitir_regressao: bool = True,
) -> dict | None:
    """Atualização explícita (UI/CLI do Lucas): encontra por `id` ou `chave_candidatura` exata."""
    apps = carregar_apps(apps_path)
    ident = str(identificador or "").strip()
    if not ident:
        return None
    idx = None
    for i, app in enumerate(apps):
        if not isinstance(app, dict):
            continue
        if str(app.get("id") or "").strip() == ident or chave_candidatura(app) == ident:
            idx = i
            break
    if idx is None:
        return None

    item = dict(apps[idx])
    antes = dict(item)
    hoje_d = _hoje_date()
    agora = _agora_iso(hoje_d)

    status_atual = normalizar_status(str(item.get("status") or "")) or str(item.get("status") or "")
    etapa_atual = normalizar_etapa(str(item.get("etapa") or "")) or str(item.get("etapa") or "")

    novo_status = normalizar_status(status) if status is not None else None
    nova_etapa = normalizar_etapa(etapa) if etapa is not None else None

    if status is not None and novo_status == "" and str(status).strip() == "":
        novo_status = None
    if etapa is not None and nova_etapa == "" and str(etapa).strip() == "":
        nova_etapa = None

    if novo_status:
        if permitir_regressao or STATUS_RANK.get(novo_status, 0) >= STATUS_RANK.get(status_atual, 0) or novo_status in STATUS_TERMINAIS or status_atual not in STATUS_TERMINAIS:
            # manual permite; se não permitir, ainda bloqueia terminal/regressão
            if permitir_regressao or not (status_atual in STATUS_TERMINAIS and novo_status not in STATUS_TERMINAIS) and not (STATUS_RANK.get(novo_status, 0) < STATUS_RANK.get(status_atual, 0) and status_atual not in STATUS_TERMINAIS):
                item["status"] = novo_status
                status_atual = novo_status
                if etapa is None:
                    item["etapa"] = STATUS_PARA_ETAPA.get(novo_status, etapa_atual)
                    etapa_atual = item["etapa"]

    if nova_etapa:
        # se etapa informada e status None, ajusta status via ETAPA_PARA_STATUS com exceção
        if status is None:
            if not (status_atual == "nao_candidatado" and nova_etapa == "inscricao"):
                item["status"] = ETAPA_PARA_STATUS.get(nova_etapa, status_atual)
                status_atual = item["status"]
        item["etapa"] = nova_etapa
        etapa_atual = nova_etapa

    if prazo is not None:
        if str(prazo).strip() == "":
            item["prazo"] = ""
        else:
            item["prazo"] = normalizar_data_iso(prazo, hoje=hoje_d) or str(prazo).strip()
    if data_entrevista is not None:
        if str(data_entrevista).strip() == "":
            item["data_entrevista"] = ""
        else:
            item["data_entrevista"] = _normalizar_data_hora(data_entrevista, hoje=hoje_d) or str(data_entrevista).strip()
    if ultimo_retorno is not None:
        item["ultimo_retorno"] = _limpar_texto(ultimo_retorno, 300)
    if proximo_passo is not None:
        item["proximo_passo"] = _limpar_texto(proximo_passo, 300)
    if notas is not None:
        item["notas"] = str(notas)

    item["id"] = str(item.get("id") or _id_estavel(chave_candidatura(item)))
    item["data_atualizacao"] = agora
    if not isinstance(item.get("historico"), list):
        item["historico"] = []
    mudancas = []
    for campo in ("status", "etapa", "prazo", "data_entrevista", "ultimo_retorno", "proximo_passo", "notas"):
        if str(antes.get(campo) or "") != str(item.get(campo) or ""):
            mudancas.append(campo)
    if mudancas:
        _historia_append(item, "manual", "Atualização manual: " + ", ".join(mudancas), hoje=hoje_d)
    else:
        # sem mudança real, não polui histórico nem altera data_atualizacao
        item["data_atualizacao"] = str(antes.get("data_atualizacao") or agora)
        item["historico"] = antes.get("historico") if isinstance(antes.get("historico"), list) else item["historico"]

    apps[idx] = item
    salvar_apps(apps, apps_path)
    return item


def resumo_funil(apps: list[dict], meta_gupy: int = META_GUPY_PADRAO, hoje=None) -> dict:
    """Resumo agregado para UI, nota e e-mail."""
    hoje_d = _hoje_date(hoje)
    apps = [a for a in (apps or []) if isinstance(a, dict)]
    por_status: dict[str, int] = {}
    por_etapa: dict[str, int] = {}
    gupy = 0
    claro = None
    proximos = []
    for app in apps:
        st = normalizar_status(str(app.get("status") or "")) or str(app.get("status") or "")
        et = normalizar_etapa(str(app.get("etapa") or "")) or str(app.get("etapa") or "")
        por_status[st] = por_status.get(st, 0) + 1
        if et:
            por_etapa[et] = por_etapa.get(et, 0) + 1
        link = str(app.get("link") or "")
        plat = _norm(str(app.get("plataforma") or ""))
        origem = _norm(str(app.get("origem") or ""))
        if plat == "gupy" or "gupy" in origem or "gupy.io" in link.lower():
            gupy += 1
        if chave_candidatura(app) == "claro-estagio-2027":
            claro = dict(app)
        # próximos prazos
        if st not in STATUS_TERMINAIS:
            ref = str(app.get("data_entrevista") or "").strip() or str(app.get("prazo") or "").strip()
            ref_iso = normalizar_data_iso(ref, hoje=hoje_d) or (ref[:10] if _iso_valida(ref[:10]) else "")
            if ref_iso:
                try:
                    d = date.fromisoformat(ref_iso[:10])
                    if d >= hoje_d - timedelta(days=7):
                        proximos.append({
                            "vaga": str(app.get("vaga") or ""),
                            "empresa": str(app.get("empresa") or ""),
                            "prazo": str(app.get("prazo") or ""),
                            "data_entrevista": str(app.get("data_entrevista") or ""),
                            "status": st,
                            "etapa": et,
                            "_d": d.isoformat(),
                        })
                except Exception:
                    pass
    proximos.sort(key=lambda x: (x.get("_d") or "9999-99-99", x.get("empresa") or ""))
    for p in proximos:
        p.pop("_d", None)
    ativas = sum(1 for a in apps if (normalizar_status(str(a.get("status") or "")) or str(a.get("status") or "")) != "rejeitado")
    return {
        "total": len(apps),
        "ativas": ativas,
        "por_status": por_status,
        "por_etapa": por_etapa,
        "gupy_identificadas": gupy,
        "meta_gupy": int(meta_gupy or META_GUPY_PADRAO),
        "claro": claro,
        "proximos_prazos": proximos[:5],
    }


def _alerta_obj(app: dict, tipo: str, severidade: str, faixa: str, dias_restantes, mensagem: str, prazo_ref: str, hoje=None) -> dict:
    app_id = str(app.get("id") or _id_estavel(chave_candidatura(app)))
    chave = hashlib.sha256(f"{app_id}|{tipo}|{prazo_ref}:{faixa}".encode("utf-8")).hexdigest()[:16]
    return {
        "chave": chave,
        "tipo": tipo,
        "severidade": severidade,
        "faixa": faixa,
        "candidatura_id": app_id,
        "vaga": str(app.get("vaga") or ""),
        "empresa": str(app.get("empresa") or ""),
        "prazo": str(app.get("prazo") or ""),
        "data_entrevista": str(app.get("data_entrevista") or ""),
        "dias_restantes": dias_restantes,
        "mensagem": mensagem,
        "link": str(app.get("link") or ""),
    }


def gerar_alertas(apps: list[dict], hoje=None) -> list[dict]:
    """Gera alertas atuais de prazo/teste/entrevista (determinístico, sem estado externo)."""
    hoje_d = _hoje_date(hoje)
    alertas: list[dict] = []
    for app in (apps or []):
        if not isinstance(app, dict):
            continue
        status = normalizar_status(str(app.get("status") or "")) or str(app.get("status") or "")
        etapa = normalizar_etapa(str(app.get("etapa") or "")) or str(app.get("etapa") or "")
        vaga = str(app.get("vaga") or "Vaga")
        empresa = str(app.get("empresa") or "Empresa")
        prazo = normalizar_data_iso(app.get("prazo"), hoje=hoje_d) or str(app.get("prazo") or "")
        de = _normalizar_data_hora(app.get("data_entrevista"), hoje=hoje_d) or str(app.get("data_entrevista") or "")

        # entrevista tem prioridade
        entrevista_ref = None
        if de:
            entrevista_ref = de
        elif (status == "entrevista" or etapa in {"entrevista", "dinamica"}) and prazo:
            entrevista_ref = prazo

        if entrevista_ref:
            ref_date_str = entrevista_ref[:10]
            try:
                dref = date.fromisoformat(ref_date_str)
            except Exception:
                dref = None
            if dref is not None:
                dias = (dref - hoje_d).days
                if dias >= 0:
                    if dias == 0:
                        faixa, sev = "hoje", "critico"
                        quando = "hoje"
                    elif dias == 1:
                        faixa, sev = "1d", "critico"
                        quando = "amanhã"
                    elif dias <= 3:
                        faixa, sev = "3d", "alto"
                        quando = f"em {dias} dia(s)"
                    elif dias <= 7:
                        faixa, sev = "7d", "atencao"
                        quando = f"em {dias} dia(s)"
                    else:
                        faixa, sev = "agendado", "info"
                        quando = f"em {dias} dia(s)"
                    hora_fmt = ""
                    if "T" in entrevista_ref and len(entrevista_ref) >= 16:
                        hora_fmt = " às " + entrevista_ref[11:16]
                    msg = f"🎤 Entrevista — {empresa} ({vaga}): {quando} ({_fmt_br(ref_date_str)}{hora_fmt})"
                    alertas.append(_alerta_obj(app, "entrevista", sev, faixa, dias, msg, entrevista_ref, hoje=hoje_d))
                # passado: sem alerta
            continue

        # prazo/teste
        if status in STATUS_TERMINAIS:
            continue
        if not prazo or not _iso_valida(prazo):
            # Etapa de teste liberada sem prazo informado: alerta único por candidatura (chave estável,
            # então `filtrar_alertas_novos` só notifica externamente 1x até mudar de etapa/status).
            if status == "teste":
                prox = _celula(str(app.get("proximo_passo") or "").strip(), 90)
                msg = f"📝 Teste liberado — {empresa} ({vaga})"
                if prox:
                    msg += f" · {prox}"
                alertas.append(_alerta_obj(app, "teste", "alto", "liberado", None, msg, "teste-liberado", hoje=hoje_d))
            continue
        try:
            dp = date.fromisoformat(prazo[:10])
        except Exception:
            continue
        dias = (dp - hoje_d).days
        tipo = "teste" if (status == "teste" or etapa == "teste") else "prazo"
        rotulo = "Teste" if tipo == "teste" else "Prazo"

        alerta = None
        if dias < -7:
            alerta = None
        elif -7 <= dias <= -1:
            msg = f"⏰ {rotulo} vencido há {abs(dias)} dia(s) — {empresa} ({vaga}) — verificar se ainda é possível enviar"
            alerta = _alerta_obj(app, tipo, "atencao", "vencido", dias, msg, prazo, hoje=hoje_d)
        elif dias == 0:
            prefix = "📝" if tipo == "teste" else "🔥"
            msg = f"{prefix} {rotulo} hoje — {empresa} ({vaga}) ({_fmt_br(prazo)})"
            alerta = _alerta_obj(app, tipo, "critico", "hoje", dias, msg, prazo, hoje=hoje_d)
        elif dias == 1:
            prefix = "📝" if tipo == "teste" else "🔥"
            msg = f"{prefix} {rotulo} amanhã — {empresa} ({vaga}) ({_fmt_br(prazo)})"
            alerta = _alerta_obj(app, tipo, "critico", "1d", dias, msg, prazo, hoje=hoje_d)
        elif 2 <= dias <= 3:
            prefix = "📝" if tipo == "teste" else "⚠️"
            msg = f"{prefix} {rotulo} em {dias} dia(s) — {empresa} ({vaga}) ({_fmt_br(prazo)})"
            alerta = _alerta_obj(app, tipo, "alto", "3d", dias, msg, prazo, hoje=hoje_d)
        elif 4 <= dias <= 7:
            prefix = "📝" if tipo == "teste" else "📅"
            msg = f"{prefix} {rotulo} em {dias} dia(s) — {empresa} ({vaga}) ({_fmt_br(prazo)})"
            alerta = _alerta_obj(app, tipo, "atencao", "7d", dias, msg, prazo, hoje=hoje_d)
        elif 8 <= dias <= 15:
            if status == "nao_candidatado":
                msg = f"📝 Inscrição aberta até {_fmt_br(prazo)} (faltam {dias} dia(s)) — {empresa} ({vaga})"
                alerta = _alerta_obj(app, tipo, "atencao", "15d", dias, msg, prazo, hoje=hoje_d)
        if alerta:
            alertas.append(alerta)

    ordem = {"critico": 0, "alto": 1, "atencao": 2, "info": 3}
    alertas.sort(key=lambda a: (ordem.get(str(a.get("severidade")), 9), a.get("dias_restantes") if a.get("dias_restantes") is not None else 9999, str(a.get("empresa") or "")))
    return alertas


def filtrar_alertas_novos(alertas: list[dict], estado: dict) -> list[dict]:
    """Filtra alertas cuja `chave` ainda não está em `estado.get("alertas_emitidos", {})` (dedup por faixa)."""
    emitidos = estado.get("alertas_emitidos", {})
    if isinstance(emitidos, list):
        emitidos = {str(k): "" for k in emitidos}
    if not isinstance(emitidos, dict):
        emitidos = {}
    return [a for a in (alertas or []) if isinstance(a, dict) and str(a.get("chave") or "") not in emitidos]


def renderizar_markdown_radar(
    apps: list[dict],
    alertas: list[dict] | None = None,
    hoje=None,
    meta_gupy: int = META_GUPY_PADRAO,
) -> str:
    """Markdown completo e seguro para `Radar - Candidaturas.md` (vai à ponte privada via sync de 2 min)."""
    hoje_d = _hoje_date(hoje)
    apps = [dict(a) for a in (apps or []) if isinstance(a, dict)]
    alertas = list(alertas) if alertas is not None else gerar_alertas(apps, hoje=hoje_d)
    resumo = resumo_funil(apps, meta_gupy=meta_gupy, hoje=hoje_d)

    # ordenação da tabela
    def _sort_key(a: dict):
        st = normalizar_status(str(a.get("status") or "")) or str(a.get("status") or "")
        terminal = st == "rejeitado"
        aprovado = st == "aprovado"
        # data referência
        de = _normalizar_data_hora(a.get("data_entrevista"), hoje=hoje_d) or str(a.get("data_entrevista") or "")
        prazo = normalizar_data_iso(a.get("prazo"), hoje=hoje_d) or str(a.get("prazo") or "")
        ref = ""
        if de:
            ref = de[:10]
        elif prazo:
            ref = prazo[:10]
        # vencidos recentes sobem entre ativos; sem ref vai pro fim
        ref_sort = ref or "9999-99-99"
        grupo = 2 if terminal else (1 if aprovado else 0)
        return (grupo, ref_sort, str(a.get("empresa") or "").lower(), str(a.get("vaga") or "").lower())

    apps_sorted = sorted(apps, key=_sort_key)

    claro = resumo.get("claro")
    claro_status = "não localizado"
    if isinstance(claro, dict):
        claro_status = _status_icon_label(str(claro.get("status") or "nao_candidatado"))
        prazo_claro = normalizar_data_iso(claro.get("prazo"), hoje=hoje_d) or "2027-01-14"
        claro_status += f" (prazo { _fmt_br(prazo_claro) })"

    linhas = []
    linhas.append("---")
    linhas.append("tags: [candidaturas, radar, carreira]")
    linhas.append(f"updated: {hoje_d.isoformat()}")
    linhas.append("---")
    linhas.append("")
    linhas.append("# Radar de Candidaturas — Lucas")
    linhas.append("")
    linhas.append("## Resumo")
    linhas.append("")
    linhas.append(f"- **Total:** {resumo['total']} candidatura(s) | **Ativas (não rejeitadas):** {resumo['ativas']}")
    linhas.append(f"- **Cobertura Gupy:** {resumo['gupy_identificadas']} de {resumo['meta_gupy']} identificada(s)")
    linhas.append(f"- **Programa de Estágio Claro 2027:** {claro_status}")
    # funil por status
    por_status = resumo.get("por_status", {})
    if por_status:
        partes = []
        for st in ["nao_candidatado", "candidatado", "em_analise", "teste", "entrevista", "proposta", "aprovado", "rejeitado"]:
            n = por_status.get(st, 0)
            if n:
                partes.append(f"{STATUS_ICONS.get(st,'•')} {STATUS_LABELS.get(st,st)}: {n}")
        # status desconhecidos
        for st, n in por_status.items():
            if st not in STATUS_LABELS and n:
                partes.append(f"{st}: {n}")
        if partes:
            linhas.append("- **Funil por status:** " + " | ".join(partes))
    linhas.append("")

    # Alertas
    linhas.append("## 🚨 Alertas e prazos")
    linhas.append("")
    if not alertas:
        linhas.append("Sem alertas urgentes no momento. ✅")
    else:
        for a in alertas:
            sev = str(a.get("severidade") or "info")
            ic = {"critico": "🔴", "alto": "🟠", "atencao": "🟡", "info": "🔵"}.get(sev, "•")
            linhas.append(f"- {ic} {_celula(a.get('mensagem') or '', 220)}")
    linhas.append("")

    # Tabela
    linhas.append("## 📋 Funil de candidaturas")
    linhas.append("")
    linhas.append("| Etapa | Status | Vaga | Empresa | Prazo | Entrevista | Último retorno | Próximo passo | Link |")
    linhas.append("|---|---|---|---|---|---|---|---|---|")
    for app in apps_sorted:
        et = normalizar_etapa(str(app.get("etapa") or "")) or str(app.get("etapa") or "")
        st = normalizar_status(str(app.get("status") or "")) or str(app.get("status") or "")
        etapa_lbl = ETAPAS_FUNIL.get(et, et or "—")
        status_lbl = _status_icon_label(st)
        vaga = _celula(app.get("vaga") or "—", 60)
        empresa = _celula(app.get("empresa") or "—", 40)
        prazo = _fmt_br(normalizar_data_iso(app.get("prazo"), hoje=hoje_d) or str(app.get("prazo") or "")) or "—"
        entrevista = _fmt_br(_normalizar_data_hora(app.get("data_entrevista"), hoje=hoje_d) or str(app.get("data_entrevista") or "")) or "—"
        retorno = _celula(app.get("ultimo_retorno") or "—", 90)
        prox = _celula(app.get("proximo_passo") or "—", 90)
        link = str(app.get("link") or "").strip()
        if link.startswith("http://") or link.startswith("https://"):
            link_limpo = db.url_canonica(link)
            link_md = f"[abrir]({link_limpo})"
        else:
            link_md = "—"
        linhas.append(f"| {_celula(etapa_lbl,40)} | {_celula(status_lbl,30)} | {vaga} | {empresa} | {prazo} | {entrevista} | {retorno} | {prox} | {link_md} |")
    if not apps_sorted:
        linhas.append("| — | — | Nenhuma candidatura registrada | — | — | — | — | — | — |")
    linhas.append("")

    # Claro 2027
    linhas.append("## 🎓 Programa de Estágio Claro 2027")
    linhas.append("")
    linhas.append("- **Link oficial (Eureca):** https://app.eureca.me/programas/01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2")
    linhas.append("- **Inscrições e testes online:** até 14/01/2027")
    linhas.append("- **Dinâmicas e entrevistas:** jan–fev/2027")
    linhas.append("- **Exame admissional:** fev/2027")
    linhas.append("- **Início:** mar/2027")
    linhas.append("- **Modelo:** híbrido (3 dias presenciais + 2 dias remotos) em São Paulo")
    linhas.append("- **Bolsa:** R$ 2.200 + 13ª bolsa + VR R$ 1.452")
    pre_req_txt = str(claro.get("pre_requisito") or "").strip() if isinstance(claro, dict) else ""
    linhas.append(f"- **Pré-requisito:** {_celula(pre_req_txt, 200) if pre_req_txt else 'Conclusão prevista entre **jul/2028 e dez/2028** (exigência do edital)'}")
    if isinstance(claro, dict):
        stc = normalizar_status(str(claro.get("status") or ""))
        linhas.append(f"- **Status no radar:** {_status_icon_label(stc)}")
        if claro.get("ultimo_retorno"):
            linhas.append(f"- **Último retorno:** {_celula(claro.get('ultimo_retorno'), 200)}")
        if claro.get("proximo_passo"):
            linhas.append(f"- **Próximo passo:** {_celula(claro.get('proximo_passo'), 200)}")
    linhas.append("")

    # Como atualiza
    linhas.append("## ℹ️ Como o radar atualiza")
    linhas.append("")
    linhas.append("- O radar lê retornos de candidatura a partir de arquivos JSON da Muse na ponte privada e/ou do IMAP em modo somente leitura (quando a senha de app do e-mail estiver configurada no ambiente local/Actions).")
    linhas.append("- Também aceita importação manual por JSON local (`dados/radar_import.json`) e edição manual pela página Candidaturas do Streamlit ou pela CLI.")
    linhas.append("- A fonte única de verdade do funil é o banco privado SQLite `dados/funil_candidaturas.db` (tabelas `candidaturas` e `candidatura_eventos`, acessadas via `funil_store.py`); o radar faz merge idempotente e não duplica candidaturas nem mantém cópia JSON paralela.")
    linhas.append("- Envio externo de alertas só acontece quando explicitamente habilitado e com canal configurado; sem configuração, o ciclo apenas registra e mostra os alertas.")
    linhas.append("")

    linhas.append(f"Atualizado em {hoje_d.strftime('%d/%m/%Y')}")
    linhas.append("")
    return "\n".join(linhas)


def renderizar_html_radar(alertas: list[dict], resumo: dict | None = None) -> str:
    """Trecho HTML `<tr><td ...>...` (escapado com `html.escape`) para embutir em `vagas_agent.monta_html`."""
    resumo = resumo or {}
    alertas = list(alertas or [])
    partes = []
    partes.append('<tr><td style="padding:14px 18px 0">')
    partes.append('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border:1px solid #f0d6d6;border-radius:8px;background:#fff8f8">')
    partes.append('<tr><td style="padding:12px 14px;font-family:Arial,sans-serif">')
    partes.append('<div style="font-size:15px;font-weight:700;color:#7a1f1f;margin-bottom:8px">📡 Radar de candidaturas</div>')

    if not alertas:
        partes.append('<div style="font-size:13px;color:#444;margin-bottom:8px">Nenhum alerta urgente de candidaturas no momento.</div>')
    else:
        partes.append('<ul style="margin:0 0 8px 18px;padding:0;font-size:13px;color:#333">')
        for a in alertas[:10]:
            msg = _html.escape(str(a.get("mensagem") or ""))
            sev = str(a.get("severidade") or "info")
            cor = {"critico": "#b30000", "alto": "#c05600", "atencao": "#8a6d00", "info": "#245b8a"}.get(sev, "#333")
            partes.append(f'<li style="margin-bottom:6px;color:{cor}">{msg}</li>')
        partes.append('</ul>')

    # resumo do funil
    total_ativas = resumo.get("ativas")
    gupy = resumo.get("gupy_identificadas")
    meta = resumo.get("meta_gupy")
    claro = resumo.get("claro")
    linhas_resumo = []
    if total_ativas is not None:
        linhas_resumo.append(f"Candidaturas ativas: {_html.escape(str(total_ativas))}")
    if gupy is not None and meta is not None:
        linhas_resumo.append(f"Cobertura Gupy: {_html.escape(str(gupy))} de {_html.escape(str(meta))}")
    # Claro status
    if isinstance(claro, dict):
        st = normalizar_status(str(claro.get("status") or ""))
        lbl = STATUS_LABELS.get(st, st or "não candidatado")
        prazo_claro = normalizar_data_iso(claro.get("prazo"), hoje=_hoje_date()) or str(claro.get("prazo") or "2027-01-14")
        linhas_resumo.append(f"Claro 2027: {_html.escape(lbl)} (prazo {_html.escape(_fmt_br(prazo_claro) or prazo_claro)})")
    else:
        linhas_resumo.append("Claro 2027: prazo 14/01/2027")
    if linhas_resumo:
        partes.append('<div style="font-size:12px;color:#555">' + " | ".join(linhas_resumo) + '</div>')

    partes.append('</td></tr></table></td></tr>')
    return "".join(partes)


def exportar_json_candidaturas(apps: list[dict]) -> str:
    return json.dumps(apps, ensure_ascii=False, indent=2)


def exportar_csv_candidaturas(apps: list[dict]) -> str:
    """CSV `;` (Excel PT-BR): id, vaga, empresa, status, etapa, prazo, data_entrevista, ultimo_retorno, proximo_passo, data_candidatura, plataforma, link, notas, score, distancia, origem."""
    colunas = ["id", "vaga", "empresa", "status", "etapa", "prazo", "data_entrevista", "ultimo_retorno", "proximo_passo", "data_candidatura", "plataforma", "link", "notas", "score", "distancia", "origem"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=colunas, delimiter=";", lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for app in (apps or []):
        if not isinstance(app, dict):
            continue
        row = {k: str(app.get(k) or "") for k in colunas}
        w.writerow(row)
    return buf.getvalue()


def _normalizar_ids_estaveis(apps: list[dict]) -> list[dict]:
    out = []
    for app in (apps or []):
        if not isinstance(app, dict):
            continue
        a = dict(app)
        chave = chave_candidatura(a)
        id_esperado = _id_estavel(chave)
        if not str(a.get("id") or "").strip():
            a["id"] = id_esperado
        # limpa aliases
        for k in ("titulo", "cargo", "url", "retorno", "company", "source"):
            a.pop(k, None)
        out.append(a)
    return out


def _origem_inferida(a: dict) -> str:
    """Infere origem apenas para preencher campo ausente (nunca sobrescreve origem existente)."""
    link = str(a.get("link") or "").lower()
    plat = str(a.get("plataforma") or "").strip()
    for dom, nome in (("gupy", "gupy"), ("eureca", "eureca"), ("linkedin", "linkedin"), ("indeed", "indeed")):
        if dom in link:
            return nome
    if plat and plat.lower() not in ("outro", "outros"):
        return plat.lower()
    return "manual"


def _preencher_metricas_ausentes(apps: list[dict]) -> list[dict]:
    """Garante as chaves de métricas semanais em itens legados sem sobrescrever valores reais.

    Preenche apenas chaves ausentes/vazias: `etapa` (via `STATUS_PARA_ETAPA`), `prazo`,
    `origem`, `score` (0 se ausente, preserva score existente), `distancia`,
    `data_candidatura` ("" quando desconhecida — nunca inventa data), `data_entrevista`
    e `ultimo_retorno`. Não toca em `status`, `notas`, `link`, `vaga`, `empresa` nem `historico`.
    """
    out = []
    for app in (apps or []):
        if not isinstance(app, dict):
            continue
        a = dict(app)
        if not a.get("etapa"):
            a["etapa"] = STATUS_PARA_ETAPA.get(str(a.get("status") or ""), "") or ""
        for k in ("prazo", "distancia", "data_candidatura", "data_entrevista", "ultimo_retorno"):
            if a.get(k) is None:
                a[k] = ""
        if a.get("score") is None:
            a["score"] = 0
        if not a.get("origem"):
            a["origem"] = _origem_inferida(a)
        out.append(a)
    return out


def _apps_iguais(a: list[dict], b: list[dict]) -> bool:
    return json.dumps(a, ensure_ascii=False, sort_keys=True) == json.dumps(b, ensure_ascii=False, sort_keys=True)


def executar_ciclo(
    apps_path=None,
    estado_path=None,
    nota_path=None,
    fontes_json=None,
    usar_imap: bool = True,
    email_user: str = "",
    email_password: str = "",
    enviar_alertas: bool = False,
    enviador_alertas=None,
    hoje=None,
    forcar: bool = False,
    meta_gupy: int | None = None,
) -> dict:
    """Orquestra um ciclo completo do radar de forma idempotente, leve e sem efeitos colaterais não pedidos."""
    hoje_d = _hoje_date(hoje)
    resultado = {
        "ok": True,
        "total": 0,
        "gupy_identificadas": 0,
        "meta_gupy": META_GUPY_PADRAO,
        "claro": None,
        "alertas": [],
        "alertas_novos": [],
        "adicionados": 0,
        "atualizados": 0,
        "nota_path": str(Path(nota_path) if nota_path is not None else NOTA_FILE),
        "nota_atualizada": False,
        "imap": {"imap_usado": False, "motivo": "IMAP não solicitado"},
        "importados_json": [],
        "enviado_externo": False,
        "erro_envio": "",
    }
    try:
        apps_carregados = carregar_apps(apps_path)
        estado = carregar_estado(estado_path)
        estado_antes = json.dumps(estado, ensure_ascii=False, sort_keys=True)

        meta_gupy_efetivo = int(meta_gupy if meta_gupy is not None else (estado.get("meta_gupy") or META_GUPY_PADRAO))
        resultado["meta_gupy"] = meta_gupy_efetivo

        # normalização idempotente inicial (ids determinísticos) para snapshot estável
        apps = _normalizar_ids_estaveis(apps_carregados)
        snapshot_inicial = json.dumps(apps, ensure_ascii=False, sort_keys=True)

        # 2. seed Claro
        apps, acao_seed = seed_claro_2027(apps, hoje=hoje_d)
        if acao_seed == "adicionado":
            resultado["adicionados"] += 1
        elif acao_seed == "atualizado":
            resultado["atualizados"] += 1

        # 3. importar JSONs
        fontes = list(fontes_json) if fontes_json is not None else fontes_json_padrao()
        for fonte in fontes:
            fonte_p = Path(fonte)
            if not fonte_p.exists():
                continue
            itens, meta_imp = importar_de_json(fonte_p, hoje=hoje_d)
            if meta_imp.get("lido"):
                resultado["importados_json"].append(str(fonte_p))
                if meta_imp.get("meta_gupy") is not None:
                    try:
                        meta_gupy_efetivo = int(meta_imp["meta_gupy"])
                        resultado["meta_gupy"] = meta_gupy_efetivo
                        estado["meta_gupy"] = meta_gupy_efetivo
                    except Exception:
                        pass
                for it in itens:
                    apps, acao = mesclar_candidatura(apps, it, hoje=hoje_d, permitir_regressao=False)
                    if acao == "adicionado":
                        resultado["adicionados"] += 1
                    elif acao == "atualizado":
                        resultado["atualizados"] += 1
            else:
                # JSON corrompido/erro de leitura: não derruba ciclo, não apaga
                resultado.setdefault("importados_json_erros", []).append({"arquivo": str(fonte_p), "erro": meta_imp.get("erro", "")})

        # 4. IMAP
        if usar_imap:
            eventos, meta_imap = buscar_emails_radar_imap(
                email_user=email_user,
                email_password=email_password,
                estado=estado,
                hoje=hoje_d,
            )
            resultado["imap"] = meta_imap
            # atualiza uids vistos
            uids_vistos = list(estado.get("uids_vistos") or [])
            vistos_set = set(str(x) for x in uids_vistos)
            for uid in (meta_imap.get("uids_vistos_novos") or []):
                us = str(uid)
                if us and us not in vistos_set:
                    vistos_set.add(us)
                    uids_vistos.append(us)
            if len(uids_vistos) > 3000:
                uids_vistos = uids_vistos[-3000:]
            estado["uids_vistos"] = uids_vistos
            for ev in eventos:
                apps, acao = mesclar_candidatura(apps, ev, hoje=hoje_d, permitir_regressao=False)
                if acao == "adicionado":
                    resultado["adicionados"] += 1
                elif acao == "atualizado":
                    resultado["atualizados"] += 1
        else:
            resultado["imap"] = {"imap_usado": False, "motivo": "IMAP não solicitado"}

        # garante ids estáveis após merges e chaves de métricas semanais em itens legados
        apps = _preencher_metricas_ausentes(_normalizar_ids_estaveis(apps))

        # 5. salva apps somente se mudou (ou se o banco SQLite ainda não existe)
        snapshot_final = json.dumps(apps, ensure_ascii=False, sort_keys=True)
        apps_mudaram = snapshot_final != snapshot_inicial
        if apps_mudaram or not funil_db_path(apps_path).is_file():
            salvar_apps(apps, apps_path)

        # 6. alertas
        alertas = gerar_alertas(apps, hoje=hoje_d)
        novos = filtrar_alertas_novos(alertas, estado)
        resultado["alertas"] = alertas

        # 7. markdown
        nota_p = Path(nota_path) if nota_path is not None else NOTA_FILE
        md = renderizar_markdown_radar(apps, alertas=alertas, hoje=hoje_d, meta_gupy=meta_gupy_efetivo)
        nota_atualizada = False
        anterior = None
        if nota_p.exists():
            try:
                anterior = nota_p.read_text(encoding="utf-8")
            except Exception:
                anterior = None
        if forcar or anterior != md:
            _texto_atomico(nota_p, md)
            nota_atualizada = True
        resultado["nota_path"] = str(nota_p)
        resultado["nota_atualizada"] = nota_atualizada

        # 8. envio externo
        if enviar_alertas and novos and callable(enviador_alertas):
            assunto = f"Radar de candidaturas: {len(novos)} alerta(s) novo(s)"
            texto = "\n".join(f"- {a.get('mensagem','')}" for a in novos)
            html_corpo = renderizar_html_radar(novos, resumo=resumo_funil(apps, meta_gupy=meta_gupy_efetivo, hoje=hoje_d))
            try:
                try:
                    resp = enviador_alertas(assunto, texto, html_corpo)
                except TypeError:
                    resp = enviador_alertas(assunto, texto)
                if resp is False:
                    resultado["enviado_externo"] = False
                    resultado["erro_envio"] = "enviador retornou False"
                else:
                    resultado["enviado_externo"] = True
                    emitidos = estado.get("alertas_emitidos")
                    if not isinstance(emitidos, dict):
                        emitidos = {}
                    agora = _agora_iso(hoje_d)
                    for a in novos:
                        chave = str(a.get("chave") or "")
                        if chave:
                            emitidos[chave] = agora
                    estado["alertas_emitidos"] = emitidos
            except Exception as e:
                resultado["enviado_externo"] = False
                resultado["erro_envio"] = _sanitize_err(e, os.environ.get("EMAIL_PASSWORD", ""))

        # atualiza estado
        estado["meta_gupy"] = meta_gupy_efetivo
        estado["ultimo_ciclo_em"] = _agora_iso(hoje_d)
        estado["ultimo_hash_entrada"] = hashlib.sha256(snapshot_final.encode("utf-8")).hexdigest()[:16]

        # alertas_novos após envio
        resultado["alertas_novos"] = filtrar_alertas_novos(alertas, estado)

        # salva estado se mudou
        def _norm_estado(d):
            d2 = dict(d) if isinstance(d, dict) else {}
            ae = d2.get("alertas_emitidos")
            d2["alertas_emitidos"] = ae if isinstance(ae, dict) else {}
            uv = d2.get("uids_vistos")
            d2["uids_vistos"] = [str(x) for x in uv] if isinstance(uv, list) else []
            return json.dumps(d2, ensure_ascii=False, sort_keys=True)

        try:
            antes_norm = _norm_estado(json.loads(estado_antes))
        except Exception:
            antes_norm = estado_antes
        if antes_norm != _norm_estado(estado):
            salvar_estado(estado, estado_path)

        resumo = resumo_funil(apps, meta_gupy=meta_gupy_efetivo, hoje=hoje_d)
        resultado["total"] = resumo["total"]
        resultado["gupy_identificadas"] = resumo["gupy_identificadas"]
        resultado["claro"] = resumo["claro"]
        resultado["ok"] = True
        return resultado
    except Exception as e:
        resultado["ok"] = False
        resultado["erro"] = _sanitize_err(e, os.environ.get("EMAIL_PASSWORD", ""))
        return resultado



def main(argv: list[str] | None = None) -> int:
    """CLI standalone (`python radar_candidaturas.py ...`)."""
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="Radar de candidaturas (Gupy + Claro 2027)")
    parser.add_argument("--radar", action="store_true", help="Roda ciclo do radar (padrão)")
    parser.add_argument("--ciclo-automatico", action="store_true", help="Modo silencioso para tarefa agendada")
    parser.add_argument("--imap", action="store_true", help="Força tentativa IMAP (pula sem senha)")
    parser.add_argument("--enviar-alertas", action="store_true", help="Envia alertas novos por canais configurados")
    parser.add_argument("--listar", action="store_true", help="Lista candidaturas")
    parser.add_argument("--atualizar-id", dest="atualizar_id", default="", help="ID ou chave da candidatura para atualizar")
    parser.add_argument("--status", default=None)
    parser.add_argument("--etapa", default=None)
    parser.add_argument("--prazo", default=None)
    parser.add_argument("--data-entrevista", dest="data_entrevista", default=None)
    parser.add_argument("--retorno", default=None)
    parser.add_argument("--proximo-passo", dest="proximo_passo", default=None)
    parser.add_argument("--notas", default=None)
    parser.add_argument("--json", action="store_true", help="Imprime resumo em JSON")
    args = parser.parse_args(argv)

    # listar
    if args.listar:
        apps = carregar_apps()
        if args.json:
            print(json.dumps(apps, ensure_ascii=False, indent=2))
        else:
            if not apps:
                print("Nenhuma candidatura registrada.")
            for a in apps:
                st = normalizar_status(str(a.get("status") or "")) or str(a.get("status") or "")
                et = normalizar_etapa(str(a.get("etapa") or "")) or str(a.get("etapa") or "")
                print(f"- [{a.get('id','')}] {a.get('empresa','')} | {a.get('vaga','')} | status={st} etapa={et} prazo={a.get('prazo','')} entrevista={a.get('data_entrevista','')} retorno={_limpar_texto(a.get('ultimo_retorno',''), 80)}")
        return 0

    # atualização manual
    if args.atualizar_id:
        item = atualizar_candidatura_manual(
            args.atualizar_id,
            status=args.status,
            etapa=args.etapa,
            prazo=args.prazo,
            data_entrevista=args.data_entrevista,
            ultimo_retorno=args.retorno,
            proximo_passo=args.proximo_passo,
            notas=args.notas,
            apps_path=None,
            permitir_regressao=True,
        )
        if item is None:
            print("Candidatura não encontrada.")
            return 2
        if args.json:
            print(json.dumps(item, ensure_ascii=False, indent=2))
        else:
            print(f"Atualizado: {item.get('id')} | {item.get('empresa')} | {item.get('vaga')} | {item.get('status')}")
        return 0

    # ciclo
    usar_imap = True  # default radar tenta IMAP; função pula sem senha
    if args.imap:
        usar_imap = True

    enviador = None
    if args.enviar_alertas:
        def enviador(assunto, texto, html_corpo=None):
            # lazy imports stdlib apenas aqui
            ok_any = False
            erros = []
            email_user = os.environ.get("EMAIL_USER") or "lucasbarbosapedro1108@gmail.com"
            email_to = os.environ.get("EMAIL_TO") or email_user
            email_password = os.environ.get("EMAIL_PASSWORD") or ""
            if email_password.strip():
                try:
                    import smtplib
                    from email.mime.multipart import MIMEMultipart
                    from email.mime.text import MIMEText
                    msg = MIMEMultipart("alternative")
                    msg["Subject"] = assunto
                    msg["From"] = email_user
                    msg["To"] = email_to
                    msg.attach(MIMEText(texto or "", "plain", "utf-8"))
                    if html_corpo:
                        msg.attach(MIMEText(html_corpo, "html", "utf-8"))
                    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as smtp:
                        smtp.login(email_user, email_password)
                        smtp.send_message(msg)
                    ok_any = True
                except Exception as e:
                    erros.append(_sanitize_err(e, email_password))
            tg_token = os.environ.get("TELEGRAM_BOT_TOKEN") or ""
            tg_chat = os.environ.get("TELEGRAM_CHAT_ID") or ""
            if tg_token.strip() and tg_chat.strip():
                try:
                    import urllib.request
                    payload = json.dumps({"chat_id": tg_chat, "text": texto[:4000]}).encode("utf-8")
                    req = urllib.request.Request(
                        f"https://api.telegram.org/bot{tg_token}/sendMessage",
                        data=payload,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        resp.read()
                    ok_any = True
                except Exception as e:
                    erros.append(_sanitize_err(e, tg_token))
            if not ok_any:
                return False
            return True

    r = executar_ciclo(
        usar_imap=usar_imap,
        enviar_alertas=bool(args.enviar_alertas),
        enviador_alertas=enviador if args.enviar_alertas else None,
        hoje=None,
    )

    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    elif args.ciclo_automatico:
        print(f"Radar: {r.get('total',0)} candidaturas | Gupy {r.get('gupy_identificadas',0)}/{r.get('meta_gupy',META_GUPY_PADRAO)} | alertas ativos {len(r.get('alertas') or [])}")
    else:
        print(f"Radar de candidaturas: {r.get('total',0)} total")
        print(f"Gupy: {r.get('gupy_identificadas',0)}/{r.get('meta_gupy',META_GUPY_PADRAO)}")
        claro = r.get("claro") or {}
        if claro:
            print(f"Claro 2027: {claro.get('status')} | prazo {claro.get('prazo')} | {claro.get('proximo_passo','')}")
        print(f"Alertas ativos: {len(r.get('alertas') or [])} | novos: {len(r.get('alertas_novos') or [])}")
        print(f"Adicionados: {r.get('adicionados',0)} | Atualizados: {r.get('atualizados',0)}")
        print(f"Nota: {r.get('nota_path')} (atualizada={r.get('nota_atualizada')})")
        if r.get("importados_json"):
            print("JSON importados: " + ", ".join(r["importados_json"]))
        if r.get("erro_envio"):
            print(f"Erro envio: {r['erro_envio']}")
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
