"""Página Streamlit do Radar de Candidaturas (Etapa 1 - Copiloto de Carreira).

Tela de funil completo: mostra candidaturas, alertas de prazo/teste/entrevista,
permite editar etapa/status/prazo/retorno manualmente, adicionar candidatura,
marcar Claro 2027 como inscrita e atualizar o radar. Sem envio automático de
e-mail pela tela e sem leitura de senha em campo de texto.

Compatível com Python 3.11. Topo só stdlib + streamlit (imports de
radar_candidaturas/vagas_agent são lazy para não quebrar isolamento entre
mini agentes).
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from typing import Any

import streamlit as st

# ---------------------------------------------------------------------------
# Fallbacks locais (usados se radar_candidaturas/vagas_agent não estiverem prontos)

_STATUS_FALLBACK: dict[str, dict[str, str]] = {
    "nao_candidatado": {"label": "Não candidatado", "icon": "⚪"},
    "candidatado": {"label": "Candidatado", "icon": "🟦"},
    "em_analise": {"label": "Em análise", "icon": "🟨"},
    "teste": {"label": "Teste / avaliação", "icon": "🟧"},
    "entrevista": {"label": "Entrevista", "icon": "🟪"},
    "proposta": {"label": "Proposta / oferta", "icon": "🟩"},
    "rejeitado": {"label": "Não selecionado", "icon": "🔴"},
    "aprovado": {"label": "Aprovado", "icon": "✅"},
}

_ETAPAS_FALLBACK: dict[str, str] = {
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

_META_GUPY_PADRAO = 17
_CLARO_EURECA_LINK = "https://app.eureca.me/programas/01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2"
_CLARO_ID = "claro-estagio-2027"


# ---------------------------------------------------------------------------
# Imports lazy (não executar no topo do módulo)

def _get_radar():
    """Import lazy do radar (pode estar sendo implementado em paralelo)."""
    import radar_candidaturas

    return radar_candidaturas


def _get_statuses() -> dict[str, dict[str, str]]:
    """Retorna statuses do vagas_agent mesclados com fallback (garante teste/proposta)."""
    try:
        from vagas_agent import APPLICATION_STATUSES

        statuses = dict(APPLICATION_STATUSES) if isinstance(APPLICATION_STATUSES, dict) else {}
    except Exception:
        statuses = {}
    # merge: fallback primeiro, real sobrescreve, mas garantimos teste/proposta presentes
    merged = {**_STATUS_FALLBACK, **statuses}
    # se o real tinha teste/proposta ausentes, fallback já os trouxe; se real trouxe, ok
    for chave in ("teste", "proposta"):
        if chave not in merged:
            merged[chave] = _STATUS_FALLBACK[chave]
    return merged


def _get_etapas() -> dict[str, str]:
    """Retorna etapas do funil (radar_candidaturas.ETAPAS_FUNIL + fallback)."""
    try:
        rc = _get_radar()
        etapas = getattr(rc, "ETAPAS_FUNIL", {}) or {}
        if not isinstance(etapas, dict):
            etapas = {}
    except Exception:
        etapas = {}
    return {**_ETAPAS_FALLBACK, **etapas}


# ---------------------------------------------------------------------------
# Helpers puros (sem Streamlit)

def _limpar_texto(valor: Any) -> str:
    return str(valor or "").strip()


def validar_data_digitada(valor: Any) -> tuple[bool, str]:
    """Validação leve de data: aceita vazio, YYYY-MM-DD ou DD/MM/AAAA (opcional HH:MM)."""
    txt = _limpar_texto(valor)
    if not txt:
        return True, ""
    iso = re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2})?", txt)
    br = re.fullmatch(r"\d{2}/\d{2}/\d{4}(?:[ T]\d{2}:\d{2})?", txt)
    if iso or br:
        return True, txt
    return False, txt


def montar_registro_formulario(campos: dict[str, Any]) -> dict[str, str]:
    """Converte campos do formulário em registro canônico limpo para o radar.

    Chaves de saída: empresa, vaga, link, status, etapa, prazo,
    data_entrevista, ultimo_retorno, proximo_passo, notas, origem, plataforma.
    """
    c = campos if isinstance(campos, dict) else {}
    empresa = _limpar_texto(c.get("empresa"))
    vaga = _limpar_texto(c.get("vaga") or c.get("cargo") or c.get("titulo"))
    link = _limpar_texto(c.get("link") or c.get("url"))
    status = _limpar_texto(c.get("status")) or "candidatado"
    etapa = _limpar_texto(c.get("etapa")) or "inscricao"
    prazo = _limpar_texto(c.get("prazo"))
    data_entrevista = _limpar_texto(c.get("data_entrevista") or c.get("entrevista_data"))
    ultimo_retorno = _limpar_texto(c.get("ultimo_retorno") or c.get("retorno"))
    proximo_passo = _limpar_texto(c.get("proximo_passo"))
    notas = _limpar_texto(c.get("notas"))
    origem = _limpar_texto(c.get("origem")) or "ui-streamlit"
    plataforma = _limpar_texto(c.get("plataforma"))

    registro: dict[str, str] = {
        "empresa": empresa,
        "vaga": vaga,
        "link": link,
        "status": status,
        "etapa": etapa,
        "prazo": prazo,
        "data_entrevista": data_entrevista,
        "ultimo_retorno": ultimo_retorno,
        "proximo_passo": proximo_passo,
        "notas": notas,
        "origem": origem,
    }
    if plataforma:
        registro["plataforma"] = plataforma
    return registro


def rotulo_candidatura(app: dict[str, Any], statuses: dict[str, Any] | None = None) -> str:
    """Monta rótulo legível para uma candidatura (sem sufixo de unicidade)."""
    app = app if isinstance(app, dict) else {}
    status = _limpar_texto(app.get("status"))
    st_map = statuses if isinstance(statuses, dict) else {}
    icone = ""
    if status and status in st_map:
        info = st_map.get(status) or {}
        if isinstance(info, dict):
            icone = _limpar_texto(info.get("icon"))
    if not icone:
        icone = _STATUS_FALLBACK.get(status, {}).get("icon", "📌")
    empresa = _limpar_texto(app.get("empresa")) or "(empresa não informada)"
    vaga = _limpar_texto(app.get("vaga") or app.get("cargo") or app.get("titulo")) or "(vaga não informada)"
    app_id = _limpar_texto(app.get("id"))
    if app_id:
        return f"{icone} {empresa} — {vaga} [{app_id}]"
    return f"{icone} {empresa} — {vaga}"


def listar_opcoes_candidaturas(
    apps: list[dict[str, Any]],
    statuses: dict[str, Any] | None = None,
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Gera opções únicas para selectbox e mapa rótulo -> app.

    Se dois apps gerarem o mesmo rótulo, anexa " [n]" para manter unicidade.
    """
    opcoes: list[str] = []
    mapa: dict[str, dict[str, Any]] = {}
    vistos: dict[str, int] = {}
    for i, app in enumerate(apps or []):
        if not isinstance(app, dict):
            continue
        base = rotulo_candidatura(app, statuses)
        rotulo = base
        if rotulo in vistos:
            rotulo = f"{base} [{i + 1}]"
        # garantia extra de unicidade absoluta
        while rotulo in vistos:
            rotulo = f"{base} [{i + 1}.{vistos[base]}]"
            vistos[base] = vistos[base] + 1
        vistos[rotulo] = vistos.get(rotulo, 0) + 1
        vistos.setdefault(base, 1)
        opcoes.append(rotulo)
        mapa[rotulo] = app
    return opcoes, mapa


def _identificador_app(app: dict[str, Any], rc: Any = None) -> str:
    """Identificador aceito por atualizar_candidatura_manual (id ou chave_candidatura)."""
    app = app if isinstance(app, dict) else {}
    app_id = _limpar_texto(app.get("id"))
    if app_id:
        return app_id
    if rc is not None:
        try:
            chave = _limpar_texto(rc.chave_candidatura(app))
            if chave:
                return chave
        except Exception:
            pass
    # fallback determinístico local (não ideal, mas evita quebrar a UI)
    empresa = _limpar_texto(app.get("empresa")).lower()
    vaga = _limpar_texto(app.get("vaga") or app.get("cargo")).lower()
    if empresa or vaga:
        return f"eq:{empresa}|{vaga}"
    return ""


def _chave_widget_segura(texto: str) -> str:
    return hashlib.sha1(str(texto).encode("utf-8")).hexdigest()[:10]


def _resumo_contagem_status(apps: list[dict[str, Any]], statuses: dict[str, Any]) -> str:
    cont: dict[str, int] = {}
    for app in apps or []:
        if not isinstance(app, dict):
            continue
        stt = _limpar_texto(app.get("status")) or "nao_candidatado"
        cont[stt] = cont.get(stt, 0) + 1
    partes: list[str] = []
    for chave, info in statuses.items():
        n = cont.get(chave, 0)
        if n <= 0:
            continue
        label = info.get("label", chave) if isinstance(info, dict) else chave
        icon = info.get("icon", "") if isinstance(info, dict) else ""
        partes.append(f"{icon} {label}: **{n}**".strip())
    # inclui status desconhecidos no fim
    for chave, n in cont.items():
        if chave in statuses:
            continue
        partes.append(f"📌 {chave}: **{n}**")
    return " · ".join(partes) if partes else "Sem candidaturas registradas."


def _export_json_seguro(rc: Any, apps: list[dict[str, Any]]) -> str:
    try:
        return str(rc.exportar_json_candidaturas(apps))
    except Exception:
        try:
            import json

            return json.dumps({"candidaturas": apps}, ensure_ascii=False, indent=2)
        except Exception:
            return "[]"


def _export_csv_seguro(rc: Any, apps: list[dict[str, Any]]) -> str:
    try:
        return str(rc.exportar_csv_candidaturas(apps))
    except Exception:
        try:
            buf = io.StringIO()
            campos = [
                "id", "vaga", "empresa", "status", "etapa", "prazo", "data_entrevista",
                "ultimo_retorno", "proximo_passo", "data_candidatura", "plataforma", "link", "notas",
            ]
            w = csv.DictWriter(buf, fieldnames=campos, delimiter=";", extrasaction="ignore")
            w.writeheader()
            for app in apps or []:
                if isinstance(app, dict):
                    w.writerow({k: app.get(k, "") for k in campos})
            return buf.getvalue()
        except Exception:
            return ""


def _encontrar_claro(apps: list[dict[str, Any]], rc: Any = None) -> dict[str, Any] | None:
    for app in apps or []:
        if not isinstance(app, dict):
            continue
        aid = _limpar_texto(app.get("id")).lower()
        link = _limpar_texto(app.get("link")).lower()
        empresa = _limpar_texto(app.get("empresa")).lower()
        vaga = _limpar_texto(app.get("vaga")).lower()
        chave = ""
        if rc is not None:
            try:
                chave = _limpar_texto(rc.chave_candidatura(app)).lower()
            except Exception:
                chave = ""
        if (
            aid == _CLARO_ID
            or chave == _CLARO_ID
            or "01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2" in link
            or ("claro" in empresa and ("2027" in vaga or "estágio" in vaga or "estagio" in vaga))
        ):
            return app
    return None

def _formatar_alerta(alerta: dict[str, Any]) -> str:
    a = alerta if isinstance(alerta, dict) else {}
    msg = _limpar_texto(a.get("mensagem"))
    if not msg:
        tipo = _limpar_texto(a.get("tipo")) or "alerta"
        vaga = _limpar_texto(a.get("vaga")) or "(vaga)"
        empresa = _limpar_texto(a.get("empresa")) or "(empresa)"
        prazo = _limpar_texto(a.get("prazo") or a.get("data_entrevista"))
        msg = f"[{tipo}] {vaga} — {empresa}" + (f" (prazo: {prazo})" if prazo else "")
    prazo = _limpar_texto(a.get("prazo"))
    entrevista = _limpar_texto(a.get("data_entrevista"))
    link = _limpar_texto(a.get("link"))
    extras: list[str] = []
    if prazo and prazo not in msg:
        extras.append(f"Prazo: {prazo}")
    if entrevista and entrevista not in msg:
        extras.append(f"Entrevista: {entrevista}")
    if link and link.startswith("http"):
        extras.append(f"Link: {link}")
    if extras:
        msg = msg + " | " + " | ".join(extras)
    return msg


def renderizar_radar() -> None:
    """Página completa do Radar de Candidaturas."""
    st.title("🎯 Radar de Candidaturas")
    st.caption(
        "Funil completo de candidaturas (inscrição → retorno → entrevista/proposta), "
        "com alertas de prazo/teste/entrevista. A tela não envia e-mail automaticamente "
        "e não pede senha. Os retornos do Gmail só são lidos quando você clica no botão "
        "de leitura (modo somente leitura, se houver senha de app no ambiente)."
    )

    rc = _get_radar()
    statuses = _get_statuses()
    etapas = _get_etapas()
    meta_padrao = int(getattr(rc, "META_GUPY_PADRAO", _META_GUPY_PADRAO) or _META_GUPY_PADRAO)

    # Carregar candidaturas com proteção
    try:
        apps = rc.carregar_apps() or []
    except Exception as exc:
        st.error(f"Não foi possível carregar as candidaturas: {exc}")
        apps = []
    if not isinstance(apps, list):
        apps = []
    apps = [a for a in apps if isinstance(a, dict)]

    # Resumo / métricas
    st.subheader("📊 Resumo do funil")
    resumo: dict[str, Any] = {}
    try:
        resumo = rc.resumo_funil(apps, meta_gupy=meta_padrao) or {}
        if not isinstance(resumo, dict):
            resumo = {}
    except Exception:
        resumo = {}

    total = int(resumo.get("total", len(apps)) or len(apps))
    ativas = int(resumo.get("ativas", sum(1 for a in apps if a.get("status") != "rejeitado")) or 0)
    gupy_n = int(resumo.get("gupy_identificadas", 0) or 0)
    meta_gupy = int(resumo.get("meta_gupy", meta_padrao) or meta_padrao)
    st.markdown(
        f"**Total:** {total} | **Em aberto (sem rejeição):** {ativas} | "
        f"**Gupy identificadas:** {gupy_n} de {meta_gupy}"
    )
    contagem = _resumo_contagem_status(apps, statuses)
    st.markdown(f"**Por status:** {contagem}")

    proximos = resumo.get("proximos_prazos") if isinstance(resumo.get("proximos_prazos"), list) else []
    if proximos:
        linhas_prox = []
        for item in proximos[:5]:
            if not isinstance(item, dict):
                continue
            vaga = _limpar_texto(item.get("vaga")) or "(vaga)"
            emp = _limpar_texto(item.get("empresa")) or "(empresa)"
            prazo = _limpar_texto(item.get("prazo"))
            entrevista = _limpar_texto(item.get("data_entrevista"))
            detalhe = prazo or entrevista or "sem data"
            linhas_prox.append(f"- **{emp}** — {vaga}: {detalhe}")
        if linhas_prox:
            st.markdown("**Próximos prazos/entrevistas:**\n" + "\n".join(linhas_prox))

    # Alertas
    st.subheader("🚨 Alertas de teste, entrevista e prazo")
    try:
        alertas = rc.gerar_alertas(apps) or []
    except Exception:
        alertas = []
        st.warning("Não foi possível gerar alertas agora (erro interno do radar).")
    if not isinstance(alertas, list):
        alertas = []
    if not alertas:
        st.success("Nenhum alerta urgente no momento. Prazos e próximos passos estão na tabela abaixo.")
    else:
        for alerta in alertas:
            if not isinstance(alerta, dict):
                continue
            sev = _limpar_texto(alerta.get("severidade")).lower()
            msg = _formatar_alerta(alerta)
            if sev == "critico":
                st.error(msg)
            elif sev == "alto":
                st.warning(msg)
            else:
                st.info(msg)

    # Claro 2027
    st.subheader("🎓 Programa de Estágio Claro 2027")
    st.info(
        "Cronograma oficial (Eureca/Vem Brilhar Aqui): inscrições e testes online até **14/01/2027**; "
        "dinâmicas e entrevistas jan–fev/2027; admissional fev/2027; início mar/2027. "
        "Híbrido (3 dias presenciais + 2 remotos em São Paulo). Bolsa R$ 2.200 + 13ª bolsa + VR R$ 1.452."
    )
    claro_app = _encontrar_claro(apps, rc)
    pre_req_item = _limpar_texto(claro_app.get("pre_requisito")) if isinstance(claro_app, dict) else ""
    st.warning(
        "Pré-requisito do edital: previsão de formatura entre **jul/2028 e dez/2028**. "
        + (pre_req_item or "Confira sua previsão de formatura antes de contar com essa vaga.")
    )
    st.markdown(
        f"[Inscrever-se / acessar página do programa na Eureca]({_CLARO_EURECA_LINK})"
    )
    claro_resumo = resumo.get("claro") if isinstance(resumo.get("claro"), dict) else None
    if isinstance(claro_app, dict):
        st.markdown(
            f"**Status atual no radar:** {_limpar_texto(claro_app.get('status')) or 'não definido'} | "
            f"**Etapa:** {_limpar_texto(claro_app.get('etapa')) or 'inscricao'} | "
            f"**Prazo:** {_limpar_texto(claro_app.get('prazo')) or '14/01/2027'} | "
            f"**Último retorno:** {_limpar_texto(claro_app.get('ultimo_retorno')) or '—'}"
        )
    elif isinstance(claro_resumo, dict):
        st.markdown(
            f"**Status atual no radar:** {_limpar_texto(claro_resumo.get('status')) or 'não definido'} | "
            f"**Etapa:** {_limpar_texto(claro_resumo.get('etapa')) or 'inscricao'} | "
            f"**Prazo:** {_limpar_texto(claro_resumo.get('prazo')) or '14/01/2027'}"
        )
    else:
        st.markdown("**Status atual no radar:** Claro 2027 ainda não aparece na lista local (será criado ao marcar).")

    if st.button("✅ Marcar Claro 2027 como inscrito"):
        try:
            apps_atual = rc.carregar_apps() or []
        except Exception:
            apps_atual = list(apps)
        if not isinstance(apps_atual, list):
            apps_atual = list(apps)
        claro_atual = _encontrar_claro([a for a in apps_atual if isinstance(a, dict)], rc)
        try:
            if isinstance(claro_atual, dict):
                ident_claro = _identificador_app(claro_atual, rc)
                atualizado = rc.atualizar_candidatura_manual(
                    ident_claro,
                    status="candidatado",
                    etapa="inscricao",
                    ultimo_retorno="Inscrição marcada como feita pelo Lucas na UI",
                    proximo_passo="Fazer testes online do programa até 14/01/2027",
                )
                if atualizado is None:
                    # fallback: tenta mesclar/upsert se não achou por id
                    reg = {
                        "id": _CLARO_ID,
                        "empresa": "Claro",
                        "vaga": "Programa de Estágio Claro 2027",
                        "link": _CLARO_EURECA_LINK,
                        "status": "candidatado",
                        "etapa": "inscricao",
                        "prazo": "2027-01-14",
                        "ultimo_retorno": "Inscrição marcada como feita pelo Lucas na UI",
                        "proximo_passo": "Fazer testes online do programa até 14/01/2027",
                        "origem": "ui-streamlit",
                        "plataforma": "Claro",
                    }
                    novos, _acao = rc.mesclar_candidatura(apps_atual, reg, permitir_regressao=True)
                    rc.salvar_apps(novos)
                st.success("Claro 2027 marcado como inscrito. Próximo passo: concluir testes online até 14/01/2027.")
            else:
                reg = {
                    "id": _CLARO_ID,
                    "empresa": "Claro",
                    "vaga": "Programa de Estágio Claro 2027",
                    "link": _CLARO_EURECA_LINK,
                    "status": "candidatado",
                    "etapa": "inscricao",
                    "prazo": "2027-01-14",
                    "ultimo_retorno": "Inscrição marcada como feita pelo Lucas na UI",
                    "proximo_passo": "Fazer testes online do programa até 14/01/2027",
                    "origem": "ui-streamlit",
                    "plataforma": "Claro",
                }
                novos, _acao = rc.mesclar_candidatura(apps_atual, reg, permitir_regressao=False)
                rc.salvar_apps(novos)
                st.success("Claro 2027 adicionado e marcado como inscrito. Próximo passo: concluir testes online até 14/01/2027.")
            # recarrega para refletir na tela
            try:
                apps = rc.carregar_apps() or apps
                if not isinstance(apps, list):
                    apps = []
                apps = [a for a in apps if isinstance(a, dict)]
            except Exception:
                pass
        except Exception as exc:
            st.error(f"Não foi possível atualizar o Claro 2027: {exc}")

    # Edição manual
    st.subheader("✏️ Editar etapa, prazo e retorno de uma candidatura")
    if not apps:
        st.info("Nenhuma candidatura registrada ainda. Use o formulário abaixo para adicionar ou atualize pelo radar.")
    else:
        opcoes, mapa = listar_opcoes_candidaturas(apps, statuses)
        if not opcoes:
            st.info("Nenhuma candidatura válida para editar.")
        else:
            st.session_state.setdefault("radar_sel_cand", opcoes[0])
            if st.session_state.get("radar_sel_cand") not in opcoes:
                st.session_state["radar_sel_cand"] = opcoes[0]
            idx_sel = opcoes.index(st.session_state["radar_sel_cand"]) if st.session_state.get("radar_sel_cand") in opcoes else 0
            sel = st.selectbox("Escolha a candidatura", options=opcoes, index=idx_sel, key="radar_sel_cand")
            app_sel = mapa.get(sel) or mapa.get(opcoes[0]) or {}
            ident = _identificador_app(app_sel, rc)
            ident_seguro = _chave_widget_segura(ident or sel)

            # opções de status/etapa
            status_keys = list(statuses.keys()) or list(_STATUS_FALLBACK.keys())
            etapa_keys = list(etapas.keys()) or list(_ETAPAS_FALLBACK.keys())

            status_atual = _limpar_texto(app_sel.get("status")) or "candidatado"
            if status_atual not in status_keys:
                status_keys = [status_atual] + status_keys
            etapa_atual = _limpar_texto(app_sel.get("etapa")) or "inscricao"
            if etapa_atual not in etapa_keys:
                etapa_keys = [etapa_atual] + etapa_keys

            k_status = f"radar_ed_{ident_seguro}_status"
            k_etapa = f"radar_ed_{ident_seguro}_etapa"
            k_prazo = f"radar_ed_{ident_seguro}_prazo"
            k_entrevista = f"radar_ed_{ident_seguro}_entrevista"
            k_retorno = f"radar_ed_{ident_seguro}_retorno"
            k_proximo = f"radar_ed_{ident_seguro}_proximo"
            k_notas = f"radar_ed_{ident_seguro}_notas"

            st.session_state.setdefault(k_status, status_atual)
            st.session_state.setdefault(k_etapa, etapa_atual)
            st.session_state.setdefault(k_prazo, _limpar_texto(app_sel.get("prazo")))
            st.session_state.setdefault(k_entrevista, _limpar_texto(app_sel.get("data_entrevista")))
            st.session_state.setdefault(k_retorno, _limpar_texto(app_sel.get("ultimo_retorno")))
            st.session_state.setdefault(k_proximo, _limpar_texto(app_sel.get("proximo_passo")))
            st.session_state.setdefault(k_notas, _limpar_texto(app_sel.get("notas")))

            # garantir que valor atual está nas opções
            if st.session_state.get(k_status) not in status_keys:
                st.session_state[k_status] = status_atual
            if st.session_state.get(k_etapa) not in etapa_keys:
                st.session_state[k_etapa] = etapa_atual

            status_idx = status_keys.index(st.session_state[k_status]) if st.session_state.get(k_status) in status_keys else 0
            etapa_idx = etapa_keys.index(st.session_state[k_etapa]) if st.session_state.get(k_etapa) in etapa_keys else 0

            st.selectbox(
                "Status",
                options=status_keys,
                index=status_idx,
                format_func=lambda s: (
                    f"{statuses[s]['icon']} {statuses[s]['label']}"
                    if isinstance(statuses.get(s), dict)
                    else str(s)
                ),
                key=k_status,
            )
            st.selectbox(
                "Etapa do funil",
                options=etapa_keys,
                index=etapa_idx,
                format_func=lambda e: etapas.get(e, str(e)),
                key=k_etapa,
            )
            st.text_input("Prazo da etapa atual (DD/MM/AAAA ou AAAA-MM-DD)", key=k_prazo)
            st.text_input("Data e hora da entrevista (ex.: 04/01/2027 14:30 ou vazio)", key=k_entrevista)
            st.text_input("Último retorno recebido", key=k_retorno)
            st.text_input("Próximo passo", key=k_proximo)
            st.text_input("Notas", key=k_notas)

            if st.button("💾 Salvar alterações da candidatura"):
                try:
                    atualizado = rc.atualizar_candidatura_manual(
                        ident,
                        status=_limpar_texto(st.session_state.get(k_status)),
                        etapa=_limpar_texto(st.session_state.get(k_etapa)),
                        prazo=_limpar_texto(st.session_state.get(k_prazo)),
                        data_entrevista=_limpar_texto(st.session_state.get(k_entrevista)),
                        ultimo_retorno=_limpar_texto(st.session_state.get(k_retorno)),
                        proximo_passo=_limpar_texto(st.session_state.get(k_proximo)),
                        notas=_limpar_texto(st.session_state.get(k_notas)),
                    )
                    if atualizado is None:
                        st.error("Candidatura não encontrada para atualizar.")
                    else:
                        st.success("Candidatura atualizada com sucesso!")
                        # recarrega para refletir na tela
                        try:
                            apps = rc.carregar_apps() or apps
                            if not isinstance(apps, list):
                                apps = []
                            apps = [a for a in apps if isinstance(a, dict)]
                        except Exception:
                            pass
                except Exception as exc:
                    st.error(f"Erro ao salvar: {exc}")

    # Adicionar nova candidatura
    st.subheader("➕ Adicionar nova candidatura")
    status_keys_new = list(statuses.keys()) or list(_STATUS_FALLBACK.keys())
    etapa_keys_new = list(etapas.keys()) or list(_ETAPAS_FALLBACK.keys())

    st.session_state.setdefault("radar_new_empresa", "")
    st.session_state.setdefault("radar_new_vaga", "")
    st.session_state.setdefault("radar_new_link", "")
    st.session_state.setdefault("radar_new_status", "candidatado" if "candidatado" in status_keys_new else status_keys_new[0])
    st.session_state.setdefault("radar_new_etapa", "inscricao" if "inscricao" in etapa_keys_new else etapa_keys_new[0])
    st.session_state.setdefault("radar_new_prazo", "")
    st.session_state.setdefault("radar_new_entrevista", "")
    st.session_state.setdefault("radar_new_retorno", "")
    st.session_state.setdefault("radar_new_proximo", "")
    st.session_state.setdefault("radar_new_notas", "")
    # garantir valores válidos
    if st.session_state.get("radar_new_status") not in status_keys_new:
        st.session_state["radar_new_status"] = "candidatado" if "candidatado" in status_keys_new else status_keys_new[0]
    if st.session_state.get("radar_new_etapa") not in etapa_keys_new:
        st.session_state["radar_new_etapa"] = "inscricao" if "inscricao" in etapa_keys_new else etapa_keys_new[0]

    st.text_input("Empresa", key="radar_new_empresa")
    st.text_input("Título da vaga", key="radar_new_vaga")
    st.text_input("Link da vaga (opcional)", key="radar_new_link")
    st.selectbox(
        "Status inicial",
        options=status_keys_new,
        index=status_keys_new.index(st.session_state["radar_new_status"]),
        format_func=lambda s: (
            f"{statuses[s]['icon']} {statuses[s]['label']}" if isinstance(statuses.get(s), dict) else str(s)
        ),
        key="radar_new_status",
    )
    st.selectbox(
        "Etapa inicial",
        options=etapa_keys_new,
        index=etapa_keys_new.index(st.session_state["radar_new_etapa"]),
        format_func=lambda e: etapas.get(e, str(e)),
        key="radar_new_etapa",
    )
    st.text_input("Prazo (DD/MM/AAAA ou AAAA-MM-DD, opcional)", key="radar_new_prazo")
    st.text_input("Data/hora da entrevista (opcional)", key="radar_new_entrevista")
    st.text_input("Último retorno (opcional)", key="radar_new_retorno")
    st.text_input("Próximo passo (opcional)", key="radar_new_proximo")
    st.text_input("Notas (opcional)", key="radar_new_notas")

    if st.button("➕ Salvar nova candidatura"):
        empresa_n = _limpar_texto(st.session_state.get("radar_new_empresa"))
        vaga_n = _limpar_texto(st.session_state.get("radar_new_vaga"))
        if not empresa_n or not vaga_n:
            st.warning("Preencha empresa e título da vaga.")
        else:
            reg = montar_registro_formulario({
                "empresa": empresa_n,
                "vaga": vaga_n,
                "link": st.session_state.get("radar_new_link"),
                "status": st.session_state.get("radar_new_status"),
                "etapa": st.session_state.get("radar_new_etapa"),
                "prazo": st.session_state.get("radar_new_prazo"),
                "data_entrevista": st.session_state.get("radar_new_entrevista"),
                "ultimo_retorno": st.session_state.get("radar_new_retorno"),
                "proximo_passo": st.session_state.get("radar_new_proximo"),
                "notas": st.session_state.get("radar_new_notas"),
                "origem": "ui-streamlit",
            })
            try:
                novos, acao = rc.mesclar_candidatura(apps, reg, permitir_regressao=False)
                if acao in ("adicionado", "atualizado"):
                    rc.salvar_apps(novos)
                if acao == "adicionado":
                    st.success("Candidatura registrada (adicionado).")
                    for k in [
                        "radar_new_empresa", "radar_new_vaga", "radar_new_link",
                        "radar_new_prazo", "radar_new_entrevista", "radar_new_retorno",
                        "radar_new_proximo", "radar_new_notas",
                    ]:
                        st.session_state[k] = ""
                    st.session_state["radar_new_status"] = "candidatado" if "candidatado" in status_keys_new else status_keys_new[0]
                    st.session_state["radar_new_etapa"] = "inscricao" if "inscricao" in etapa_keys_new else etapa_keys_new[0]
                elif acao == "atualizado":
                    st.success("Candidatura já existia e foi atualizada (sem duplicar).")
                else:
                    st.info("Candidatura já existia e não precisou de mudança (sem duplicar).")
                try:
                    apps = rc.carregar_apps() or novos
                    if not isinstance(apps, list):
                        apps = novos if isinstance(novos, list) else []
                    apps = [a for a in apps if isinstance(a, dict)]
                except Exception:
                    apps = novos if isinstance(novos, list) else apps
            except Exception as exc:
                st.error(f"Não foi possível salvar a candidatura: {exc}")

    # Ações de atualização
    st.subheader("🔄 Atualizar radar")
    st.caption(
        "Atualiza localmente a partir dos arquivos de importação (inclui o que a Muse deixar na ponte privada) "
        "e atualiza a nota Radar - Candidaturas.md. Nenhum e-mail é enviado por esta tela."
    )

    if st.button("🔄 Atualizar radar agora (sem enviar e-mail)"):
        try:
            r = rc.executar_ciclo(usar_imap=False, enviar_alertas=False, forcar=True) or {}
            if not isinstance(r, dict):
                r = {}
            if r.get("ok"):
                st.success(
                    f"Radar atualizado: {int(r.get('total', len(apps)) or 0)} candidaturas · "
                    f"Gupy {int(r.get('gupy_identificadas', 0) or 0)}/{int(r.get('meta_gupy', meta_padrao) or meta_padrao)}."
                )
            else:
                erro = _limpar_texto(r.get("erro") or r.get("motivo"))
                st.warning(
                    "O radar rodou, mas reportou um problema." + (f" Detalhe: {erro}" if erro else "")
                )
            try:
                apps = rc.carregar_apps() or apps
                if not isinstance(apps, list):
                    apps = []
                apps = [a for a in apps if isinstance(a, dict)]
            except Exception:
                pass
        except Exception as exc:
            st.error(f"Falha ao atualizar o radar: {exc}")

    if st.button("📬 Ler retornos no Gmail (somente leitura)"):
        try:
            r = rc.executar_ciclo(usar_imap=True, enviar_alertas=False, forcar=True) or {}
            if not isinstance(r, dict):
                r = {}
            imap_meta = r.get("imap") if isinstance(r.get("imap"), dict) else {}
            if imap_meta.get("erro"):
                st.warning(f"Não consegui ler o Gmail agora: {imap_meta.get('erro')}")
            elif imap_meta.get("imap_usado"):
                relevantes = int(imap_meta.get("relevantes", 0) or 0)
                processados = int(imap_meta.get("processados", 0) or 0)
                st.success(
                    f"Leitura do Gmail concluída (somente leitura): {relevantes} retorno(s) relevante(s) "
                    f"em {processados} mensagem(ns) verificada(s). Radar: {int(r.get('total', len(apps)) or 0)} candidatura(s)."
                )
            else:
                motivo = _limpar_texto(imap_meta.get("motivo")) or (
                    "Leitura de e-mail não disponível localmente sem senha de app no ambiente. "
                    "A Muse também pode alimentar o radar pelo JSON da ponte privada."
                )
                st.info(motivo)
            try:
                apps = rc.carregar_apps() or apps
                if not isinstance(apps, list):
                    apps = []
                apps = [a for a in apps if isinstance(a, dict)]
            except Exception:
                pass
        except Exception as exc:
            st.error(f"Falha ao ler retornos no Gmail: {exc}")

    # Tabela / lista
    st.subheader("📋 Todas as candidaturas")
    if not apps:
        st.info("Nenhuma candidatura no radar ainda.")
    else:
        linhas: list[dict[str, str]] = []
        for app in apps:
            if not isinstance(app, dict):
                continue
            stt = _limpar_texto(app.get("status"))
            st_info = statuses.get(stt, {}) if isinstance(statuses.get(stt), dict) else {}
            st_label = f"{st_info.get('icon', '')} {st_info.get('label', stt)}".strip() if st_info else stt
            etapa_cod = _limpar_texto(app.get("etapa"))
            etapa_label = etapas.get(etapa_cod, etapa_cod)
            linhas.append({
                "Vaga": _limpar_texto(app.get("vaga") or app.get("cargo") or app.get("titulo")),
                "Empresa": _limpar_texto(app.get("empresa")),
                "Status": st_label,
                "Etapa": etapa_label,
                "Prazo": _limpar_texto(app.get("prazo")),
                "Entrevista": _limpar_texto(app.get("data_entrevista")),
                "Último retorno": _limpar_texto(app.get("ultimo_retorno")),
                "Próximo passo": _limpar_texto(app.get("proximo_passo")),
            })

        if hasattr(st, "dataframe"):
            try:
                st.dataframe(linhas)
            except Exception:
                pass

        # Resumo em markdown sempre (legível e testável em stub)
        linhas_md: list[str] = []
        for app in apps[:50]:
            if not isinstance(app, dict):
                continue
            vaga = _limpar_texto(app.get("vaga") or app.get("cargo") or app.get("titulo")) or "(vaga)"
            empresa = _limpar_texto(app.get("empresa")) or "(empresa)"
            stt = _limpar_texto(app.get("status"))
            st_info = statuses.get(stt, {}) if isinstance(statuses.get(stt), dict) else {}
            st_label = _limpar_texto(st_info.get("label", stt)) if st_info else stt
            etapa_cod = _limpar_texto(app.get("etapa"))
            etapa_label = etapas.get(etapa_cod, etapa_cod)
            prazo = _limpar_texto(app.get("prazo"))
            prox = _limpar_texto(app.get("proximo_passo"))
            link = _limpar_texto(app.get("link"))
            trecho = f"- **{empresa}** — {vaga} | {st_label} | {etapa_label}"
            if prazo:
                trecho += f" | prazo: {prazo}"
            if prox:
                trecho += f" | próximo: {prox}"
            if link.startswith("http"):
                trecho += f" | [link]({link})"
            linhas_md.append(trecho)
        if linhas_md:
            st.markdown("**Resumo (até 50):**\n" + "\n".join(linhas_md))

    # Exportações
    st.subheader("⬇️ Exportar backup das candidaturas")
    st.caption(
        "No Streamlit Cloud os arquivos do disco são temporários. Baixe o backup para guardar no seu computador."
    )
    st.download_button(
        "⬇️ Baixar candidaturas JSON",
        data=_export_json_seguro(rc, apps),
        file_name="candidaturas_radar.json",
        mime="application/json",
    )
    st.download_button(
        "⬇️ Baixar candidaturas CSV",
        data=_export_csv_seguro(rc, apps),
        file_name="candidaturas_radar.csv",
        mime="text/csv",
    )
