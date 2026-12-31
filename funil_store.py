"""Adaptador único de persistência do funil de candidaturas em SQLite (privado, stdlib apenas).

Princípios:
- **SQLite é a única fonte viva do funil local** — nada de manter `candidaturas.json` e banco
  gravados em paralelo ("sem dados divididos"). Todas as leituras/escritas de funil passam por aqui
  (`vagas_agent.load_applications`/`save_applications`/`track_application`,
  `radar_candidaturas.carregar_apps`/`salvar_apps`, UI e CLIs).
- **Banco privado e gitignored:** fica em `dados/funil_candidaturas.db` (pasta `dados/` já está no
  `.gitignore`), separado do `vagas.db` de vagas coletadas (que é cacheado no GitHub Actions).
  Override explícito por `db_path` ou variável de ambiente `FUNIL_DB_PATH` (usada em testes).
- **Importação única e não destrutiva do JSON legado:** na primeira abertura, se `candidaturas.json`
  existir e ainda não tiver sido migrado para este banco, faz backup, importa itens + histórico de
  eventos (`candidatura_eventos`) + chaves extras de topo (`funil_meta`) numa única transação e move
  o JSON original para `dados/backups/` (nunca apaga sem cópia e nunca reimporta em ciclo seguinte).
- **Histórico de etapas sem perda:** eventos ficam append-only na tabela `candidatura_eventos` com
  sincronização por sobreposição ordenada (idempotente ao regravar, sem fundir eventos iguais gerados
  no mesmo segundo). `historico` em cada item de `listar()` traz os 20 eventos mais recentes
  (compatível com consumidores atuais); `eventos()` expõe a lista completa.
- **Escrita inteligente (idempotência real):** `salvar_todos` compara com o estado atual e só executa
  `INSERT`/`UPDATE`/`DELETE` do que realmente mudou. Ciclo sem mudança não escreve no arquivo `.db`
  (`mtime` inalterado).

CLI:
    python funil_store.py --status
    python funil_store.py --migrar
    python funil_store.py --exportar-json caminho/saida.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

DB_FILENAME = "funil_candidaturas.db"
ENV_DB_PATH = "FUNIL_DB_PATH"
HISTORICO_DICT_LIMITE = 20

_LOCK = threading.RLock()

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS candidaturas (
    id TEXT PRIMARY KEY,
    chave TEXT NOT NULL DEFAULT '',
    ordem INTEGER NOT NULL DEFAULT 0,
    empresa TEXT NOT NULL DEFAULT '',
    vaga TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    etapa TEXT NOT NULL DEFAULT '',
    prazo TEXT NOT NULL DEFAULT '',
    data_entrevista TEXT NOT NULL DEFAULT '',
    data_candidatura TEXT NOT NULL DEFAULT '',
    data_atualizacao TEXT NOT NULL DEFAULT '',
    score REAL NOT NULL DEFAULT 0,
    local TEXT NOT NULL DEFAULT '',
    distancia TEXT NOT NULL DEFAULT '',
    tem_historico INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_candidaturas_chave ON candidaturas(chave);
CREATE INDEX IF NOT EXISTS idx_candidaturas_status ON candidaturas(status);
CREATE INDEX IF NOT EXISTS idx_candidaturas_empresa ON candidaturas(empresa);

CREATE TABLE IF NOT EXISTS candidatura_eventos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidatura_id TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '',
    tipo TEXT NOT NULL DEFAULT '',
    texto TEXT NOT NULL DEFAULT '',
    hash_evento TEXT NOT NULL,
    evento_json TEXT NOT NULL,
    FOREIGN KEY (candidatura_id) REFERENCES candidaturas(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_eventos_cand ON candidatura_eventos(candidatura_id, id);
CREATE INDEX IF NOT EXISTS idx_eventos_hash ON candidatura_eventos(hash_evento);

CREATE TABLE IF NOT EXISTS funil_meta (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
"""

# Colunas escalares gravadas na tabela (além de `id` e `payload_json`), na mesma ordem do INSERT/UPDATE.
_COLS_TABELA = (
    "chave", "ordem", "empresa", "vaga", "link", "status", "etapa", "prazo",
    "data_entrevista", "data_candidatura", "data_atualizacao", "score", "local",
    "distancia", "tem_historico", "payload_json",
)
_SQL_SELECT_CAND = (
    f"SELECT id, {', '.join(_COLS_TABELA)} FROM candidaturas ORDER BY ordem ASC, id ASC"
)


# ------------------------------------------------------------------ caminhos

def caminho_db(apps_path=None, db_path=None) -> Path:
    """Resolve o caminho do banco SQLite privado do funil.

    Prioridade: `db_path` explícito > env `FUNIL_DB_PATH` > `<pasta de apps_path>/dados/funil_candidaturas.db`.
    """
    if db_path is not None:
        return Path(db_path)
    env_db = os.environ.get(ENV_DB_PATH)
    if env_db:
        return Path(env_db)
    if apps_path is not None:
        base = Path(apps_path).resolve().parent
    else:
        base = Path(os.environ.get("VAULT_PATH") or Path(__file__).resolve().parent)
    return base / "dados" / DB_FILENAME


def caminho_json_legado(apps_path=None) -> Path:
    """Caminho do JSON legado associado ao funil (apenas leitura/migração única, nunca dual-write)."""
    if apps_path is not None:
        return Path(apps_path)
    base = Path(os.environ.get("VAULT_PATH") or Path(__file__).resolve().parent)
    return base / "candidaturas.json"


def banco_existe(apps_path=None, db_path=None) -> bool:
    return caminho_db(apps_path=apps_path, db_path=db_path).is_file()


def _pasta_backups(json_path: Path) -> Path:
    return json_path.resolve().parent / "dados" / "backups"


# ------------------------------------------------------------------ conexão/schema

def _conectar(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def _schema_existe(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='candidaturas'"
    ).fetchone()
    return row is not None


def _init_schema(conn: sqlite3.Connection) -> None:
    # Só executa script de criação quando a tabela ainda não existe: evita escrita em ciclo ocioso.
    if not _schema_existe(conn):
        conn.executescript(SCHEMA_SQL)
        conn.commit()


def _abrir_para_escrita(db_path: Path) -> sqlite3.Connection:
    conn = _conectar(db_path)
    _init_schema(conn)
    return conn


def _abrir_para_leitura(apps_path=None, db_path=None) -> sqlite3.Connection | None:
    """Abre banco garantindo schema e importação única do JSON legado, sem criar DB se nada existe."""
    path_db = caminho_db(apps_path=apps_path, db_path=db_path)
    path_json = caminho_json_legado(apps_path)
    if not path_db.exists() and not path_json.is_file():
        return None
    conn = _abrir_para_escrita(path_db)
    _garantir_importacao_json(conn, path_json, path_db)
    return conn


# ------------------------------------------------------------------ helpers internos

def _agora_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _score_float(valor) -> float:
    try:
        return float(valor or 0)
    except (TypeError, ValueError):
        return 0.0


def _id_fallback(item: dict) -> str:
    bruto = f"{item.get('link') or ''}|{item.get('empresa') or ''}|{item.get('vaga') or ''}".lower()
    return "app-" + hashlib.sha256(bruto.encode("utf-8")).hexdigest()[:10]


def _chave_indice(item: dict, link: str) -> str:
    if link:
        return "url:" + link.lower()
    emp = str(item.get("empresa") or "").strip().lower()
    vag = str(item.get("vaga") or item.get("titulo") or "").strip().lower()
    return f"eq:{emp}|{vag}"


def _preparar_linha(item: dict, ordem: int) -> tuple:
    """Converte item em tupla SQL `(id, *_COLS_TABELA)` preservando 100% dos campos em `payload_json`."""
    dados = dict(item)
    id_item = str(dados.get("id") or "").strip() or _id_fallback(dados)
    hist_presente = 1 if isinstance(dados.get("historico"), list) else 0
    dados.pop("historico", None)
    dados.pop("id", None)
    payload_json = json.dumps(dados, ensure_ascii=False, sort_keys=True)
    link = str(dados.get("link") or dados.get("url") or "").strip()
    valores = (
        _chave_indice(dados, link),
        int(ordem),
        str(dados.get("empresa") or ""),
        str(dados.get("vaga") or dados.get("titulo") or ""),
        link,
        str(dados.get("status") or ""),
        str(dados.get("etapa") or ""),
        str(dados.get("prazo") or ""),
        str(dados.get("data_entrevista") or ""),
        str(dados.get("data_candidatura") or ""),
        str(dados.get("data_atualizacao") or ""),
        _score_float(dados.get("score")),
        str(dados.get("local") or ""),
        str(dados.get("distancia") or ""),
        hist_presente,
        payload_json,
    )
    return (id_item, *valores)


def _hash_evento(candidatura_id: str, ev: dict) -> str:
    payload = json.dumps(ev, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(f"{candidatura_id}|{payload}".encode("utf-8")).hexdigest()


def _meta_get(conn: sqlite3.Connection, chave: str, padrao):
    row = conn.execute("SELECT valor FROM funil_meta WHERE chave = ?", (chave,)).fetchone()
    if row is None:
        return padrao
    try:
        return json.loads(row["valor"])
    except Exception:
        return padrao


def _meta_set(conn: sqlite3.Connection, chave: str, valor) -> None:
    txt = json.dumps(valor, ensure_ascii=False, sort_keys=True)
    atual = conn.execute("SELECT valor FROM funil_meta WHERE chave = ?", (chave,)).fetchone()
    if atual is not None and atual["valor"] == txt:
        return
    conn.execute(
        "INSERT INTO funil_meta (chave, valor) VALUES (?, ?) "
        "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
        (chave, txt),
    )


def _sincronizar_eventos_item(conn: sqlite3.Connection, candidatura_id: str, historico) -> int:
    """Acrescenta a `candidatura_eventos` apenas os eventos novos de `historico` (append-only).

    Usa sobreposição sufixo-do-banco × prefixo-de-`historico` em vez de dedup por hash isolado:
    assim eventos repetidos no mesmo segundo (texto/data idênticos) não são fundidos, mas
    regravar a mesma lista `historico` várias vezes é 100% idempotente (zero INSERT).
    """
    if not isinstance(historico, list) or not historico:
        return 0
    h_validos = [dict(ev) for ev in historico if isinstance(ev, dict)]
    if not h_validos:
        return 0
    rows = conn.execute(
        "SELECT evento_json FROM candidatura_eventos WHERE candidatura_id = ? ORDER BY id ASC",
        (candidatura_id,),
    ).fetchall()
    h_canon = [json.dumps(ev, ensure_ascii=False, sort_keys=True) for ev in h_validos]
    janela_db = [json.dumps(json.loads(r["evento_json"]), ensure_ascii=False, sort_keys=True) for r in rows[-len(h_canon):]] if rows else []
    w = len(janela_db)
    k_encontrado = 0
    for k in range(w, -1, -1):
        if k == 0 or janela_db[w - k:] == h_canon[:k]:
            k_encontrado = k
            break
    novos_ev = h_validos[k_encontrado:]
    if not novos_ev:
        return 0
    novos = [
        (
            candidatura_id,
            str(ev.get("data") or ""),
            str(ev.get("tipo") or ""),
            str(ev.get("texto") or ""),
            _hash_evento(candidatura_id, ev),
            json.dumps(ev, ensure_ascii=False, sort_keys=True),
        )
        for ev in novos_ev
    ]
    conn.executemany(
        "INSERT INTO candidatura_eventos "
        "(candidatura_id, data, tipo, texto, hash_evento, evento_json) VALUES (?, ?, ?, ?, ?, ?)",
        novos,
    )
    return len(novos)


def _montar_item_da_linha(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    item = json.loads(row["payload_json"])
    if not isinstance(item, dict):
        item = {}
    item["id"] = row["id"]
    if row["tem_historico"]:
        evs = conn.execute(
            "SELECT evento_json FROM candidatura_eventos WHERE candidatura_id = ? ORDER BY id DESC LIMIT ?",
            (row["id"], HISTORICO_DICT_LIMITE),
        ).fetchall()
        item["historico"] = [json.loads(r["evento_json"]) for r in reversed(evs)]
    return item


def _ler_todos_conn(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(_SQL_SELECT_CAND).fetchall()
    return [_montar_item_da_linha(conn, r) for r in rows]


# ------------------------------------------------------------------ migração JSON única

def _ler_json_legado(path_json: Path) -> tuple[list[dict], dict]:
    bruto = json.loads(path_json.read_text(encoding="utf-8"))
    if isinstance(bruto, list):
        itens = bruto
        topo_extra: dict = {}
    elif isinstance(bruto, dict):
        itens = bruto.get("candidaturas") or []
        topo_extra = {k: v for k, v in bruto.items() if k != "candidaturas"}
    else:
        return [], {}
    if not isinstance(itens, list):
        itens = []
    return [dict(x) for x in itens if isinstance(x, dict)], topo_extra


def _mover_json_para_backup(path_json: Path) -> Path:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    dest_dir = _pasta_backups(path_json)
    dest_dir.mkdir(parents=True, exist_ok=True)
    destino = dest_dir / f"candidaturas_legado_{ts}.json"
    os.replace(str(path_json), str(destino))
    return destino


def _garantir_importacao_json(conn: sqlite3.Connection, path_json: Path, path_db: Path) -> dict | None:
    """Importa `path_json` uma única vez para este banco, com backup, sem sobrescrever o que já está no SQLite."""
    if not path_json.is_file():
        return None
    resolvido = str(path_json.resolve())
    registros = _meta_get(conn, "importacoes_json_legado", {})
    if not isinstance(registros, dict):
        registros = {}
    if resolvido in registros:
        # Já migrado antes para este banco. Se alguém deixou outro arquivo no caminho, não reimporta
        # automaticamente por cima de dados mais novos do SQLite.
        return None

    itens, topo_extra = _ler_json_legado(path_json)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bkp_dir = _pasta_backups(path_json)
    bkp_dir.mkdir(parents=True, exist_ok=True)
    bkp_path = bkp_dir / f"candidaturas_pre_sqlite_{ts}_{hashlib.sha256(resolvido.encode()).hexdigest()[:6]}.json"
    shutil.copy2(path_json, bkp_path)

    existentes = {
        r["id"] for r in conn.execute("SELECT id FROM candidaturas").fetchall()
    }
    prox_ordem = int(conn.execute("SELECT COALESCE(MAX(ordem), -1) AS m FROM candidaturas").fetchone()["m"]) + 1
    inseridos = 0
    ignorados = 0
    eventos_novos = 0

    for idx, item in enumerate(itens):
        linha = _preparar_linha(item, prox_ordem + idx)
        id_item = linha[0]
        if id_item in existentes:
            # Nunca sobrescreve item que já vive no SQLite; ainda aproveita eventos de histórico que faltarem.
            ignorados += 1
            eventos_novos += _sincronizar_eventos_item(conn, id_item, item.get("historico"))
            continue
        cols_sql = ", ".join(_COLS_TABELA)
        marks = ", ".join("?" for _ in _COLS_TABELA)
        conn.execute(
            f"INSERT INTO candidaturas (id, {cols_sql}) VALUES (?, {marks})",
            linha,
        )
        existentes.add(id_item)
        eventos_novos += _sincronizar_eventos_item(conn, id_item, item.get("historico"))
        inseridos += 1

    if topo_extra:
        atual_topo = _meta_get(conn, "top_extras", {})
        if not isinstance(atual_topo, dict):
            atual_topo = {}
        for k, v in topo_extra.items():
            atual_topo.setdefault(k, v)
        _meta_set(conn, "top_extras", atual_topo)

    registros[resolvido] = {
        "em": _agora_iso(),
        "total_json": len(itens),
        "inseridos": inseridos,
        "ignorados_existentes": ignorados,
        "eventos_importados": eventos_novos,
        "backup_json": str(bkp_path),
        "db_path": str(path_db),
    }
    _meta_set(conn, "importacoes_json_legado", registros)

    try:
        destino_movido = _mover_json_para_backup(path_json)
        registros[resolvido]["origem_movida_para"] = str(destino_movido)
        _meta_set(conn, "importacoes_json_legado", registros)
    except OSError:
        # Se não conseguiu mover (ex.: arquivo aberto no Windows), o marcador em `funil_meta` já impede reimportar.
        pass

    conn.commit()
    return registros[resolvido]


def migrar_json_legado(
    apps_path=None,
    db_path=None,
    forcar: bool = False,
) -> dict:
    """Executa a migração única do JSON legado explicitamente e devolve estatísticas.

    Nunca apaga dados do SQLite. Com `forcar=True`, reprocessa o JSON existente inserindo apenas IDs
    ausentes e eventos ainda não gravados (útil se um JSON externo novo foi colocado no caminho).
    """
    path_json = caminho_json_legado(apps_path)
    path_db = caminho_db(apps_path=apps_path, db_path=db_path)
    with _LOCK:
        conn = _abrir_para_escrita(path_db)
        try:
            if not path_json.is_file():
                return {
                    "ok": True, "importado": False, "motivo": "json_legado_ausente",
                    "db_path": str(path_db), "total_banco": contar(apps_path=apps_path, db_path=db_path),
                }
            resolvido = str(path_json.resolve())
            if forcar:
                registros = _meta_get(conn, "importacoes_json_legado", {})
                if isinstance(registros, dict) and resolvido in registros:
                    registros.pop(resolvido, None)
                    _meta_set(conn, "importacoes_json_legado", registros)
                    conn.commit()
            info = _garantir_importacao_json(conn, path_json, path_db)
            total = conn.execute("SELECT COUNT(*) AS c FROM candidaturas").fetchone()["c"]
            return {
                "ok": True,
                "importado": info is not None,
                "info": info,
                "db_path": str(path_db),
                "total_banco": int(total),
            }
        finally:
            conn.close()


# ------------------------------------------------------------------ API principal do adaptador

def listar(apps_path=None, db_path=None) -> list[dict]:
    """Lê todas as candidaturas do SQLite (fazendo antes a importação única do JSON legado se houver)."""
    with _LOCK:
        conn = _abrir_para_leitura(apps_path=apps_path, db_path=db_path)
        if conn is None:
            return []
        try:
            return _ler_todos_conn(conn)
        finally:
            conn.close()


def carregar_com_meta(apps_path=None, db_path=None) -> tuple[list[dict], dict]:
    """Devolve `(itens, meta_topo)` preservando chaves extras de topo importadas do JSON legado."""
    with _LOCK:
        conn = _abrir_para_leitura(apps_path=apps_path, db_path=db_path)
        if conn is None:
            return [], {}
        try:
            return _ler_todos_conn(conn), dict(_meta_get(conn, "top_extras", {}) or {})
        finally:
            conn.close()


def salvar_todos(apps: list[dict], apps_path=None, db_path=None) -> dict:
    """Grava a lista completa no SQLite com diff inteligente e sync append-only de eventos.

    - Preserva chaves extras de topo (`funil_meta.top_extras`) e registros de migração.
    - Remove do banco apenas itens cujos IDs não estão em `apps` (e seus eventos por FK CASCADE).
    - Não executa nenhuma escrita quando nada mudou (idempotente, `mtime` estável).
    """
    lista = [dict(a) for a in (apps or []) if isinstance(a, dict)]
    with _LOCK:
        conn = _abrir_para_escrita(caminho_db(apps_path=apps_path, db_path=db_path))
        try:
            _garantir_importacao_json(
                conn,
                caminho_json_legado(apps_path),
                caminho_db(apps_path=apps_path, db_path=db_path),
            )
            existentes = {
                r["id"]: tuple(r[c] for c in ("id", *_COLS_TABELA))
                for r in conn.execute(_SQL_SELECT_CAND).fetchall()
            }
            desejados: dict[str, tuple] = {}
            desejados_hist: dict[str, object] = {}
            ordem_real = 0
            vistos = set()
            for item in lista:
                linha = _preparar_linha(item, ordem_real)
                if linha[0] in vistos:
                    # IDs repetidos na mesma lista: não duplica PK; mantém a primeira ocorrência.
                    continue
                vistos.add(linha[0])
                desejados[linha[0]] = linha
                desejados_hist[linha[0]] = item.get("historico")
                ordem_real += 1

            stats = {"gravado": False, "inseridos": 0, "atualizados": 0, "removidos": 0, "eventos_novos": 0}
            cols_sql = ", ".join(_COLS_TABELA)
            marks = ", ".join("?" for _ in _COLS_TABELA)

            for id_item, linha in desejados.items():
                antiga = existentes.get(id_item)
                if antiga is None:
                    conn.execute(f"INSERT INTO candidaturas (id, {cols_sql}) VALUES (?, {marks})", linha)
                    stats["inseridos"] += 1
                elif antiga != linha:
                    set_sql = ", ".join(f"{c} = ?" for c in _COLS_TABELA)
                    conn.execute(
                        f"UPDATE candidaturas SET {set_sql} WHERE id = ?",
                        (*linha[1:], id_item),
                    )
                    stats["atualizados"] += 1
                stats["eventos_novos"] += _sincronizar_eventos_item(
                    conn, id_item, desejados_hist.get(id_item)
                )

            remover = sorted(set(existentes) - set(desejados))
            for id_rem in remover:
                # Delete explícito de eventos + candidatura na mesma transação (sem órfãos).
                conn.execute("DELETE FROM candidatura_eventos WHERE candidatura_id = ?", (id_rem,))
                conn.execute("DELETE FROM candidaturas WHERE id = ?", (id_rem,))
            stats["removidos"] = len(remover)

            if stats["inseridos"] or stats["atualizados"] or stats["removidos"] or stats["eventos_novos"]:
                conn.commit()
                stats["gravado"] = True
            else:
                conn.rollback()
            return stats
        finally:
            conn.close()


def contar(apps_path=None, db_path=None) -> int:
    """Conta itens no banco via SQL (sem carregar lista completa). Retorna 0 se banco não existe."""
    path_db = caminho_db(apps_path=apps_path, db_path=db_path)
    if not path_db.is_file():
        return 0
    conn = _conectar(path_db)
    try:
        if not _schema_existe(conn):
            return 0
        return int(conn.execute("SELECT COUNT(*) AS c FROM candidaturas").fetchone()["c"])
    finally:
        conn.close()


def eventos(candidatura_id: str, apps_path=None, db_path=None, limite: int | None = None) -> list[dict]:
    """Histórico completo de eventos de uma candidatura (ordem cronológica de inserção)."""
    cid = str(candidatura_id or "").strip()
    if not cid:
        return []
    with _LOCK:
        conn = _abrir_para_leitura(apps_path=apps_path, db_path=db_path)
        if conn is None:
            return []
        try:
            if limite is not None and limite > 0:
                rows = conn.execute(
                    "SELECT evento_json FROM candidatura_eventos WHERE candidatura_id = ? ORDER BY id DESC LIMIT ?",
                    (cid, int(limite)),
                ).fetchall()
                rows = list(reversed(rows))
            else:
                rows = conn.execute(
                    "SELECT evento_json FROM candidatura_eventos WHERE candidatura_id = ? ORDER BY id ASC",
                    (cid,),
                ).fetchall()
            return [json.loads(r["evento_json"]) for r in rows]
        finally:
            conn.close()


def ler_meta_topo(apps_path=None, db_path=None) -> dict:
    """Chaves extras de topo vindas do `candidaturas.json` legado (preservadas sem dados divididos)."""
    path_db = caminho_db(apps_path=apps_path, db_path=db_path)
    if not path_db.is_file():
        return {}
    conn = _conectar(path_db)
    try:
        if not _schema_existe(conn):
            return {}
        return dict(_meta_get(conn, "top_extras", {}) or {})
    finally:
        conn.close()


def backup_banco(destino, apps_path=None, db_path=None) -> Path:
    """Backup consistente do arquivo SQLite via API online `Connection.backup`."""
    src_path = caminho_db(apps_path=apps_path, db_path=db_path)
    dest_path = Path(destino)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if not src_path.is_file():
        raise FileNotFoundError(f"Banco do funil ainda não existe: {src_path}")
    src = _conectar(src_path)
    try:
        dst = sqlite3.connect(str(dest_path))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return dest_path


def exportar_json(caminho_saida, apps_path=None, db_path=None) -> Path:
    """Exportação explícita e atômica para JSON (uso manual/backup — nunca automático em ciclo)."""
    itens, meta_topo = carregar_com_meta(apps_path=apps_path, db_path=db_path)
    saida = Path(caminho_saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    bruto = dict(meta_topo)
    bruto["candidaturas"] = itens
    tmp = saida.with_suffix(saida.suffix + ".tmp")
    tmp.write_text(json.dumps(bruto, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(saida))
    return saida


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Adaptador único SQLite do funil de candidaturas (privado)")
    p.add_argument("--status", action="store_true", help="Mostra caminho do banco, total de candidaturas e de eventos")
    p.add_argument("--migrar", action="store_true", help="Executa migração única do candidaturas.json legado")
    p.add_argument("--exportar-json", metavar="CAMINHO", help="Exporta cópia JSON explícita para CAMINHO")
    p.add_argument("--apps-path", default=None, help="Caminho lógico alternativo de candidaturas.json (para testes/ops)")
    args = p.parse_args(argv)

    if args.migrar:
        r = migrar_json_legado(apps_path=args.apps_path)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1

    if args.exportar_json:
        out = exportar_json(args.exportar_json, apps_path=args.apps_path)
        print(f"Exportado para {out} ({contar(apps_path=args.apps_path)} itens)")
        return 0

    db_p = caminho_db(apps_path=args.apps_path)
    info = {
        "db_path": str(db_p),
        "banco_existe": db_p.is_file(),
        "total_candidaturas": contar(apps_path=args.apps_path),
        "json_legado_presente": caminho_json_legado(args.apps_path).is_file(),
        "meta_topo": ler_meta_topo(apps_path=args.apps_path),
    }
    if db_p.is_file():
        conn = _conectar(db_p)
        try:
            if _schema_existe(conn):
                info["total_eventos"] = int(
                    conn.execute("SELECT COUNT(*) AS c FROM candidatura_eventos").fetchone()["c"]
                )
        finally:
            conn.close()
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
