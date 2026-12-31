"""Testes determinísticos da página ui_radar (Radar de Candidaturas).

Usa FakeStreamlit + FakeRadar injetados via monkeypatch: zero servidor
Streamlit, zero disco real, zero rede, zero e-mail real.
"""
from __future__ import annotations

import ast
import copy
import json
from types import SimpleNamespace

import pytest

import ui_radar


class FakeStreamlit:
    """Substituto mínimo de `st` com session_state como dict comum."""

    def __init__(self):
        self.session_state: dict = {}
        self.msgs = {"warning": [], "success": [], "error": [], "info": []}
        self.downloads: list[dict] = []
        self.titles: list[str] = []
        self.subheaders: list[str] = []
        self.captions: list[str] = []
        self.markdowns: list[str] = []
        self.dataframes: list = []
        self.botoes: dict[str, bool] = {}

    def title(self, texto):
        self.titles.append(str(texto))

    def subheader(self, texto):
        self.subheaders.append(str(texto))

    def caption(self, texto):
        self.captions.append(str(texto))

    def markdown(self, texto, **kw):
        self.markdowns.append(str(texto))

    def info(self, texto):
        self.msgs["info"].append(str(texto))

    def warning(self, texto):
        self.msgs["warning"].append(str(texto))

    def success(self, texto):
        self.msgs["success"].append(str(texto))

    def error(self, texto):
        self.msgs["error"].append(str(texto))

    def text_input(self, label, key=None, value="", **kw):
        if key is None:
            return value
        self.session_state.setdefault(key, value)
        return self.session_state[key]

    def text_area(self, label, key=None, value="", **kw):
        return self.text_input(label, key=key, value=value, **kw)

    def selectbox(self, label, options, index=0, key=None, format_func=None, **kw):
        opcoes = list(options)
        inicial = opcoes[index] if index is not None and 0 <= index < len(opcoes) else (opcoes[0] if opcoes else "")
        if key is None:
            return inicial
        self.session_state.setdefault(key, inicial)
        atual = self.session_state[key]
        return atual if atual in opcoes else inicial

    def button(self, label, type=None, **kw):
        return bool(self.botoes.get(label, False))

    def download_button(self, label, data=None, file_name=None, mime=None, **kw):
        self.downloads.append({
            "label": label,
            "data": data,
            "file_name": file_name,
            "mime": mime,
        })
        return False

    def dataframe(self, data, **kw):
        self.dataframes.append(data)
        return data

    def todos_os_textos(self):
        return (
            self.titles
            + self.subheaders
            + self.captions
            + self.markdowns
            + [t for lista in self.msgs.values() for t in lista]
        )


class FakeRadar:
    """Radar fake em memória (zero disco)."""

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

    def __init__(self, apps=None):
        self.apps = copy.deepcopy(apps or [])
        self.chamadas_gravacao: list[dict] = []
        self.atualizacoes: list[dict] = []
        self.mesclagens: list[dict] = []
        self.salvar_apps_chamadas: list[list[dict]] = []
        self.executar_ciclo_chamadas: list[dict] = []
        self._executar_ciclo_result = {
            "ok": True,
            "total": len(self.apps),
            "gupy_identificadas": 2,
            "meta_gupy": 17,
            "imap": {"imap_usado": False, "motivo": "EMAIL_PASSWORD ausente no ambiente local"},
            "alertas": [],
            "alertas_novos": [],
        }
        self._alertas = []
        self._resumo = None
        self._export_json_erro = False
        self._export_csv_erro = False
        self._carregar_erro = None
        self._gerar_alertas_erro = None

    def carregar_apps(self):
        if self._carregar_erro:
            raise self._carregar_erro
        return copy.deepcopy(self.apps)

    def salvar_apps(self, apps):
        self.salvar_apps_chamadas.append(copy.deepcopy(apps))
        self.chamadas_gravacao.append({"tipo": "salvar_apps", "n": len(apps)})
        self.apps = copy.deepcopy(apps)

    def mesclar_candidatura(self, apps, novo, permitir_regressao=False):
        self.mesclagens.append({
            "novo": copy.deepcopy(novo),
            "permitir_regressao": permitir_regressao,
        })
        self.chamadas_gravacao.append({"tipo": "mesclar_candidatura", "novo": copy.deepcopy(novo)})
        # dedup simples: por link normalizado ou empresa+vaga
        novo = copy.deepcopy(novo)
        link = str(novo.get("link") or "").strip().lower().rstrip("/")
        emp = str(novo.get("empresa") or "").strip().lower()
        vaga = str(novo.get("vaga") or "").strip().lower()
        apps_out = copy.deepcopy(apps)
        for i, app in enumerate(apps_out):
            alink = str(app.get("link") or "").strip().lower().rstrip("/")
            aemp = str(app.get("empresa") or "").strip().lower()
            avaga = str(app.get("vaga") or "").strip().lower()
            if (link and alink == link) or (emp and vaga and aemp == emp and avaga == vaga):
                merged = {**app, **{k: v for k, v in novo.items() if str(v).strip() != ""}}
                apps_out[i] = merged
                return apps_out, "atualizado"
        novo.setdefault("id", f"app-{len(apps_out)+1}")
        apps_out.append(novo)
        return apps_out, "adicionado"

    def atualizar_candidatura_manual(self, identificador, status=None, etapa=None, prazo=None,
                                     data_entrevista=None, ultimo_retorno=None,
                                     proximo_passo=None, notas=None):
        chamada = {
            "identificador": identificador,
            "status": status,
            "etapa": etapa,
            "prazo": prazo,
            "data_entrevista": data_entrevista,
            "ultimo_retorno": ultimo_retorno,
            "proximo_passo": proximo_passo,
            "notas": notas,
        }
        self.atualizacoes.append(chamada)
        self.chamadas_gravacao.append({"tipo": "atualizar_candidatura_manual", **chamada})
        # atualiza em memória se achar por id
        for i, app in enumerate(self.apps):
            if str(app.get("id") or "") == str(identificador) or self.chave_candidatura(app) == str(identificador):
                atualizado = dict(app)
                for k, v in [("status", status), ("etapa", etapa), ("prazo", prazo),
                             ("data_entrevista", data_entrevista), ("ultimo_retorno", ultimo_retorno),
                             ("proximo_passo", proximo_passo), ("notas", notas)]:
                    if v is not None:
                        atualizado[k] = v
                self.apps[i] = atualizado
                return copy.deepcopy(atualizado)
        return None

    def resumo_funil(self, apps, meta_gupy=17):
        if self._resumo is not None:
            return copy.deepcopy(self._resumo)
        por_status: dict[str, int] = {}
        ativas = 0
        for app in apps or []:
            stt = str(app.get("status") or "nao_candidatado")
            por_status[stt] = por_status.get(stt, 0) + 1
            if stt != "rejeitado":
                ativas += 1
        return {
            "total": len(apps or []),
            "ativas": ativas,
            "por_status": por_status,
            "por_etapa": {},
            "gupy_identificadas": sum(1 for a in (apps or []) if "gupy" in str(a.get("link", "")).lower() or str(a.get("plataforma", "")).lower() == "gupy"),
            "meta_gupy": meta_gupy,
            "claro": None,
            "proximos_prazos": [],
        }

    def gerar_alertas(self, apps):
        if self._gerar_alertas_erro:
            raise self._gerar_alertas_erro
        return copy.deepcopy(self._alertas)

    def executar_ciclo(self, usar_imap=False, enviar_alertas=False, forcar=True):
        self.executar_ciclo_chamadas.append({
            "usar_imap": usar_imap,
            "enviar_alertas": enviar_alertas,
            "forcar": forcar,
        })
        self.chamadas_gravacao.append({"tipo": "executar_ciclo", "usar_imap": usar_imap, "enviar_alertas": enviar_alertas, "forcar": forcar})
        r = dict(self._executar_ciclo_result)
        r.setdefault("total", len(self.apps))
        return copy.deepcopy(r)

    def exportar_json_candidaturas(self, apps):
        if self._export_json_erro:
            raise RuntimeError("boom json")
        return json.dumps({"candidaturas": apps}, ensure_ascii=False, indent=2)

    def exportar_csv_candidaturas(self, apps):
        if self._export_csv_erro:
            raise RuntimeError("boom csv")
        return "id;vaga;empresa;status\napp-1;Vaga;Empresa;candidatado\n"

    def chave_candidatura(self, item):
        item = item or {}
        link = str(item.get("link") or "").strip().lower().rstrip("/")
        if "01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2" in link:
            return "claro-estagio-2027"
        if link.startswith("http"):
            return f"url:{link}"
        emp = str(item.get("empresa") or "").strip().lower()
        vaga = str(item.get("vaga") or "").strip().lower()
        return f"eq:{emp}|{vaga}"

    def normalizar_data_iso(self, valor):
        return str(valor or "").strip()

    def normalizar_status(self, valor):
        return str(valor or "").strip().lower()


def _apps_base():
    return [
        {
            "id": "app-zeta",
            "empresa": "Zeta Ficticia",
            "vaga": "Estágio em Suporte Fictício",
            "status": "candidatado",
            "etapa": "inscricao",
            "prazo": "",
            "data_entrevista": "",
            "ultimo_retorno": "Inscrição confirmada",
            "proximo_passo": "Aguardar retorno",
            "link": "https://zeta.example.com/jobs/123",
            "plataforma": "Gupy",
        },
        {
            "id": "claro-estagio-2027",
            "empresa": "Claro",
            "vaga": "Programa de Estágio Claro 2027",
            "status": "nao_candidatado",
            "etapa": "inscricao",
            "prazo": "2027-01-14",
            "data_entrevista": "",
            "ultimo_retorno": "",
            "proximo_passo": "Confirmar inscrição e fazer testes",
            "link": "https://app.eureca.me/programas/01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2",
            "plataforma": "Claro",
        },
        {
            "id": "app-acme",
            "empresa": "ACME",
            "vaga": "Estágio Dados",
            "status": "teste",
            "etapa": "teste",
            "prazo": "2026-12-31",
            "data_entrevista": "",
            "ultimo_retorno": "Convite para teste online",
            "proximo_passo": "Fazer teste até hoje",
            "link": "https://gupy.io/jobs/999",
            "plataforma": "Gupy",
        },
    ]


def _montar(monkeypatch, apps=None, alertas=None):
    fake_st = FakeStreamlit()
    fake_radar = FakeRadar(apps=apps if apps is not None else _apps_base())
    if alertas is not None:
        fake_radar._alertas = alertas
    monkeypatch.setattr(ui_radar, "st", fake_st)
    monkeypatch.setattr(ui_radar, "_get_radar", lambda: fake_radar)
    return fake_st, fake_radar

# ---------------------------------------------------------------------------
# Testes


def test_render_inicial_nao_grava_nem_executa_ciclo(monkeypatch):
    stt, radar = _montar(monkeypatch)
    ui_radar.renderizar_radar()

    assert radar.chamadas_gravacao == []
    assert radar.executar_ciclo_chamadas == []
    assert stt.titles == ["🎯 Radar de Candidaturas"]
    textos = stt.todos_os_textos()
    assert any("Radar de Candidaturas" in t for t in textos)
    assert any("Zeta Ficticia" in t for t in textos)
    assert any("Claro" in t for t in textos)


def test_render_mostra_resumo_e_contagem(monkeypatch):
    stt, radar = _montar(monkeypatch)
    ui_radar.renderizar_radar()
    textos = stt.todos_os_textos()
    assert any("**Total:** 3" in t for t in textos)
    assert any("Gupy identificadas" in t and "2 de 17" in t for t in textos)
    # deve mencionar status presentes
    assert any("Candidatado" in t for t in textos)


def test_alertas_por_severidade(monkeypatch):
    alertas = [
        {"tipo": "teste", "severidade": "critico", "mensagem": "Teste vence hoje: ACME", "vaga": "Estágio Dados", "empresa": "ACME", "prazo": "2026-12-31", "link": "https://gupy.io/jobs/999"},
        {"tipo": "entrevista", "severidade": "alto", "mensagem": "Entrevista em 2 dias: XPTO", "vaga": "Dev Jr", "empresa": "XPTO", "data_entrevista": "2027-01-02 10:00", "link": ""},
        {"tipo": "prazo", "severidade": "atencao", "mensagem": "Prazo em 5 dias: Zeta", "vaga": "Estágio TI", "empresa": "Zeta", "prazo": "2027-01-05", "link": ""},
    ]
    stt, radar = _montar(monkeypatch, alertas=alertas)
    ui_radar.renderizar_radar()

    assert any("Teste vence hoje" in m for m in stt.msgs["error"])
    assert any("Entrevista em 2 dias" in m for m in stt.msgs["warning"])
    assert any("Prazo em 5 dias" in m for m in stt.msgs["info"])
    # nenhum success de "sem alertas"
    assert not any("Nenhum alerta urgente" in m for m in stt.msgs["success"])


def test_sem_alertas_mostra_success(monkeypatch):
    stt, radar = _montar(monkeypatch, alertas=[])
    ui_radar.renderizar_radar()
    assert any("Nenhum alerta urgente" in m for m in stt.msgs["success"])
    assert stt.msgs["error"] == []


def test_salvar_edicao_chama_atualizar_com_valores(monkeypatch):
    stt, radar = _montar(monkeypatch)
    # primeira render para popular session_state
    ui_radar.renderizar_radar()

    # acha as chaves do primeiro item selecionado (Zeta Ficticia é o primeiro em apps_base)
    # seleciona explicitamente Zeta Ficticia
    opcoes, mapa = ui_radar.listar_opcoes_candidaturas(_apps_base(), ui_radar._get_statuses())
    sel_zeta = [o for o in opcoes if "Zeta Ficticia" in o][0]
    stt.session_state["radar_sel_cand"] = sel_zeta

    # rerender para montar as chaves da Zeta Ficticia
    ui_radar.renderizar_radar()
    app_zeta = mapa[sel_zeta]
    ident = ui_radar._identificador_app(app_zeta, radar)
    ident_seguro = ui_radar._chave_widget_segura(ident or sel_zeta)

    # altera campos
    stt.session_state[f"radar_ed_{ident_seguro}_status"] = "entrevista"
    stt.session_state[f"radar_ed_{ident_seguro}_etapa"] = "entrevista"
    stt.session_state[f"radar_ed_{ident_seguro}_prazo"] = "14/01/2027"
    stt.session_state[f"radar_ed_{ident_seguro}_entrevista"] = "04/01/2027 14:30"
    stt.session_state[f"radar_ed_{ident_seguro}_retorno"] = "Retorno por e-mail"
    stt.session_state[f"radar_ed_{ident_seguro}_proximo"] = "Confirmar presença"
    stt.session_state[f"radar_ed_{ident_seguro}_notas"] = "Levar currículo"

    stt.botoes["💾 Salvar alterações da candidatura"] = True
    ui_radar.renderizar_radar()

    assert len(radar.atualizacoes) == 1
    ch = radar.atualizacoes[0]
    assert ch["identificador"] == "app-zeta"
    assert ch["status"] == "entrevista"
    assert ch["etapa"] == "entrevista"
    assert ch["prazo"] == "14/01/2027"
    assert ch["data_entrevista"] == "04/01/2027 14:30"
    assert ch["ultimo_retorno"] == "Retorno por e-mail"
    assert ch["proximo_passo"] == "Confirmar presença"
    assert ch["notas"] == "Levar currículo"
    assert any("atualizada com sucesso" in m.lower() for m in stt.msgs["success"])


def test_editar_sem_clicar_nao_grava(monkeypatch):
    stt, radar = _montar(monkeypatch)
    ui_radar.renderizar_radar()

    # seleciona Zeta Ficticia e muda campos mas NÃO clica
    opcoes, mapa = ui_radar.listar_opcoes_candidaturas(_apps_base(), ui_radar._get_statuses())
    sel_zeta = [o for o in opcoes if "Zeta Ficticia" in o][0]
    stt.session_state["radar_sel_cand"] = sel_zeta
    ui_radar.renderizar_radar()
    app_zeta = mapa[sel_zeta]
    ident = ui_radar._identificador_app(app_zeta, radar)
    ident_seguro = ui_radar._chave_widget_segura(ident or sel_zeta)
    stt.session_state[f"radar_ed_{ident_seguro}_prazo"] = "99/99/9999"
    stt.session_state[f"radar_ed_{ident_seguro}_retorno"] = "mudou"
    # sem clique
    ui_radar.renderizar_radar()

    assert radar.atualizacoes == []
    assert not any(c.get("tipo") == "atualizar_candidatura_manual" for c in radar.chamadas_gravacao)

def test_marcar_claro_sem_clique_nao_grava(monkeypatch):
    stt, radar = _montar(monkeypatch)
    ui_radar.renderizar_radar()
    assert radar.atualizacoes == []
    assert radar.salvar_apps_chamadas == []
    assert radar.mesclagens == []


def test_marcar_claro_clicado_atualiza_existente(monkeypatch):
    stt, radar = _montar(monkeypatch)
    # primeira render
    ui_radar.renderizar_radar()
    stt.botoes["✅ Marcar Claro 2027 como inscrito"] = True
    ui_radar.renderizar_radar()

    # Claro já existe (id claro-estagio-2027) -> deve chamar atualizar_candidatura_manual
    assert len(radar.atualizacoes) >= 1
    claro_calls = [c for c in radar.atualizacoes if c["identificador"] == "claro-estagio-2027"]
    assert len(claro_calls) == 1
    c = claro_calls[0]
    assert c["status"] == "candidatado"
    assert c["etapa"] == "inscricao"
    assert "Inscrição marcada como feita pelo Lucas" in (c["ultimo_retorno"] or "")
    assert "14/01/2027" in (c["proximo_passo"] or "")
    assert any("Claro 2027 marcado como inscrito" in m for m in stt.msgs["success"])


def test_marcar_claro_ausente_cria_via_mesclar(monkeypatch):
    apps_sem_claro = [a for a in _apps_base() if a["id"] != "claro-estagio-2027"]
    stt, radar = _montar(monkeypatch, apps=apps_sem_claro)
    ui_radar.renderizar_radar()
    stt.botoes["✅ Marcar Claro 2027 como inscrito"] = True
    ui_radar.renderizar_radar()

    assert len(radar.mesclagens) >= 1
    novo = radar.mesclagens[-1]["novo"]
    assert novo["status"] == "candidatado"
    assert novo["empresa"] == "Claro"
    assert "2027" in novo["vaga"]
    assert novo["link"] == "https://app.eureca.me/programas/01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2"
    assert len(radar.salvar_apps_chamadas) >= 1
    assert any("Claro 2027" in m and "inscrito" in m.lower() for m in stt.msgs["success"])


def test_adicionar_nova_sem_empresa_ou_vaga_nao_grava(monkeypatch):
    stt, radar = _montar(monkeypatch)
    ui_radar.renderizar_radar()

    stt.session_state["radar_new_empresa"] = "   "
    stt.session_state["radar_new_vaga"] = "Estágio QA"
    stt.botoes["➕ Salvar nova candidatura"] = True
    ui_radar.renderizar_radar()
    assert radar.mesclagens == []
    assert radar.salvar_apps_chamadas == []
    assert any("Preencha empresa e título da vaga" in m for m in stt.msgs["warning"])

    # reseta msgs e tenta sem vaga
    stt2, radar2 = _montar(monkeypatch)
    ui_radar.renderizar_radar()
    stt2.session_state["radar_new_empresa"] = "Empresa X"
    stt2.session_state["radar_new_vaga"] = ""
    stt2.botoes["➕ Salvar nova candidatura"] = True
    ui_radar.renderizar_radar()
    assert radar2.mesclagens == []
    assert radar2.salvar_apps_chamadas == []
    assert any("Preencha empresa e título da vaga" in m for m in stt2.msgs["warning"])


def test_adicionar_nova_valida_chama_mesclar_e_salvar(monkeypatch):
    stt, radar = _montar(monkeypatch)
    ui_radar.renderizar_radar()

    stt.session_state["radar_new_empresa"] = "  Empresa Nova  "
    stt.session_state["radar_new_vaga"] = "  Estágio Python  "
    stt.session_state["radar_new_link"] = "https://gupy.io/jobs/555"
    stt.session_state["radar_new_status"] = "candidatado"
    stt.session_state["radar_new_etapa"] = "inscricao"
    stt.session_state["radar_new_prazo"] = "15/01/2027"
    stt.session_state["radar_new_retorno"] = "  candidatura enviada  "
    stt.session_state["radar_new_proximo"] = "Aguardar"
    stt.session_state["radar_new_notas"] = "vaga boa"
    stt.botoes["➕ Salvar nova candidatura"] = True
    ui_radar.renderizar_radar()

    assert len(radar.mesclagens) == 1
    novo = radar.mesclagens[0]["novo"]
    assert novo["empresa"] == "Empresa Nova"
    assert novo["vaga"] == "Estágio Python"
    assert novo["link"] == "https://gupy.io/jobs/555"
    assert novo["status"] == "candidatado"
    assert novo["etapa"] == "inscricao"
    assert novo["prazo"] == "15/01/2027"
    assert novo["ultimo_retorno"] == "candidatura enviada"
    assert novo["proximo_passo"] == "Aguardar"
    assert novo["notas"] == "vaga boa"
    assert novo["origem"] == "ui-streamlit"
    assert len(radar.salvar_apps_chamadas) == 1
    assert any("adicionado" in m.lower() for m in stt.msgs["success"])
    # campos limpos
    assert stt.session_state.get("radar_new_empresa") == ""
    assert stt.session_state.get("radar_new_vaga") == ""
    assert stt.session_state.get("radar_new_link") == ""

def test_atualizar_radar_sem_imap_sem_email(monkeypatch):
    stt, radar = _montar(monkeypatch)
    ui_radar.renderizar_radar()
    stt.botoes["🔄 Atualizar radar agora (sem enviar e-mail)"] = True
    ui_radar.renderizar_radar()

    assert len(radar.executar_ciclo_chamadas) == 1
    c = radar.executar_ciclo_chamadas[0]
    assert c["usar_imap"] is False
    assert c["enviar_alertas"] is False
    assert c["forcar"] is True
    assert any("Radar atualizado" in m for m in stt.msgs["success"])


def test_ler_gmail_somente_leitura_sem_senha_mostra_info(monkeypatch):
    stt, radar = _montar(monkeypatch)
    radar._executar_ciclo_result = {
        "ok": True,
        "total": 3,
        "gupy_identificadas": 2,
        "meta_gupy": 17,
        "imap": {
            "imap_usado": False,
            "motivo": "EMAIL_PASSWORD ausente no ambiente local",
        },
    }
    ui_radar.renderizar_radar()
    stt.botoes["📬 Ler retornos no Gmail (somente leitura)"] = True
    ui_radar.renderizar_radar()

    assert len(radar.executar_ciclo_chamadas) == 1
    c = radar.executar_ciclo_chamadas[0]
    assert c["usar_imap"] is True
    assert c["enviar_alertas"] is False
    assert c["forcar"] is True
    assert any("EMAIL_PASSWORD ausente" in m or "não disponível localmente" in m.lower() for m in stt.msgs["info"])


def test_ler_gmail_com_erro_mostra_warning(monkeypatch):
    stt, radar = _montar(monkeypatch)
    radar._executar_ciclo_result = {
        "ok": True,
        "total": 3,
        "gupy_identificadas": 2,
        "meta_gupy": 17,
        "imap": {
            "imap_usado": False,
            "erro": "TimeoutError: conexão expirou",
        },
    }
    ui_radar.renderizar_radar()
    stt.botoes["📬 Ler retornos no Gmail (somente leitura)"] = True
    ui_radar.renderizar_radar()

    assert any("Não consegui ler o Gmail" in m and "TimeoutError" in m for m in stt.msgs["warning"])


def test_ler_gmail_sucesso_mostra_success(monkeypatch):
    stt, radar = _montar(monkeypatch)
    radar._executar_ciclo_result = {
        "ok": True,
        "total": 4,
        "gupy_identificadas": 2,
        "meta_gupy": 17,
        "imap": {
            "imap_usado": True,
            "relevantes": 2,
            "processados": 10,
            "uids_vistos_novos": [],
        },
    }
    ui_radar.renderizar_radar()
    stt.botoes["📬 Ler retornos no Gmail (somente leitura)"] = True
    ui_radar.renderizar_radar()

    assert any("Leitura do Gmail concluída" in m and "2" in m for m in stt.msgs["success"])


def test_downloads_presentes_e_conteudo(monkeypatch):
    stt, radar = _montar(monkeypatch)
    ui_radar.renderizar_radar()

    labels = [d["label"] for d in stt.downloads]
    assert "⬇️ Baixar candidaturas JSON" in labels
    assert "⬇️ Baixar candidaturas CSV" in labels

    js = [d for d in stt.downloads if d["file_name"] == "candidaturas_radar.json"][0]
    csvd = [d for d in stt.downloads if d["file_name"] == "candidaturas_radar.csv"][0]
    assert js["mime"] == "application/json"
    assert csvd["mime"] == "text/csv"
    payload = json.loads(js["data"])
    assert isinstance(payload.get("candidaturas"), list)
    assert len(payload["candidaturas"]) == 3
    assert "id;vaga;empresa;status" in csvd["data"]


def test_downloads_fallback_quando_exportador_falha(monkeypatch):
    stt, radar = _montar(monkeypatch)
    radar._export_json_erro = True
    radar._export_csv_erro = True
    ui_radar.renderizar_radar()  # não deve quebrar

    js = [d for d in stt.downloads if d["file_name"] == "candidaturas_radar.json"][0]
    csvd = [d for d in stt.downloads if d["file_name"] == "candidaturas_radar.csv"][0]
    # fallback seguro (json parseável ou "[]"; csv string)
    assert isinstance(js["data"], str)
    assert isinstance(csvd["data"], str)
    # json fallback deve ser parseável
    parsed = json.loads(js["data"])
    assert isinstance(parsed, (list, dict))

def test_montar_registro_formulario_limpa_e_normaliza():
    reg = ui_radar.montar_registro_formulario({
        "empresa": "  ACME  ",
        "cargo": "  Estágio TI  ",
        "link": " https://exemplo.com/vaga ",
        "status": "  entrevista  ",
        "etapa": " entrevista ",
        "prazo": " 14/01/2027 ",
        "data_entrevista": " 04/01/2027 14:30 ",
        "retorno": "  e-mail recebido  ",
        "proximo_passo": "  responder  ",
        "notas": "  nota  ",
    })
    assert reg["empresa"] == "ACME"
    assert reg["vaga"] == "Estágio TI"
    assert reg["link"] == "https://exemplo.com/vaga"
    assert reg["status"] == "entrevista"
    assert reg["etapa"] == "entrevista"
    assert reg["prazo"] == "14/01/2027"
    assert reg["data_entrevista"] == "04/01/2027 14:30"
    assert reg["ultimo_retorno"] == "e-mail recebido"
    assert reg["proximo_passo"] == "responder"
    assert reg["notas"] == "nota"
    assert reg["origem"] == "ui-streamlit"
    assert set(reg.keys()) == {
        "empresa", "vaga", "link", "status", "etapa", "prazo",
        "data_entrevista", "ultimo_retorno", "proximo_passo", "notas", "origem",
    }


def test_montar_registro_formulario_vazio():
    reg = ui_radar.montar_registro_formulario({})
    assert reg["empresa"] == ""
    assert reg["vaga"] == ""
    assert reg["origem"] == "ui-streamlit"
    assert reg["status"] == "candidatado"
    assert reg["etapa"] == "inscricao"


def test_rotulo_e_opcoes_unicas():
    apps = [
        {"id": "a1", "empresa": "ACME", "vaga": "Estágio TI", "status": "candidatado"},
        {"id": "a2", "empresa": "ACME", "vaga": "Estágio TI", "status": "entrevista"},
        {"empresa": "Beta", "vaga": "Dev Jr", "status": "teste"},
    ]
    statuses = ui_radar._STATUS_FALLBACK
    opcoes, mapa = ui_radar.listar_opcoes_candidaturas(apps, statuses)
    assert len(opcoes) == 3
    assert len(set(opcoes)) == 3  # únicos
    # os dois ACME aparecem e o segundo tem sufixo de unicidade
    acme_opts = [o for o in opcoes if "ACME" in o and "Estágio TI" in o]
    assert len(acme_opts) == 2
    assert acme_opts[0] != acme_opts[1]
    # rotulo sem id
    r = ui_radar.rotulo_candidatura({"empresa": "X", "vaga": "Y", "status": "aprovado"}, statuses)
    assert "X" in r and "Y" in r
    assert "[" not in r  # sem id


def test_carregar_apps_erro_mostra_erro_e_nao_quebra(monkeypatch):
    stt, radar = _montar(monkeypatch)
    radar._carregar_erro = RuntimeError("arquivo corrompido")
    ui_radar.renderizar_radar()  # não deve levantar exceção

    assert any("Não foi possível carregar as candidaturas" in m for m in stt.msgs["error"])
    # tela ainda renderiza downloads e seções
    assert len(stt.downloads) == 2
    assert any("Adicionar nova candidatura" in s for s in stt.subheaders)


def test_gerar_alertas_erro_nao_quebra_pagina(monkeypatch):
    stt, radar = _montar(monkeypatch)
    radar._gerar_alertas_erro = RuntimeError("falha interna")
    ui_radar.renderizar_radar()  # não deve levantar

    assert any("Não foi possível gerar alertas" in m for m in stt.msgs["warning"])
    # ainda mostra formulário e downloads
    assert len(stt.downloads) == 2
    assert any("Adicionar nova candidatura" in s for s in stt.subheaders)
    assert any("Editar etapa" in s for s in stt.subheaders)


def test_statuses_fallback_garante_teste_e_proposta(monkeypatch):
    # simula vagas_agent sem teste/proposta
    fake_statuses = {
        "nao_candidatado": {"label": "Não candidatado", "icon": "⚪"},
        "candidatado": {"label": "Candidatado", "icon": "🟦"},
        "em_analise": {"label": "Em análise", "icon": "🟨"},
        "entrevista": {"label": "Entrevista", "icon": "🟪"},
        "rejeitado": {"label": "Não selecionado", "icon": "🔴"},
        "aprovado": {"label": "Aprovado", "icon": "✅"},
    }

    import types, sys

    fake_mod = types.ModuleType("vagas_agent")
    fake_mod.APPLICATION_STATUSES = fake_statuses
    monkeypatch.setitem(sys.modules, "vagas_agent", fake_mod)

    merged = ui_radar._get_statuses()
    assert "teste" in merged
    assert "proposta" in merged
    assert "candidatado" in merged
    assert merged["teste"]["label"]
    assert merged["proposta"]["label"]


def test_ast_ui_radar_sem_imports_proibidos_no_topo():
    src = open("ui_radar.py", "r", encoding="utf-8").read()
    tree = ast.parse(src)
    top_imports = []
    for node in ast.walk(tree):
        # only top-level imports (module body)
        pass
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                top_imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            top_imports.append(str(node.module))

    # permitido no topo: streamlit + stdlib
    proibidos = {"vagas_agent", "radar_candidaturas", "smtplib", "requests"}
    encontrados = [m for m in top_imports if m in proibidos]
    assert encontrados == [], f"Imports proibidos no topo: {encontrados}"
    assert "streamlit" in top_imports
