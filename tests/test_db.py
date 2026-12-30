from pathlib import Path

import pytest

import db


@pytest.fixture(autouse=True)
def tmp_db(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_FILE", tmp_path / "test.db")
    monkeypatch.setattr(db, "ESTADO_ENVIOS_FILE", tmp_path / "estado_envios_vagas.json")
    monkeypatch.delenv("PONTE_ESTADO_ENVIOS", raising=False)
    db.init_db()
    yield


def test_insercao_e_dedup_por_url_canonica():
    v = {"titulo": "Estágio Python", "empresa": "X", "fonte": "Gupy", "score": 80, "url": "https://example.com/1"}
    assert db.upsert_vaga(v) is True  # ainda não enviada com confirmação
    # Coletar de novo NÃO apaga o status de "nova" antes do envio confirmado, mas continua deduplicado no banco
    v_com_utm = dict(v, url="https://EXAMPLE.com:443/1/?utm_source=linkedin")
    assert db.upsert_vaga(v_com_utm) is True
    assert len(db.listar_novas()) == 1  # 1 linha lógica no banco, sem duplicar

    # Depois de envio confirmado, deixa de ser nova
    db.marcar_enviadas([v["url"]], canal="smtp")
    assert db.upsert_vaga(v) is False
    assert db.upsert_vaga(v_com_utm) is False


def test_deteccao_novas():
    v = {"titulo": "Estágio Python", "empresa": "X", "fonte": "Gupy", "score": 80, "url": "https://example.com/2"}
    db.upsert_vaga(v)
    novas = db.listar_novas()
    assert len(novas) == 1
    db.marcar_enviadas(["https://example.com/2"])
    assert len(db.listar_novas()) == 0
