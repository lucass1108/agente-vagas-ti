import pytest
from unittest.mock import patch

import vagas_agent as va


def test_fonte_falha_nao_quebra_coleta(monkeypatch):
    # Hermético (sem HTTP real e sem tocar vagas.db/historico real — isolados no conftest):
    # Gupy/Adzuna simulados em memória e Bing forçado a falhar com timeout.
    va.FONTES_COM_FALHA.clear()
    va.FONTES_DESATIVADAS.clear()

    def boom(*a, **k):
        raise Exception("timeout")

    monkeypatch.setattr(va, "buscar_gupy", lambda *a, **k: [])
    monkeypatch.setattr(va, "buscar_gupy_varredura_sp", lambda *a, **k: [])
    monkeypatch.setattr(va, "buscar_bing", boom)
    # Adzuna sem chaves (desativada), restaurado pelo monkeypatch ao fim do teste
    monkeypatch.setattr(va, "ADZUNA_ID", "")
    monkeypatch.setattr(va, "ADZUNA_KEY", "")
    vagas, hist, stats = va.coletar()
    assert isinstance(vagas, list)
    # Bing deve estar na lista de falhas
    assert "Bing" in va.FONTES_COM_FALHA
