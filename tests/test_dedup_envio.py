"""Testes da melhoria #2:
1) Dedup real de vagas entre dias/canais (URL canônica + chave empresa|título + estado entre canais).
2) Marcar como enviada (enviada_em) SOMENTE após envio confirmado (nunca em coleta, falha SMTP ou dry-run).
3) Seção "Novas desde o último envio" no e-mail HTML (e já enviadas separadas).
"""
import argparse
import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import db
import ia_vagas
import vagas_agent as va


@pytest.fixture(autouse=True)
def ambiente_isolado(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_FILE", tmp_path / "vagas.db")
    monkeypatch.setattr(db, "ESTADO_ENVIOS_FILE", tmp_path / "estado_envios_vagas.json")
    monkeypatch.delenv("PONTE_ESTADO_ENVIOS", raising=False)
    # Garante que nenhum teste toque arquivos do vault nem chame Gemini/HTTP
    monkeypatch.setattr(va, "OUT_FILE", tmp_path / "ultimas_vagas.json")
    monkeypatch.setattr(va, "HIST_FILE", tmp_path / "historico_vagas.json")
    monkeypatch.setattr(va, "BASE", tmp_path)
    monkeypatch.setattr(va, "EM_ACTIONS", True)
    monkeypatch.setattr(ia_vagas, "analisar_com_gemini", lambda *a, **k: (_ for _ in ()).throw(AssertionError("rede proibida")))
    return tmp_path


def _vaga(titulo="Estágio Python Backend", empresa="ACME", url="https://empresa.gupy.io/jobs/100", cidade="Campinas", score=88, **kw):
    base = {
        "titulo": titulo, "empresa": empresa, "url": url, "cidade": cidade, "score": score,
        "fonte": "Gupy", "motivos": ["Python", "Estágio"], "nivel_label": "Estágio",
        "sp_ok": True, "ti_ok": True, "modalidade": "Híbrido",
    }
    base.update(kw)
    return base


def _args(email=False, dry_run=False):
    return argparse.Namespace(email=email, dry_run=dry_run, telegram=False, ia=False)


def _coletar_simulado(vagas):
    """Simula a coleta real marcando `nova` via db.upsert_vaga (sem alterar arquivos de histórico)."""
    out = []
    for v in vagas:
        vc = dict(v)
        vc["nova"] = db.upsert_vaga(vc)
        out.append(vc)
    return va.ordenar_vagas(out), va.carrega_hist(), {"Gupy": len(out)}


def _contagem_linhas():
    c = sqlite3.connect(str(db.DB_FILE))
    try:
        return c.execute("SELECT COUNT(*) FROM vagas").fetchone()[0]
    finally:
        c.close()


# ---------- 1. Dedup entre dias, fontes e URLs ----------

def test_url_canonica_remove_tracking_fragmento_barra_e_caixa_de_host():
    u1 = "HTTPS://WWW.LinkedIn.com:443/jobs/view/12345/?utm_source=x&refId=9#top"
    u2 = "https://www.linkedin.com/jobs/view/12345"
    assert db.url_canonica(u1) == db.url_canonica(u2) == "https://www.linkedin.com/jobs/view/12345"
    assert db.url_hash(u1) == db.url_hash(u2)
    # Path sensível a caixa é preservado (só scheme e host são normalizados)
    assert db.url_canonica("https://EXAMPLE.com/Jobs/AbC/") == "https://example.com/Jobs/AbC"


def test_mesma_vaga_com_query_diferente_em_dias_diferentes_nao_duplica():
    assert db.upsert_vaga(_vaga(url="https://empresa.gupy.io/jobs/100/?utm_source=google")) is True
    assert db.upsert_vaga(_vaga(url="https://empresa.gupy.io/jobs/100/?utm_source=linkedin#vaga")) is True
    assert _contagem_linhas() == 1
    assert len(db.listar_novas()) == 1


def test_repost_com_outro_link_e_empresa_titulo_equivalentes_dedup():
    u_gupy = "https://empresa.gupy.io/jobs/100"
    u_li = "https://www.linkedin.com/jobs/view/999999/"
    assert db.upsert_vaga(_vaga(empresa="ACME Ltda.", titulo="Estágio em Python!", url=u_gupy)) is True
    # Dia seguinte / outra fonte: URL nova, mesma empresa+título com acento/pontuação/caixa diferentes
    assert db.upsert_vaga(_vaga(empresa="acme ltda", titulo="Estágio em Python", url=u_li)) is True
    novas = db.listar_novas()
    assert len(novas) == 1  # dedup entre fontes/dias por chave persistente empresa|título

    # Envia por uma URL e a outra URL equivalente também passa a constar como enviada
    db.marcar_enviadas([u_gupy], canal="smtp", vagas=[_vaga(empresa="ACME Ltda.", titulo="Estágio em Python!", url=u_gupy)])
    assert db.upsert_vaga(_vaga(empresa="ACME", titulo="Estágio em Python", url=u_li + "?trk=abc")) is False
    assert db.listar_novas() == []


def test_sem_empresa_ou_sem_titulo_nao_funde_vagas_diferentes():
    assert db.upsert_vaga(_vaga(titulo="Estágio Python", empresa="", url="https://a.com/1")) is True
    assert db.upsert_vaga(_vaga(titulo="Estágio Python", empresa="", url="https://b.com/2")) is True
    assert len(db.listar_novas()) == 2  # sem equivalência falsa quando falta empresa


def test_coleta_repetida_sem_envio_nao_perde_status_de_nova():
    """Reproduz o bug antigo: 35 vagas com novas=0 por terem sido apenas vistas na coleta."""
    for dia in range(3):
        assert db.upsert_vaga(_vaga(score=90)) is True, f"dia {dia} não deveria perder 'nova' antes de envio"
    assert len(db.listar_novas()) == 1
    assert va.executar  # módulo carregado


def test_migracao_banco_legado_preserva_dados_e_corrige_novas_zero(ambiente_isolado):
    # Cria vagas.db com o schema ANTIGO (sem enviada_em, chave_equiv, url_canon)
    caminho = ambiente_isolado / "legado.db"
    c = sqlite3.connect(str(caminho))
    c.execute("""CREATE TABLE vagas (
        id TEXT PRIMARY KEY, titulo TEXT, empresa TEXT, fonte TEXT, score INTEGER,
        url TEXT, primeira_vez TEXT, ultima_vez TEXT, status TEXT)""")
    c.execute(
        "INSERT INTO vagas (id, titulo, empresa, fonte, score, url, primeira_vez, ultima_vez, status) VALUES (?,?,?,?,?,?,?,?,?)",
        ("hash_antigo_16", "Estágio Python", "ACME", "Gupy", 85, "https://empresa.gupy.io/jobs/100?utm=x",
         "2026-12-30T08:00:00", "2026-12-30T18:00:00", "nova"),
    )
    c.execute(
        "INSERT INTO vagas (id, titulo, empresa, fonte, score, url, primeira_vez, ultima_vez, status) VALUES (?,?,?,?,?,?,?,?,?)",
        ("hash_env_legado", "Dev Junior", "Beta", "LinkedIn", 70, "https://beta.com/vaga/1",
         "2026-12-20T08:00:00", "2026-12-21T08:00:00", "enviada"),
    )
    c.commit()
    c.close()

    db.DB_FILE = caminho
    db.init_db()
    novas = db.listar_novas()
    # Só a que tem status='nova' (nunca teve envio confirmado) aparece como nova — a 'enviada' legada continua enviada
    assert [n["titulo"] for n in novas] == ["Estágio Python"]
    # E ao coletar a vaga de novo com outra query, continua nova=True (e mantém 2 linhas, sem apagar nada)
    assert db.upsert_vaga(_vaga(url="https://empresa.gupy.io/jobs/100?utm=y")) is True
    assert _contagem_linhas() == 2


# ---------- 2. Marcar enviada SOMENTE após envio confirmado ----------

def test_envio_confirmado_grava_enviada_em_e_impede_reenvio(ambiente_isolado, monkeypatch):
    enviados = []
    monkeypatch.setattr(va, "envia_email", lambda html, assunto: enviados.append((html, assunto)))
    monkeypatch.setattr(va, "coletar", lambda: _coletar_simulado([_vaga()]))

    assert va.executar(_args(email=True)) is True
    assert len(enviados) == 1
    assert "1 novas desde ultimo envio" in enviados[0][1]

    c = sqlite3.connect(str(db.DB_FILE))
    row = c.execute("SELECT status, enviada_em, ultimo_canal_envio FROM vagas").fetchone()
    c.close()
    assert row[0] == "enviada" and row[1] and row[2] == "smtp"
    assert db.listar_novas() == []
    assert va.HIST_FILE.exists()
    hist_salvo = set(json.loads(va.HIST_FILE.read_text(encoding="utf-8")))
    assert "https://empresa.gupy.io/jobs/100" in hist_salvo


def test_falha_smtp_nao_marca_como_enviada_e_nao_salva_historico(ambiente_isolado, monkeypatch):
    def smtp_falha(html, assunto):
        raise RuntimeError("SMTP authentication failed")

    monkeypatch.setattr(va, "envia_email", smtp_falha)
    monkeypatch.setattr(va, "coletar", lambda: _coletar_simulado([
        _vaga(url="https://empresa.gupy.io/jobs/1"),
        _vaga(titulo="Estágio Dados", url="https://empresa.gupy.io/jobs/2"),
    ]))

    assert va.executar(_args(email=True)) is False
    assert len(db.listar_novas()) == 2  # nada marcado como enviado!
    assert not va.HIST_FILE.exists()
    assert db.upsert_vaga(_vaga(url="https://empresa.gupy.io/jobs/1")) is True
    assert not db.ESTADO_ENVIOS_FILE.exists()  # estado externo também intocado em falha


def test_dry_run_gera_preview_mas_nao_marca_enviadas(ambiente_isolado, monkeypatch):
    spy = []
    monkeypatch.setattr(va, "envia_email", lambda h, a: spy.append(h))
    monkeypatch.setattr(va, "coletar", lambda: _coletar_simulado([_vaga()]))

    assert va.executar(_args(email=False, dry_run=True)) is True
    assert spy == []
    assert (ambiente_isolado / "preview.html").exists()
    assert "Novas desde o último envio" in (ambiente_isolado / "preview.html").read_text(encoding="utf-8")
    assert len(db.listar_novas()) == 1  # dry-run NÃO marca enviada
    assert not va.HIST_FILE.exists()
    assert db.upsert_vaga(_vaga()) is True


def test_somente_vagas_exibidas_no_email_sao_marcadas(ambiente_isolado, monkeypatch):
    captura = {}
    monkeypatch.setattr(va, "envia_email", lambda html, assunto: captura.update(html=html, assunto=assunto))
    lote = [
        _vaga(titulo=f"Estágio Python {i:02d}", url=f"https://empresa.gupy.io/jobs/{i}", score=95 - i)
        for i in range(20)
    ]
    monkeypatch.setattr(va, "coletar", lambda: _coletar_simulado(lote))
    assert va.executar(_args(email=True)) is True

    # 12 novas entram no e-mail; 8 ficam de fora e CONTINUAM novas para o próximo envio
    novas_restantes = db.listar_novas()
    assert len(novas_restantes) == 8
    html = captura["html"]
    for i in range(12):
        assert f"jobs/{i}\"" in html or f"jobs/{i}<" in html or f"/jobs/{i}\"" in html
    for v in novas_restantes:
        assert v["url"] not in html


# ---------- 3. Seção "Novas desde o último envio" no e-mail ----------

def test_secao_novas_e_recorrentes_no_segundo_envio(ambiente_isolado, monkeypatch):
    capturas = []
    monkeypatch.setattr(va, "envia_email", lambda html, assunto: capturas.append((html, assunto)))

    v1 = _vaga(titulo="Estágio Python Alpha", url="https://empresa.gupy.io/jobs/1")
    v2 = _vaga(titulo="Jovem Aprendiz Suporte Beta", url="https://empresa.gupy.io/jobs/2", nivel_label="Jovem Aprendiz")
    # Dia 1: ambas novas -> seção Novas
    monkeypatch.setattr(va, "coletar", lambda: _coletar_simulado([v1, v2]))
    assert va.executar(_args(email=True)) is True
    html1 = capturas[0][0]
    assert "Novas desde o último envio" in html1
    assert "Ainda abertas (já enviadas antes)" not in html1
    assert html1.index("Estágio Python Alpha") < html1.index("Jovem Aprendiz Suporte Beta")  # Estágio antes de JA
    c1 = sqlite3.connect(str(db.DB_FILE))
    env_dia1_v1 = c1.execute("SELECT enviada_em FROM vagas WHERE url_canon=?", ("https://empresa.gupy.io/jobs/1",)).fetchone()[0]
    c1.close()
    assert env_dia1_v1

    # Dia 2: v1 e v2 já enviadas + 1 vaga nova v3
    v3 = _vaga(titulo="Estágio Dados Gamma", url="https://empresa.gupy.io/jobs/3", score=80)
    monkeypatch.setattr(va, "coletar", lambda: _coletar_simulado([v1, v2, v3]))
    assert va.executar(_args(email=True)) is True
    html2, assunto2 = capturas[1]
    assert "1 novas desde ultimo envio" in assunto2
    pos_sec_novas = html2.index("Novas desde o último envio")
    pos_sec_rec = html2.index("Ainda abertas (já enviadas antes)")
    assert pos_sec_novas < pos_sec_rec

    sec_novas_html = html2[pos_sec_novas:pos_sec_rec]
    sec_rec_html = html2[pos_sec_rec:]
    assert "Estágio Dados Gamma" in sec_novas_html
    assert "Estágio Python Alpha" not in sec_novas_html
    assert "Estágio Python Alpha" in sec_rec_html and "Jovem Aprendiz Suporte Beta" in sec_rec_html
    # Badge NOVA só aparece na seção de novas
    assert sec_novas_html.count(">NOVA</span>") == 1
    assert ">NOVA</span>" not in sec_rec_html

    # enviada_em da v1 NÃO é sobrescrito no 2º envio (data do 1º envio confirmado preservada)
    c = sqlite3.connect(str(db.DB_FILE))
    datas = dict(c.execute("SELECT url_canon, enviada_em FROM vagas").fetchall())
    c.close()
    assert datas["https://empresa.gupy.io/jobs/1"] == env_dia1_v1
    assert datas["https://empresa.gupy.io/jobs/3"] >= env_dia1_v1


def test_secao_novas_vazia_mostra_mensagem_honesta():
    vagas = [dict(_vaga(), nova=False)]
    html = va.monta_html(vagas)
    assert "Novas desde o último envio" in html
    assert "Nenhuma vaga nova desde o último envio confirmado" in html
    assert "Ainda abertas (já enviadas antes)" in html


# ---------- 4. Dedup entre canais (Muse Gmail ↔ bot SMTP) ----------

def test_registro_externo_muse_impede_bot_de_reenviar_mesmo_com_outra_url(ambiente_isolado):
    url_muse = "https://empresa.gupy.io/jobs/555/?utm_source=gmail"
    db.registrar_envio_externo([url_muse], canal="muse-gmail")

    assert db.ESTADO_ENVIOS_FILE.exists()
    bruto = db.ESTADO_ENVIOS_FILE.read_text(encoding="utf-8")
    dados = json.loads(bruto)
    assert "https://empresa.gupy.io/jobs/555" in dados["urls"]
    assert "senha" not in bruto.lower()

    # Bot local nem tinha essa vaga no SQLite, mas sabe pelo estado compartilhado que a Muse já enviou
    assert db.upsert_vaga(_vaga(url="https://empresa.gupy.io/jobs/555")) is False
    # E repost com URL de LinkedIn da mesma vaga que a Muse listou com titulo/empresa:
    db.registrar_envio_externo(
        ["https://empresa.gupy.io/jobs/777"],
        canal="muse-gmail",
        vagas=[_vaga(titulo="Estágio Java", empresa="Beta", url="https://empresa.gupy.io/jobs/777")],
    )
    # Outra URL (LinkedIn) da MESMA empresa+título enviada pela Muse também não volta como nova
    assert db.upsert_vaga(_vaga(titulo="Estágio Java", empresa="Beta", url="https://linkedin.com/jobs/view/777")) is False
    assert db.upsert_vaga(_vaga(url="https://empresa.gupy.io/jobs/777?x=1")) is False


def test_estado_externo_funciona_mesmo_se_banco_local_reiniciar(ambiente_isolado):
    db.marcar_enviadas(["https://empresa.gupy.io/jobs/300"], canal="smtp")
    # Simula outro canal/DB novo no PC com o mesmo arquivo de estado na ponte
    (ambiente_isolado / "vagas.db").unlink()
    assert db.upsert_vaga(_vaga(url="https://empresa.gupy.io/jobs/300?src=novo")) is False


def test_estado_externo_desativado_fora_do_pc_sem_env_explicita(ambiente_isolado):
    caminho_ponte = ambiente_isolado / "ponte" / "estado.json"
    caminho_ponte.parent.mkdir()
    assert db._resolver_estado_envios_padrao(nome_os="posix", caminho_ponte=caminho_ponte) is None
    assert db._resolver_estado_envios_padrao(nome_os="nt", caminho_ponte=caminho_ponte) == caminho_ponte
    assert db._resolver_estado_envios_padrao(
        nome_os="nt", caminho_ponte=ambiente_isolado / "inexistente" / "estado.json"
    ) is None


def test_ler_urls_de_arquivo_txt_e_json(ambiente_isolado):
    txt = ambiente_isolado / "envio.txt"
    txt.write_text("# comentário\nhttps://a.com/1\n\n  https://b.com/2  \n", encoding="utf-8")
    urls, vagas = db.ler_urls_de_arquivo(txt)
    assert urls == ["https://a.com/1", "https://b.com/2"] and vagas == []

    js = ambiente_isolado / "envio.json"
    js.write_text(json.dumps({"vagas": [_vaga(url="https://a.com/9")]}), encoding="utf-8")
    urls, vagas = db.ler_urls_de_arquivo(js)
    assert urls == ["https://a.com/9"] and vagas[0]["empresa"] == "ACME"

    js2 = ambiente_isolado / "urls.json"
    js2.write_text(json.dumps(["https://a.com/8"]), encoding="utf-8")
    urls, _ = db.ler_urls_de_arquivo(js2)
    assert urls == ["https://a.com/8"]


def test_cli_db_py_registrar_envio_arquivo_isolado(ambiente_isolado):
    # Copia db.py para tmp_path para que Path(__file__).parent/vagas.db aponte para tmp_path (nunca o banco real!)
    shutil.copy(Path(db.__file__), ambiente_isolado / "db.py")
    lista = ambiente_isolado / "muse_urls.json"
    lista.write_text(json.dumps(["https://empresa.gupy.io/jobs/900"]), encoding="utf-8")

    import os
    env = dict(os.environ, PONTE_ESTADO_ENVIOS=str(ambiente_isolado / "estado_cli.json"))
    r = subprocess.run(
        [sys.executable, str(ambiente_isolado / "db.py"), "registrar-envio-arquivo", "muse-gmail", str(lista)],
        cwd=str(ambiente_isolado), env=env, capture_output=True, text=True, timeout=30,
    )
    assert r.returncode == 0, r.stderr
    assert "1 URL(s)" in r.stdout
    r2 = subprocess.run(
        [sys.executable, str(ambiente_isolado / "db.py"), "listar-novas"],
        cwd=str(ambiente_isolado), env=env, capture_output=True, text=True, timeout=30,
    )
    assert r2.returncode == 0 and "0 vaga(s)" in r2.stdout
