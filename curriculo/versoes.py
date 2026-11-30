import json
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).parent.parent
VERSOES_DIR = BASE / "dados" / "curriculo" / "versoes"
VERSOES_DIR.mkdir(parents=True, exist_ok=True)
VERSOES_FILE = VERSOES_DIR / "historico.json"


def _load():
    if VERSOES_FILE.exists():
        return json.loads(VERSOES_FILE.read_text(encoding="utf-8"))
    return []


def _save(data):
    VERSOES_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def nova_versao(curriculo, instrucao):
    hist = _load()
    v = len(hist) + 1
    entry = {"versao": v, "data": datetime.now().isoformat(), "instrucao": instrucao, "curriculo": curriculo}
    hist.append(entry)
    _save(hist)
    return v


def listar():
    return _load()


def desfazer():
    hist = _load()
    if len(hist) < 2:
        return None
    hist.pop()
    _save(hist)
    return hist[-1]["curriculo"] if hist else None