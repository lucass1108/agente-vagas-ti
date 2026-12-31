"""Utilitário de migração pontual de arquivos legados para SQLite (execução manual).

- Histórico de URLs vistas (`historico_vagas.json`) -> `vagas.db` (somente vagas coletadas/envios).
- Candidaturas pessoais (`candidaturas.json`) -> banco **privado separado** do funil
  (`dados/funil_candidaturas.db`) via `funil_store.migrar_json_legado` — nunca grava candidaturas
  em `vagas.db` (que é cacheado no GitHub Actions) e nunca faz dual-write.

Uso: `python migrar_para_sqlite.py`
"""
from __future__ import annotations

import json
from pathlib import Path

import db
import funil_store

BASE = Path(__file__).parent


def main() -> int:
    pasta_backup = BASE / "dados" / "backups"
    pasta_backup.mkdir(parents=True, exist_ok=True)

    hist_file = BASE / "historico_vagas.json"
    if hist_file.is_file():
        import shutil

        shutil.copy2(hist_file, pasta_backup / "historico_vagas.json")

    db.init_db()

    if hist_file.is_file():
        try:
            urls = json.loads(hist_file.read_text(encoding="utf-8"))
            if isinstance(urls, list):
                for u in urls:
                    db.upsert_vaga({"titulo": "", "empresa": "", "fonte": "", "score": 0, "url": u})
                print(f"URLs de histórico processadas em vagas.db: {len(urls)}")
        except Exception as e:
            print(f"Erro ao migrar histórico de vagas: {e}")

    r_cand = funil_store.migrar_json_legado(apps_path=BASE / "candidaturas.json")
    print("Funil (SQLite privado separado):", json.dumps(r_cand, ensure_ascii=False))
    print("Backups em:", pasta_backup)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
