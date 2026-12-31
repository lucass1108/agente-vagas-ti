"""Testes determinísticos de persistência, dedup, exportação e CLI do Extrator de Vagas."""
from __future__ import annotations

import csv
import io
import json

import pytest

import db
import extrator_cli
import extrator_store
import vagas_agent


@pytest.fixture(autouse=True)
def isolamento(monkeypatch, tmp_path):
    """Nenhum teste toca candidaturas.json, vagas.db, dados/ ou historico_vagas.json reais."""
    monkeypatch.setattr(extrator_store, "HISTORICO_FILE", tmp_path / "extrator_historico.json")
    monkeypatch.setattr(vagas_agent, "_CAND_FILE", tmp_path / "candidaturas.json")
    monkeypatch.setattr(db, "DB_FILE", tmp_path / "vagas.db")
    monkeypatch.setattr(db, "ESTADO_ENVIOS_FILE", tmp_path / "estado_envios_vagas.json")
    monkeypatch.delenv("PONTE_ESTADO_ENVIOS", raising=False)


def _dados(**kw):
    base = {
        "empresa": "Tech Soluções SP",
        "cargo": "Estágio em Python",
        "stack": ["Python", "SQL", "Git"],
        "senioridade": "estágio",
        "modalidade": "hibrido",
        "salario": "R$ 1.800,00",
        "local": "São Paulo - SP",
        "requisitos": ["Conhecimento em Python", "Banco de dados SQL"],
        "ats_keywords": ["python", "sql", "git"],
        "url": "https://vagas.example.com/estagio-python-101",
    }
    base.update(kw)
    return base


def _fake_cli_parser(dados):
    def _extrair(texto, url=""):
        d = dict(dados)
        if url:
            d["url"] = url
        return d
    return _extrair


@pytest.fixture
def cli_isolado(monkeypatch):
    """Isola os testes de CLI do parser do Agente A (determinísticos 100%)."""
    monkeypatch.setattr(extrator_cli, "extrair_vaga", _fake_cli_parser(_dados()))
    monkeypatch.setattr(extrator_cli, "validar_extracao", lambda d: [])
    return monkeypatch


# ---------- Salvamento e deduplicação ----------

def test_salva_uma_vez_e_registra_candidatura_e_historico():
    dados = _dados()
    res = extrator_store.salvar_candidatura_confirmada(dados)

    assert res["salvo"] is True
    assert res["duplicada"] is False
    assert res["hash"] == extrator_store.hash_vaga_extraida(dados)
    assert set(res["registro"]["dados"]) == set(extrator_store._CHAVES_SPEC)

    apps = vagas_agent.load_applications()
    assert len(apps) == 1
    assert apps[0]["vaga"] == dados["cargo"]
    assert apps[0]["empresa"] == dados["empresa"]
    assert apps[0]["link"] == dados["url"]
    assert apps[0]["status"] == "candidatado"

    hist = extrator_store.listar_historico()
    assert len(hist) == 1
    assert hist[0]["hash"] == res["hash"]
    assert hist[0]["url_canon"] == db.url_canonica(dados["url"])
    assert hist[0]["dados"]["stack"] == ["Python", "SQL", "Git"]


def test_duplicata_mesma_vaga_com_acento_caixa_espaco_nao_sobrescreve_status():
    primeiro = extrator_store.salvar_candidatura_confirmada(_dados(), status="entrevista")
    assert primeiro["salvo"] is True

    variante = _dados(
        empresa="  tech solucoes sp  ",
        cargo="ESTAGIO  EM  PYTHON",
        local="sao paulo, sp",
    )
    segundo = extrator_store.salvar_candidatura_confirmada(variante, status="rejeitado")

    assert segundo["salvo"] is False
    assert segundo["duplicada"] is True
    assert "empresa+cargo+local" in segundo["motivo"]
    assert len(vagas_agent.load_applications()) == 1
    assert vagas_agent.load_applications()[0]["status"] == "entrevista"
    assert len(extrator_store.listar_historico()) == 1


def test_duplicata_mesma_url_com_utm_diferente():
    primeiro = _dados(url="https://vagas.example.com/job/77?utm_source=gupy")
    assert extrator_store.salvar_candidatura_confirmada(primeiro)["salvo"] is True

    segundo = _dados(
        cargo="Analista de Dados Júnior",
        url="https://VAGAS.EXAMPLE.com:443/job/77/?utm_medium=email&utm_campaign=x",
    )
    res = extrator_store.salvar_candidatura_confirmada(segundo)

    assert res["duplicada"] is True
    assert "URL" in res["motivo"]
    assert len(vagas_agent.load_applications()) == 1
    assert len(extrator_store.listar_historico()) == 1


def test_duplicata_url_ja_existente_em_candidaturas():
    vagas_agent.track_application(
        title="Outra Vaga", status="candidatado",
        link="https://empresa.com/vagas/42?utm_source=linkedin", empresa="Outra Empresa",
    )
    res = extrator_store.salvar_candidatura_confirmada(
        _dados(url="https://empresa.com/vagas/42"),
    )

    assert res["duplicada"] is True
    assert "URL" in res["motivo"] and "candidaturas" in res["motivo"]
    assert len(vagas_agent.load_applications()) == 1
    assert not extrator_store._hist_path().exists()


def test_duplicata_empresa_cargo_ja_existente_em_candidaturas():
    vagas_agent.track_application(
        title="Estágio em Python", status="em_analise",
        link="", empresa="Tech Soluções SP",
    )
    res = extrator_store.salvar_candidatura_confirmada(_dados())

    assert res["duplicada"] is True
    assert "empresa+cargo" in res["motivo"]
    assert len(vagas_agent.load_applications()) == 1
    assert vagas_agent.load_applications()[0]["status"] == "em_analise"


def test_empresa_vazia_nao_grava_nada(tmp_path):
    res = extrator_store.salvar_candidatura_confirmada(_dados(empresa="   "))

    assert res["salvo"] is False
    assert res["duplicada"] is False
    assert "obrigatórios" in res["erro"]
    assert not (tmp_path / "candidaturas.json").exists()
    assert not (tmp_path / "extrator_historico.json").exists()


def test_cargo_vazio_nao_grava_nada(tmp_path):
    res = extrator_store.salvar_candidatura_confirmada(_dados(cargo=""))

    assert res["salvo"] is False
    assert "obrigatórios" in res["erro"]
    assert not (tmp_path / "candidaturas.json").exists()
    assert not (tmp_path / "extrator_historico.json").exists()


def test_status_invalido_nao_grava_nada(tmp_path):
    res = extrator_store.salvar_candidatura_confirmada(_dados(), status="inexistente")

    assert res["salvo"] is False
    assert res["duplicada"] is False
    assert "Status inválido" in res["erro"]
    assert not (tmp_path / "candidaturas.json").exists()
    assert not (tmp_path / "extrator_historico.json").exists()


def test_falha_track_application_nao_cria_historico(monkeypatch, tmp_path):
    def _falha(**kw):
        raise RuntimeError("disk full")

    monkeypatch.setattr(vagas_agent, "track_application", _falha)
    res = extrator_store.salvar_candidatura_confirmada(_dados())

    assert res["salvo"] is False
    assert res["duplicada"] is False
    assert res["erro"] == "Falha ao gravar candidatura: RuntimeError"
    assert not (tmp_path / "extrator_historico.json").exists()


def test_falha_upsert_vaga_nao_impede_salvamento(monkeypatch):
    def _falha(v):
        raise OSError("sqlite locked")

    monkeypatch.setattr(db, "upsert_vaga", _falha)
    res = extrator_store.salvar_candidatura_confirmada(_dados())

    assert res["salvo"] is True
    assert len(vagas_agent.load_applications()) == 1
    assert len(extrator_store.listar_historico()) == 1


def test_upsert_vaga_do_store_nao_marca_como_enviada():
    dados = _dados()
    res = extrator_store.salvar_candidatura_confirmada(dados)
    assert res["salvo"] is True

    novas = db.listar_novas()
    uc = db.url_canonica(dados["url"])
    encontradas = [v for v in novas if v.get("url_canon") == uc]
    assert len(encontradas) == 1
    assert encontradas[0]["enviada_em"] is None
    assert encontradas[0]["status"] == "nova"


def test_notas_sao_resumo_curto_sem_texto_bruto():
    dados = _dados(
        stack=[f"Tech{i}" for i in range(12)],
        requisitos=["REQUISITO_ENORME " * 40],
        ats_keywords=["KEYWORD_ENORME " * 40],
    )
    res = extrator_store.salvar_candidatura_confirmada(dados, notas="Nota do Lucas")

    notas = vagas_agent.load_applications()[0]["notas"]
    assert "Nota do Lucas" in notas
    assert "estágio" in notas and "hibrido" in notas
    assert "Stack:" in notas and "Tech7" in notas and "Tech8" not in notas
    assert "REQUISITO_ENORME" not in notas and "KEYWORD_ENORME" not in notas
    assert len(notas) < 400
    # Os 10 campos da spec seguem completos no registro do histórico
    assert len(res["registro"]["dados"]["requisitos"]) == 1


# ---------- Score ----------

def test_score_estimado_entre_0_e_100_e_estagio_python_sp_maior_que_senior():
    estagio = extrator_store.score_estimado(_dados())
    senior = extrator_store.score_estimado(_dados(
        senioridade="sênior", stack=[], cargo="Analista de Suporte", local="Rio de Janeiro - RJ",
    ))
    assert isinstance(estagio, int) and 0 <= estagio <= 100
    assert isinstance(senior, int) and 0 <= senior <= 100
    assert estagio > senior
    assert estagio == 40 + 30 + 6 + 5  # base + estágio + 3 skills + SP


def test_score_estimado_limites_e_remoto():
    minimo = extrator_store.score_estimado(_dados(
        senioridade="sênior", stack=[], cargo="Gerente", local="Curitiba - PR",
    ))
    remoto = extrator_store.score_estimado(_dados(
        senioridade="jovem aprendiz", stack=["python", "sql", "mysql", "flask", "git", "excel", "html", "css", "linux", "redes"],
        local="Remoto",
    ))
    assert minimo == 30  # 40 - 10
    assert remoto == 93  # 40 + 28 + 20 (teto de skills) + 5 (remoto)


# ---------- Histórico e exportação ----------

def test_exportar_json_parseavel_com_registros():
    assert json.loads(extrator_store.exportar_json()) == []
    extrator_store.salvar_candidatura_confirmada(_dados())
    dados_exportados = json.loads(extrator_store.exportar_json())
    assert isinstance(dados_exportados, list) and len(dados_exportados) == 1
    assert dados_exportados[0]["dados"]["cargo"] == "Estágio em Python"
    assert dados_exportados == extrator_store.listar_historico()


def test_exportar_csv_cabecalho_colunas_e_escape_ponto_e_virgula():
    extrator_store.salvar_candidatura_confirmada(_dados(
        salario="R$ 1.800,00; + vale-refeição",
        stack=["Python", "SQL"],
    ))
    csv_str = extrator_store.exportar_csv()
    linhas = list(csv.reader(io.StringIO(csv_str), delimiter=";"))

    assert linhas[0] == [
        "data_salvamento", "empresa", "cargo", "senioridade", "modalidade",
        "salario", "local", "url", "stack", "requisitos", "ats_keywords",
        "status", "score", "hash",
    ]
    assert len(linhas) == 2
    assert all(len(linha) == 14 for linha in linhas)
    assert linhas[1][5] == "R$ 1.800,00; + vale-refeição"
    assert linhas[1][8] == "Python | SQL"
    assert linhas[1][13] == extrator_store.listar_historico()[0]["hash"]


def test_exportar_csv_lista_vazia_gera_so_cabecalho():
    linhas = list(csv.reader(io.StringIO(extrator_store.exportar_csv([])), delimiter=";"))
    assert len(linhas) == 1 and len(linhas[0]) == 14
    assert linhas[0][0] == "data_salvamento"


def test_listar_historico_arquivo_corrompido_retorna_vazio(tmp_path):
    h = tmp_path / "extrator_historico.json"
    h.write_text("{lixo", encoding="utf-8")
    assert extrator_store.listar_historico() == []
    # Ainda permite salvar normalmente tratando o histórico como vazio
    assert extrator_store.salvar_candidatura_confirmada(_dados())["salvo"] is True
    assert len(extrator_store.listar_historico()) == 1


def test_listar_historico_formato_lista_antiga_tolerado(tmp_path):
    registro = {"hash": "abc", "dados": _dados()}
    (tmp_path / "extrator_historico.json").write_text(
        json.dumps([registro], ensure_ascii=False), encoding="utf-8",
    )
    assert extrator_store.listar_historico() == [registro]


def test_listar_historico_sem_arquivo_nao_cria_arquivo(tmp_path):
    assert extrator_store.listar_historico() == []
    assert not (tmp_path / "extrator_historico.json").exists()


# ---------- CLI ----------

def test_cli_preview_gate_nao_grava_nada(cli_isolado, capsys, tmp_path):
    rc = extrator_cli.main(["--texto", "texto colado da vaga"])
    out = capsys.readouterr().out

    assert rc == 0
    assert "Estágio em Python" in out
    assert "[GATE] Nada foi salvo" in out
    assert "--confirmar" in out
    assert not (tmp_path / "candidaturas.json").exists()
    assert not (tmp_path / "extrator_historico.json").exists()


def test_cli_confirmar_grava_e_segunda_chamada_avisa_duplicada(cli_isolado, capsys, tmp_path):
    argv = ["--texto", "texto colado da vaga", "--confirmar"]

    rc1 = extrator_cli.main(argv)
    out1 = capsys.readouterr().out
    assert rc1 == 0 and "[OK] Candidatura salva" in out1
    assert len(vagas_agent.load_applications()) == 1
    assert len(extrator_store.listar_historico()) == 1

    rc2 = extrator_cli.main(argv)
    out2 = capsys.readouterr().out
    assert rc2 == 0 and "[DUPLICADA]" in out2
    assert len(vagas_agent.load_applications()) == 1
    assert len(extrator_store.listar_historico()) == 1
    import funil_store
    assert funil_store.caminho_db(tmp_path / "candidaturas.json").exists()
    assert not (tmp_path / "candidaturas.json").exists(), "funil grava só no SQLite, sem JSON paralelo"
    assert (tmp_path / "extrator_historico.json").exists()


def test_cli_confirmar_dados_incompletos_retorna_2_e_nao_grava(cli_isolado, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(extrator_cli, "extrair_vaga", _fake_cli_parser(_dados(empresa="", cargo="")))

    rc = extrator_cli.main(["--texto", "vaga sem empresa e cargo", "--confirmar"])
    out = capsys.readouterr().out

    assert rc == 2
    assert "Nada foi salvo" in out
    assert not (tmp_path / "candidaturas.json").exists()
    assert not (tmp_path / "extrator_historico.json").exists()


def test_cli_listar_e_exportar_json_e_csv(cli_isolado, capsys, tmp_path):
    extrator_store.salvar_candidatura_confirmada(_dados())

    rc_lista = extrator_cli.main(["--listar"])
    out_lista = capsys.readouterr().out
    assert rc_lista == 0
    assert "1 candidatura(s)" in out_lista
    assert "Estágio em Python — Tech Soluções SP" in out_lista

    j = tmp_path / "backup" / "historico.json"
    c = tmp_path / "backup" / "historico.csv"
    assert extrator_cli.main(["--exportar-json", str(j)]) == 0
    assert extrator_cli.main(["--exportar-csv", str(c)]) == 0
    assert len(json.loads(j.read_text(encoding="utf-8"))) == 1
    assert c.read_text(encoding="utf-8").startswith("data_salvamento;empresa;cargo;")


def test_cli_listar_vazio_mensagem_amigavel(cli_isolado, capsys):
    assert extrator_cli.main(["--listar"]) == 0
    assert "Nenhuma candidatura" in capsys.readouterr().out


def test_cli_texto_arquivo_inexistente_retorna_2_sem_gravar(cli_isolado, capsys, tmp_path):
    rc = extrator_cli.main(["--texto-arquivo", str(tmp_path / "nao_existe.txt"), "--confirmar"])
    capturado = capsys.readouterr()

    assert rc == 2
    assert "ERRO" in capturado.err or "erro" in capturado.out.lower()
    assert not (tmp_path / "candidaturas.json").exists()
    assert not (tmp_path / "extrator_historico.json").exists()


def test_cli_texto_arquivo_valido_em_modo_preview(cli_isolado, capsys, tmp_path):
    arquivo = tmp_path / "vaga.md"
    arquivo.write_text("Tech Soluções SP — Estágio em Python", encoding="utf-8")

    rc = extrator_cli.main(["--texto-arquivo", str(arquivo)])
    out = capsys.readouterr().out

    assert rc == 0
    assert "[GATE] Nada foi salvo" in out
    assert not (tmp_path / "candidaturas.json").exists()


def test_cli_sem_argumentos_imprime_ajuda(cli_isolado, capsys):
    assert extrator_cli.main([]) == 0
    assert "usage:" in capsys.readouterr().out
