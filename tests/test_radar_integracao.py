"""Testes de integração do supervisor — Etapa 1 Copiloto de Carreira + complemento 07:20.

Cobre:
1) `track_application` por ID/URL canônica (inclui o teste obrigatório de DOIS TÍTULOS IGUAIS).
2) Scoring com proximidade de Taboão da Serra e penalidade a presencial diário longe.
3) Bloco do radar embutido em `monta_html` (escapado, posição correta, omitido com `radar=None`).
4) `streamlit_app.py` ligando `ui_radar.renderizar_radar` apenas na página admin Candidaturas.
5) CLI (`va.main` e `agente_candidaturas.main`) isolada, idempotente, sem IMAP/SMTP real.

Todos os dados usados aqui são FICTÍCIOS (empresas exemplo e domínios .example.com / .gupy.io falsos).
O `conftest.py` (fixture autouse) redireciona `candidaturas.json`, `_VAULT`, `VAULT_PATH`,
`RADAR_PONTE_DIR`, `ESTADO_FILE`, `NOTA_FILE` e `IMPORT_JSON_LOCAL` para `tmp_path`.
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

import pytest

import agente_candidaturas as ac
import funil_store
import radar_candidaturas as rc
import vagas_agent as va

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# 1. track_application — identidade por URL/ID (nunca funde títulos iguais com links diferentes)
# ---------------------------------------------------------------------------

def test_track_application_dois_titulos_iguais_links_diferentes_nao_fundem():
    item1 = va.track_application(
        "Estágio em TI", status="candidatado",
        link="https://alpha.example.com/jobs/101", empresa="Alpha Ficticia", score=70,
    )
    item2 = va.track_application(
        "Estágio em TI", status="em_analise",
        link="https://beta.example.com/jobs/202", empresa="Beta Ficticia", score=75,
    )

    apps = va.load_applications()
    assert len(apps) == 2, "dois títulos iguais com links diferentes devem gerar 2 candidaturas"
    assert item1["id"] != item2["id"]
    assert {a["status"] for a in apps} == {"candidatado", "em_analise"}
    links = {a["link"] for a in apps}
    assert links == {
        "https://alpha.example.com/jobs/101",
        "https://beta.example.com/jobs/202",
    }


def test_track_application_titulo_igual_um_com_link_outro_sem_link_empresa_diferente():
    va.track_application(
        "Estágio Suporte", link="https://alpha.example.com/jobs/303", empresa="Alpha Ficticia",
    )
    va.track_application("Estágio Suporte", link="", empresa="Gamma Ficticia")
    apps = va.load_applications()
    assert len(apps) == 2
    com_link = [a for a in apps if a["link"]]
    sem_link = [a for a in apps if not a["link"]]
    assert len(com_link) == 1 and len(sem_link) == 1
    assert com_link[0]["empresa"] == "Alpha Ficticia"
    assert sem_link[0]["empresa"] == "Gamma Ficticia"


def test_track_application_substring_sem_link_nunca_sobrescreve_item_com_url():
    va.track_application(
        "Estágio em Desenvolvimento Python Backend", link="https://alpha.example.com/jobs/404",
        empresa="Alpha Ficticia", notes="nota original preservada",
    )
    # Sem link e título parcial (fallback legado de substring): não pode tocar o item com URL
    va.track_application("Estágio em Desenvolvimento", link="", empresa="")
    apps = va.load_applications()
    assert len(apps) == 2
    original = next(a for a in apps if a.get("link"))
    assert original["vaga"] == "Estágio em Desenvolvimento Python Backend"
    assert original["notas"] == "nota original preservada"
    assert original["status"] == "candidatado"


def test_track_application_dois_sem_link_mesmo_titulo_empresas_diferentes():
    va.track_application("Estágio Python", link="", empresa="Empresa Um")
    va.track_application("Estágio Python", link="", empresa="Empresa Dois")
    assert len(va.load_applications()) == 2


def test_track_application_mesma_url_canonica_com_utm_atualiza_um_e_preserva_campos():
    primeiro = va.track_application(
        "Estágio QA", link="https://acme.example.com/jobs/55?utm_source=gupy",
        empresa="ACME", score=70, notes="candidatura pelo site", prazo="20/01/2027",
        local="Taboão da Serra", origem="importacao_teste",
    )
    data_orig = primeiro["data_candidatura"]
    assert primeiro["prazo"] == "2027-01-20"
    assert primeiro["distancia"] == "perto"

    va.track_application(
        "Estágio QA", link="https://ACME.example.com:443/jobs/55/?utm_medium=email#top",
        status="teste", retorno="Convite para avaliação enviado", prazo="2027-01-22",
    )
    apps = va.load_applications()
    assert len(apps) == 1
    item = apps[0]
    assert item["status"] == "teste"
    assert item["etapa"] == rc.STATUS_PARA_ETAPA["teste"]
    assert item["prazo"] == "2027-01-22"
    assert item["ultimo_retorno"] == "Convite para avaliação enviado"
    assert item["data_candidatura"] == data_orig
    assert item["notas"] == "candidatura pelo site"
    assert item["origem"] == "importacao_teste"
    assert item["distancia"] == "perto"
    assert isinstance(item.get("historico"), list) and 1 <= len(item["historico"]) <= 20

    # Histórico limitado a no máximo 20 eventos mesmo após muitas atualizações
    for i in range(25):
        va.track_application("Estágio QA", link="https://acme.example.com/jobs/55", retorno=f"evento {i}")
    assert len(va.load_applications()[0]["historico"]) == 20


def test_track_application_por_app_id_atualiza_o_item_certo():
    a = va.track_application("Vaga A", link="https://a.example.com/jobs/1", empresa="A Exemplo")
    b = va.track_application("Vaga B", link="https://b.example.com/jobs/2", empresa="B Exemplo")
    va.track_application("Vaga B", app_id=b["id"], status="entrevista", data_entrevista="2027-01-28", score=91)

    apps = va.load_applications()
    assert len(apps) == 2
    assert apps[0]["status"] == "candidatado"
    assert apps[0]["score"] == a["score"]
    assert apps[1]["status"] == "entrevista"
    assert apps[1]["score"] == 91
    assert apps[1]["data_entrevista"].startswith("2027-01-28")
    assert apps[1]["etapa"] == rc.STATUS_PARA_ETAPA["entrevista"]


def test_track_application_status_invalido_nao_grava():
    va.track_application("Vaga Base", link="https://a.example.com/jobs/9")
    db_p = funil_store.caminho_db(va._CAND_FILE)
    antes = db_p.read_bytes()
    antes_apps = va.load_applications()
    with pytest.raises(ValueError):
        va.track_application("Vaga Base", status="status_inexistente", link="https://a.example.com/jobs/9")
    assert db_p.read_bytes() == antes
    assert va.load_applications() == antes_apps


def test_oito_status_do_funil_com_teste_e_proposta():
    assert set(va.APPLICATION_STATUSES) == {
        "nao_candidatado", "candidatado", "em_analise", "teste",
        "entrevista", "proposta", "rejeitado", "aprovado",
    }
    va.track_application("A", link="https://a.example.com/1", status="teste")
    va.track_application("B", link="https://b.example.com/1", status="proposta")
    stats = va.get_application_stats()
    assert stats["teste"] == 1 and stats["proposta"] == 1 and stats["total"] == 2
    assert stats["taxa_resposta"] == 100.0


# ---------------------------------------------------------------------------
# 2. Scoring: proximidade de Taboão da Serra e penalidade a presencial diário longe
# ---------------------------------------------------------------------------

def _vaga_local(cidade, modalidade="", descricao="Python SQL", titulo="Estágio em TI Python"):
    return {
        "titulo": titulo, "descricao": descricao, "cidade": cidade,
        "modalidade": modalidade, "tipo": "estagio",
    }


def test_calcula_score_peso_taboao_maior_e_presencial_longo_penalizado():
    taboao = va.calcula_score(_vaga_local("Taboão da Serra - SP", "Presencial"))
    capital = va.calcula_score(_vaga_local("São Paulo - SP", "Presencial"))
    campinas_5x = va.calcula_score(_vaga_local("Campinas - SP", "Presencial", "Python SQL presencial diário 5x por semana"))

    assert taboao["sp_ok"] is True and capital["sp_ok"] is True and campinas_5x["sp_ok"] is True
    assert taboao["score"] > capital["score"] > campinas_5x["score"]
    assert taboao["distancia"] == "perto"
    assert campinas_5x["distancia"] == "longe"


def test_calcula_score_campinas_modalidade_nao_informada_continua_elegivel():
    v = va.calcula_score(_vaga_local("Campinas - SP", "", "Python SQL"))
    assert v["sp_ok"] is True
    assert v["score"] >= 35
    assert "fora da região" not in v["motivos"]


def test_calcula_score_modalidade_explicita_tem_prioridade_e_fora_sp_recebe_motivo():
    remoto = va.calcula_score(_vaga_local("São Paulo - SP", "remote", "Python SQL"))
    assert remoto["modalidade"] == "Remoto"
    assert remoto["distancia"] == "remoto"

    fora = va.calcula_score(_vaga_local("Curitiba - PR", "Presencial"))
    assert fora["sp_ok"] is False
    assert "fora da região" in fora["motivos"]


# ---------------------------------------------------------------------------
# 3. monta_html com seção do radar (escapada e posicionada) e compatível com radar=None
# ---------------------------------------------------------------------------

def _vagas_exemplo_email():
    return [{
        "titulo": "Estágio Python Fictício", "empresa": "ACME", "cidade": "Taboão da Serra",
        "url": "https://acme.example.com/jobs/10", "score": 85, "nivel_label": "Estágio",
        "nova": True, "motivos": ["estágio"], "modalidade": "Híbrido",
    }]


def test_monta_html_com_radar_escapa_html_e_vem_depois_de_novas():
    html = va.monta_html(
        _vagas_exemplo_email(),
        radar={
            "alertas": [{"mensagem": "<script>x</script> prazo hoje", "severidade": "alto"}],
            "resumo": {"ativas": 1, "gupy_identificadas": 1, "meta_gupy": 17},
        },
    )
    assert "Radar de candidaturas" in html
    assert "&lt;script&gt;" in html
    assert "<script>x</script>" not in html
    assert html.index("Novas desde o último envio") < html.index("Radar de candidaturas")


def test_monta_html_sem_radar_omite_bloco():
    assert "Radar de candidaturas" not in va.monta_html(_vagas_exemplo_email(), radar=None)
    assert "Radar de candidaturas" not in va.monta_html(_vagas_exemplo_email())


# ---------------------------------------------------------------------------
# 4. Streamlit: página Candidaturas usa ui_radar (só admin); menus preservados
# ---------------------------------------------------------------------------

def test_streamlit_app_ast_e_menus_e_pagina_candidaturas():
    texto = (ROOT / "streamlit_app.py").read_text(encoding="utf-8")
    arvore = ast.parse(texto)
    assert arvore is not None

    bloco_cand = texto.split('elif page == "Candidaturas":', 1)[1].split('elif page == "Extrator":', 1)[0]
    assert "renderizar_radar" in bloco_cand
    assert "from ui_radar import renderizar_radar" in bloco_cand
    assert "admin_mode" in bloco_cand

    listas_menu = re.findall(r'page = st\.radio\("Menu", \[(.*?)\]', texto, flags=re.S)
    assert len(listas_menu) >= 2
    menu_admin, menu_publico = listas_menu[0], listas_menu[1]
    assert '"Candidaturas"' in menu_admin and '"Extrator"' in menu_admin
    assert '"Candidaturas"' not in menu_publico and '"Extrator"' not in menu_publico


# ---------------------------------------------------------------------------
# 5. CLI va.main e agente_candidaturas.main isolados (tmp_path via conftest)
# ---------------------------------------------------------------------------

def test_cli_candidatura_e_atualizar_candidatura_preserva_status_sem_regressao(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("EMAIL_PASSWORD", "")
    monkeypatch.delenv("EMAIL_PASSWORD", raising=False)

    va.main([
        "--candidatura", "Estágio Suporte", "--empresa", "Delta Exemplo",
        "--link", "https://delta.example.com/vagas/7", "--prazo", "15/01/2027",
        "--local", "Taboão da Serra", "--retorno", "Inscrição confirmada", "--score", "82",
    ])
    apps = va.load_applications()
    assert len(apps) == 1
    item = apps[0]
    assert item["prazo"] == "2027-01-15"
    assert item["status"] == "candidatado"
    assert item["distancia"] == "perto"
    assert item["score"] == 82
    assert item["ultimo_retorno"] == "Inscrição confirmada"
    cid = item["id"]

    va.main([
        "--atualizar-candidatura", cid, "--status", "teste",
        "--prazo", "2027-01-10", "--retorno", "Link do teste enviado",
    ])
    atualizado = va.load_applications()[0]
    assert atualizado["status"] == "teste"
    assert atualizado["prazo"] == "2027-01-10"
    assert atualizado["ultimo_retorno"] == "Link do teste enviado"

    nota = tmp_path / "Radar - Candidaturas.md"
    assert nota.exists()
    assert "Delta Exemplo" in nota.read_text(encoding="utf-8")

    # Só prazo, sem --status: não regride status "teste" para "candidatado"
    va.main(["--atualizar-candidatura", cid, "--prazo", "2027-01-12"])
    so_prazo = va.load_applications()[0]
    assert so_prazo["status"] == "teste"
    assert so_prazo["prazo"] == "2027-01-12"

    # ID inexistente → exit code 2 e nenhum item novo (o ciclo anterior já semeou o Claro 2027)
    n_antes = len(va.load_applications())
    with pytest.raises(SystemExit) as exc:
        va.main(["--atualizar-candidatura", "id-inexistente-xyz", "--status", "teste"])
    assert exc.value.code == 2
    assert len(va.load_applications()) == n_antes
    assert all(a.get("id") != "id-inexistente-xyz" for a in va.load_applications())


def test_cli_radar_idempotente_importa_json_ponte_sem_duplicar_nem_apagar_fonte(tmp_path, monkeypatch):
    monkeypatch.delenv("EMAIL_PASSWORD", raising=False)
    # Registro local pré-existente (fictício) + chave extra no topo do JSON
    preexistente = [{
        "vaga": "Estágio QA Fictício", "empresa": "ACME",
        "link": "https://acme.example.com/jobs/999", "status": "em_analise",
        "data_candidatura": "2026-12-20",
    }]
    va._CAND_FILE.write_text(
        json.dumps({"candidaturas": preexistente, "meta_topo_teste": "preservar"}, ensure_ascii=False),
        encoding="utf-8",
    )

    ponte_dir = Path(__import__("os").environ["RADAR_PONTE_DIR"])
    ponte_dir.mkdir(parents=True, exist_ok=True)
    fonte_muse = ponte_dir / "radar_candidaturas_muse.json"
    fonte_muse.write_text(json.dumps({
        "meta_gupy": 17,
        "candidaturas": [
            {
                # Mesma URL canônica do pré-existente, com UTM e status anterior: faz merge sem duplicar nem regredir
                "empresa": "ACME", "vaga": "Estágio QA Fictício",
                "link": "https://acme.example.com/jobs/999?utm_source=ponte",
                "status": "candidatado", "plataforma": "Gupy",
            },
            {
                "empresa": "Omega Ficticia", "vaga": "Estágio Desenvolvimento Python",
                "link": "https://omega.example.com/jobs/888", "status": "candidatado",
                "prazo": "2027-01-25", "plataforma": "Gupy",
            },
        ],
    }, ensure_ascii=False), encoding="utf-8")
    bytes_fonte_antes = fonte_muse.read_bytes()

    va.main(["--radar"])
    va.main(["--radar"])  # segundo ciclo idêntico não pode duplicar nem regredir

    apps = va.load_applications()
    # ACME (1) + Omega (1) + seed Claro 2027 (1) = 3
    assert len(apps) == 3
    assert sum(1 for a in apps if rc.chave_candidatura(a) == "claro-estagio-2027") == 1
    acme = next(a for a in apps if a["empresa"] == "ACME")
    assert acme["status"] == "em_analise", "merge de origem externa não pode regredir status mais avançado"

    claro = next(a for a in apps if rc.chave_candidatura(a) == "claro-estagio-2027")
    assert claro["status"] == "nao_candidatado", "seed Claro não pode assumir inscrição já feita"
    assert claro["prazo"] == "2027-01-14"

    assert not va._CAND_FILE.exists(), "JSON legado é migrado 1x e movido para backup (sem dados divididos)"
    assert any((tmp_path / "dados" / "backups").glob("candidaturas_*.json")), "backup do JSON legado existe"
    assert funil_store.ler_meta_topo(va._CAND_FILE).get("meta_topo_teste") == "preservar", (
        "chaves extras de topo devem ser preservadas no SQLite"
    )
    assert fonte_muse.read_bytes() == bytes_fonte_antes, "fonte JSON da ponte nunca deve ser apagada nem reescrita"

    nota_txt = (tmp_path / "Radar - Candidaturas.md").read_text(encoding="utf-8")
    assert "Claro" in nota_txt and "ACME" in nota_txt

    # Mesmo pedindo IMAP explicitamente, sem EMAIL_PASSWORD o ciclo pula IMAP sem erro
    r_imap = rc.executar_ciclo(
        apps_path=va._CAND_FILE,
        estado_path=tmp_path / "dados" / "radar_estado.json",
        nota_path=tmp_path / "Radar - Candidaturas.md",
        usar_imap=True, enviar_alertas=False,
    )
    assert r_imap["ok"] is True
    assert r_imap["imap"]["imap_usado"] is False
    assert len(va.load_applications()) == 3


def test_agente_candidaturas_cli_repassa_novos_campos(monkeypatch):
    monkeypatch.delenv("EMAIL_PASSWORD", raising=False)
    monkeypatch.setattr(sys, "argv", [
        "agente_candidaturas.py", "--registrar", "Estágio Redes", "--empresa", "Zeta Ficticia",
        "--link", "https://zeta.example.com/j/1", "--prazo", "2027-01-19", "--etapa", "inscricao",
        "--retorno", "Triagem iniciada", "--id-candidatura", "meu-id-001", "--proximo-passo", "Aguardar e-mail",
        "--local", "Taboão da Serra",
    ])
    ac.main()
    apps = va.load_applications()
    assert len(apps) == 1
    item = apps[0]
    assert item["id"] == "meu-id-001"
    assert item["prazo"] == "2027-01-19"
    assert item["ultimo_retorno"] == "Triagem iniciada"
    assert item["proximo_passo"] == "Aguardar e-mail"
    assert item["distancia"] == "perto"


# ---------------------------------------------------------------------------
# 6. Alertas por faixa: só marcam emitidos após envio confirmado (sem e-mail real)
# ---------------------------------------------------------------------------

def test_alertas_radar_so_marcam_emitidos_apos_sucesso(tmp_path, monkeypatch):
    monkeypatch.delenv("EMAIL_PASSWORD", raising=False)
    hoje = rc._hoje_date("2027-01-10")
    apps = [{
        "id": "app-alerta1", "vaga": "Estágio Exemplo", "empresa": "Empresa Exemplo",
        "link": "https://exemplo.example.com/jobs/1", "status": "teste", "etapa": "teste",
        "prazo": "2027-01-10",  # vence hoje → alerta crítico
    }]
    rc.salvar_apps(apps, tmp_path / "candidaturas.json")
    estado_p = tmp_path / "dados" / "radar_estado.json"
    nota_p = tmp_path / "Radar - Candidaturas.md"
    apps_p = tmp_path / "candidaturas.json"

    def _sender_falha(assunto, texto, html_corpo=None):
        raise RuntimeError("SMTP indisponivel (simulado)")

    r1 = rc.executar_ciclo(
        apps_path=apps_p, estado_path=estado_p, nota_path=nota_p,
        fontes_json=[], usar_imap=False, enviar_alertas=True, enviador_alertas=_sender_falha, hoje=hoje,
    )
    assert r1["ok"] is True
    assert r1["alertas"], "prazo hoje deveria gerar alerta"
    assert r1["enviado_externo"] is False
    assert r1["erro_envio"]
    assert r1["alertas_novos"], "falha no envio não pode marcar alertas como emitidos"

    chamadas = []

    def _sender_ok(assunto, texto, html_corpo=None):
        chamadas.append((assunto, texto, html_corpo))
        return True

    r2 = rc.executar_ciclo(
        apps_path=apps_p, estado_path=estado_p, nota_path=nota_p,
        fontes_json=[], usar_imap=False, enviar_alertas=True, enviador_alertas=_sender_ok, hoje=hoje,
    )
    assert r2["enviado_externo"] is True
    assert len(chamadas) == 1
    assert r2["alertas_novos"] == [], "após envio confirmado, mesma faixa não é reenviada"

    # Ciclo seguinte sem forçar: nada novo a enviar → zero chamadas extras
    r3 = rc.executar_ciclo(
        apps_path=apps_p, estado_path=estado_p, nota_path=nota_p,
        fontes_json=[], usar_imap=False, enviar_alertas=True, enviador_alertas=_sender_ok, hoje=hoje,
    )
    assert r3["enviado_externo"] is False
    assert len(chamadas) == 1


def test_enviador_alertas_vagas_agent_usa_envia_email_confirmado_e_propaga_erro(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    enviados = []
    monkeypatch.setattr(va, "envia_email", lambda html, assunto: enviados.append((assunto, html)))
    assert va._enviador_alertas_radar("Assunto X", "Texto X", "<p>HTML X</p>") is True
    assert len(enviados) == 1 and enviados[0][0] == "Assunto X" and "<p>HTML X</p>" in enviados[0][1]

    def _falha(html, assunto):
        raise RuntimeError("SMTP erro simulado")

    monkeypatch.setattr(va, "envia_email", _falha)
    with pytest.raises(RuntimeError):
        va._enviador_alertas_radar("Assunto Y", "Texto Y")


def test_conftest_isola_caminhos_reais_em_tmp_path(tmp_path):
    assert va._CAND_FILE.parent == tmp_path
    assert Path(va._VAULT) == tmp_path
    assert rc.caminho_candidaturas(None) == tmp_path / "candidaturas.json"
    assert rc.ESTADO_FILE.parent.parent == tmp_path


def test_backfill_metricas_semanais_preserva_dados_e_e_idempotente(tmp_path):
    apps_p = tmp_path / "candidaturas.json"
    estado_p = tmp_path / "dados" / "radar_estado.json"
    nota_p = tmp_path / "Radar - Candidaturas.md"
    legado = {
        "id": "app-legado001",
        "vaga": "Estagiário Suporte TI",
        "empresa": "Alfa Ficticia",
        "link": "https://alfa.example.com/vagas/77",
        "score": 88,
        "status": "candidatado",
        "data_candidatura": "2026-11-06",
        "notas": "Enviei CV pelo site fictício",
        "proximo_passo": "Aguardar retorno",
        "historico": [{"data": "2026-11-06T18:00:00", "tipo": "criacao", "texto": "registro inicial"}],
    }
    apps_p.write_text(json.dumps({"candidaturas": [legado]}, ensure_ascii=False), encoding="utf-8")

    r1 = rc.executar_ciclo(
        apps_path=apps_p, estado_path=estado_p, nota_path=nota_p,
        fontes_json=[], usar_imap=False, enviar_alertas=False, hoje="2026-12-31",
    )
    assert r1["ok"] is True
    assert not apps_p.exists(), "JSON legado migrado 1x para o SQLite (sem dados divididos)"
    salvo = rc.carregar_apps(apps_p)
    item = next(a for a in salvo if a["id"] == "app-legado001")
    # chaves de métricas semanais presentes
    for k in ("data_candidatura", "origem", "score", "distancia", "etapa", "prazo"):
        assert k in item, f"chave de métrica ausente após ciclo: {k}"
    assert item["etapa"] == "inscricao"
    assert item["origem"] == "manual"
    assert item["prazo"] == "" and item["distancia"] == ""
    # dados originais intactos
    assert item["score"] == 88
    assert item["status"] == "candidatado"
    assert item["notas"] == "Enviei CV pelo site fictício"
    assert item["data_candidatura"] == "2026-11-06"
    assert item["link"] == "https://alfa.example.com/vagas/77"
    assert item["historico"] == legado["historico"]

    # segundo ciclo: nada muda e o banco SQLite não é regravado
    db_p = funil_store.caminho_db(apps_p)
    bruto1 = db_p.read_bytes()
    mtime1 = db_p.stat().st_mtime_ns
    r2 = rc.executar_ciclo(
        apps_path=apps_p, estado_path=estado_p, nota_path=nota_p,
        fontes_json=[], usar_imap=False, enviar_alertas=False, hoje="2026-12-31",
    )
    assert r2["adicionados"] == 0 and r2["atualizados"] == 0
    assert db_p.read_bytes() == bruto1
    assert db_p.stat().st_mtime_ns == mtime1
    assert not apps_p.exists()

    # backfill direto não sobrescreve valores existentes não vazios
    custom = rc._preencher_metricas_ausentes([{
        "status": "candidatado", "etapa": "entrevista", "origem": "gupy", "score": 0, "prazo": "2027-01-20",
    }])[0]
    assert custom["etapa"] == "entrevista" and custom["origem"] == "gupy" and custom["prazo"] == "2027-01-20"
    assert custom["score"] == 0


def test_track_application_update_preenche_metricas_sem_sobrescrever_existentes():
    va._CAND_FILE.write_text(json.dumps({"candidaturas": [{
        "id": "app-legado002", "vaga": "Estágio Redes", "empresa": "Beta Ficticia",
        "link": "https://beta.example.com/jobs/55", "status": "candidatado", "score": 91,
        "notas": "nota original", "data_candidatura": "2026-12-01",
    }]}, ensure_ascii=False), encoding="utf-8")

    item = va.track_application(
        "Estágio Redes", status="candidatado", app_id="app-legado002",
    )
    for k in ("data_candidatura", "origem", "score", "distancia", "etapa", "prazo"):
        assert k in item
    assert item["etapa"] == "inscricao" and item["origem"] == "manual"
    assert item["score"] == 91 and item["notas"] == "nota original" and item["data_candidatura"] == "2026-12-01"
    assert len(item["historico"]) == 1
