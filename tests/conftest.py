import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def _isolar_candidaturas_e_radar(monkeypatch, tmp_path):
    """Garante que NENHUM teste leia ou grave candidaturas/radar/ponte reais.

    Arquivos reais protegidos: candidaturas.json, dados/radar_estado.json,
    Radar - Candidaturas.md e o radar_candidaturas_muse.json da ponte privada local.
    Testes que precisam de caminhos especificos podem fazer monkeypatch normalmente
    por cima (monkeypatch do proprio teste vence o autouse).
    """
    import db as _db
    import vagas_agent as va

    # VAULT_PATH alinha radar_candidaturas.caminho_candidaturas(None) com va._CAND_FILE
    # (ambos apontam para tmp_path / "candidaturas.json", nunca para o arquivo real).
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("RADAR_PONTE_DIR", str(tmp_path / "ponte_privada"))
    monkeypatch.delenv("FUNIL_DB_PATH", raising=False)
    # Garante que nenhum teste leia IMAP real nem envie Telegram/SMTP por acidente
    monkeypatch.delenv("EMAIL_PASSWORD", raising=False)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    monkeypatch.delenv("PONTE_ESTADO_ENVIOS", raising=False)
    monkeypatch.setattr(va, "_CAND_FILE", tmp_path / "candidaturas.json", raising=False)
    monkeypatch.setattr(va, "_VAULT", tmp_path, raising=False)
    monkeypatch.setattr(va, "OUT_FILE", tmp_path / "ultimas_vagas.json", raising=False)
    monkeypatch.setattr(va, "HIST_FILE", tmp_path / "historico_vagas.json", raising=False)
    monkeypatch.setattr(_db, "DB_FILE", tmp_path / "vagas.db", raising=False)
    monkeypatch.setattr(_db, "ESTADO_ENVIOS_FILE", tmp_path / "estado_envios_vagas.json", raising=False)
    try:
        import radar_candidaturas as rc

        monkeypatch.setattr(rc, "ESTADO_FILE", tmp_path / "dados" / "radar_estado.json", raising=False)
        monkeypatch.setattr(rc, "NOTA_FILE", tmp_path / "Radar - Candidaturas.md", raising=False)
        monkeypatch.setattr(rc, "IMPORT_JSON_LOCAL", tmp_path / "dados" / "radar_import.json", raising=False)
    except Exception:
        pass
    yield
