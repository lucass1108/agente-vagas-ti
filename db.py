"""Banco local de vagas e controle de envio confirmado (SQLite, stdlib).

Semântica a partir da melhoria #2 (autorizada pelo Lucas em 30/12/2026):
- "Nova" significa NAO ENVIADA CONFIRMADAMENTE ainda (enviada_em IS NULL), e nao "vista numa coleta".
- Envio e marcado (enviada_em / status='enviada' / marcar_enviadas) SOMENTE depois de entrega confirmada.
- Dedup entre dias/fontes:
    1) URL canonica (sem query de tracking, sem fragmento, sem barra final, scheme/host minusculos);
    2) Chave de equivalencia persistente (empresa_norm + titulo_norm), cobrindo reposts com outra URL.
- Estado compartilhado entre canais: ESTADO_ENVIOS_FILE (JSON pequeno na ponte privada, opcional —
  ausente no GitHub Actions, onde vale o vagas.db em cache do proprio Actions).
- Nunca grava senhas/chaves; JSON externo guarda apenas URLs canonicas publicas de vagas e timestamps.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

DB_FILE = Path(__file__).parent / "vagas.db"
CAMINHO_PONTE_PADRAO = Path(r"C:\Users\Pichau\ponte-obsidian\estado_envios_vagas.json")


def _resolver_estado_envios_padrao(nome_os: str | None = None, caminho_ponte: Path | None = None) -> Path | None:
    """Estado compartilhado entre canais só faz sentido no PC (Windows com pasta da ponte existente)
    ou se PONTE_ESTADO_ENVIOS for definido explicitamente. No Linux do GitHub Actions retorna None
    (lá o dedup usa o próprio vagas.db persistido pelo actions/cache)."""
    env_p = os.environ.get("PONTE_ESTADO_ENVIOS")
    if env_p:
        return Path(env_p)
    p = caminho_ponte if caminho_ponte is not None else CAMINHO_PONTE_PADRAO
    n_os = nome_os if nome_os is not None else os.name
    if n_os == "nt" and p.parent.is_dir():
        return p
    return None


ESTADO_ENVIOS_FILE = _resolver_estado_envios_padrao()


def _conn():
    c = sqlite3.connect(str(DB_FILE), timeout=30)
    c.row_factory = sqlite3.Row
    return c


def _norm(txt: str) -> str:
    s = unicodedata.normalize("NFKD", txt or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def url_canonica(url: str) -> str:
    """Remove query de tracking, fragmento e barra final; padroniza scheme e host."""
    u = (url or "").strip()
    if not u:
        return ""
    try:
        p = urlsplit(u)
    except ValueError:
        return u.split("#")[0].split("?")[0].rstrip("/")
    if not p.netloc:
        return u.split("#")[0].split("?")[0].rstrip("/")
    scheme = (p.scheme or "https").lower()
    netloc = p.netloc.lower()
    if (scheme == "https" and netloc.endswith(":443")) or (scheme == "http" and netloc.endswith(":80")):
        netloc = netloc.rsplit(":", 1)[0]
    path = (p.path or "").rstrip("/")
    return urlunsplit((scheme, netloc, path, "", ""))


def url_hash(url: str) -> str:
    return hashlib.sha256(url_canonica(url).encode("utf-8")).hexdigest()[:24]


def chave_equivalencia(titulo: str, empresa: str) -> str:
    """Chave empresa+título normalizada. Só é usada como equivalência se ambos existirem."""
    e = _norm(empresa)
    t = _norm(titulo)
    if not e or not t:
        return ""
    return f"{e}|{t}"


def init_db() -> None:
    c = _conn()
    try:
        c.execute("""CREATE TABLE IF NOT EXISTS vagas (
            id TEXT PRIMARY KEY,
            titulo TEXT,
            empresa TEXT,
            fonte TEXT,
            score INTEGER,
            url TEXT,
            primeira_vez TEXT,
            ultima_vez TEXT,
            status TEXT,
            enviada_em TEXT,
            ultimo_canal_envio TEXT,
            chave_equiv TEXT,
            cidade TEXT,
            url_canon TEXT
        )""")
        cols = {r[1] for r in c.execute("PRAGMA table_info(vagas)").fetchall()}
        novas_cols = {
            "enviada_em": "TEXT",
            "ultimo_canal_envio": "TEXT",
            "chave_equiv": "TEXT",
            "cidade": "TEXT",
            "url_canon": "TEXT",
        }
        for nome, tipo in novas_cols.items():
            if nome not in cols:
                c.execute(f"ALTER TABLE vagas ADD COLUMN {nome} {tipo}")

        # Backfill único/idempotente de linhas antigas do banco pré-melhoria #2
        pendentes_backfill = c.execute(
            "SELECT id, url, titulo, empresa, cidade, chave_equiv, url_canon FROM vagas"
        ).fetchall()
        for r in pendentes_backfill:
            uc = r["url_canon"] or url_canonica(r["url"] or "")
            ce = r["chave_equiv"] or chave_equivalencia(r["titulo"] or "", r["empresa"] or "")
            if uc != (r["url_canon"] or "") or ce != (r["chave_equiv"] or ""):
                c.execute("UPDATE vagas SET url_canon=?, chave_equiv=? WHERE id=?", (uc, ce, r["id"]))
        # Linhas antigas marcadas 'enviada' sem data recebem ultima_vez como referência;
        # linhas antigas 'nova' continuam enviada_em=NULL (nunca tiveram envio confirmado!).
        c.execute(
            "UPDATE vagas SET enviada_em=COALESCE(ultima_vez, primeira_vez) "
            "WHERE status='enviada' AND (enviada_em IS NULL OR enviada_em='')"
        )
        c.execute("CREATE INDEX IF NOT EXISTS idx_vagas_url_canon ON vagas(url_canon)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_vagas_equiv ON vagas(chave_equiv)")
        c.commit()
    finally:
        c.close()


def _carregar_envios_externos() -> dict:
    try:
        if not ESTADO_ENVIOS_FILE or not ESTADO_ENVIOS_FILE.exists():
            return {"urls": {}, "chaves": {}}
        dados = json.loads(ESTADO_ENVIOS_FILE.read_text(encoding="utf-8"))
        if not isinstance(dados, dict):
            return {"urls": {}, "chaves": {}}
        urls = dados.get("urls") if isinstance(dados.get("urls"), dict) else {}
        chaves = dados.get("chaves") if isinstance(dados.get("chaves"), dict) else {}
        return {"urls": urls, "chaves": chaves}
    except (OSError, ValueError):
        return {"urls": {}, "chaves": {}}


def _salvar_envios_externos(dados: dict) -> None:
    if not ESTADO_ENVIOS_FILE:
        return
    ESTADO_ENVIOS_FILE.parent.mkdir(parents=True, exist_ok=True)
    limpo = {
        "versao": 1,
        "atualizado_em": datetime.now().isoformat(timespec="seconds"),
        "urls": dict(sorted(dados.get("urls", {}).items(), key=lambda kv: kv[1], reverse=True)[:8000]),
        "chaves": dict(sorted(dados.get("chaves", {}).items(), key=lambda kv: kv[1], reverse=True)[:8000]),
    }
    tmp = ESTADO_ENVIOS_FILE.with_suffix(ESTADO_ENVIOS_FILE.suffix + ".tmp")
    tmp.write_text(json.dumps(limpo, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, ESTADO_ENVIOS_FILE)


def upsert_vaga(v: dict) -> bool:
    """Registra/atualiza a vaga e devolve `nova`: True se AINDA NAO foi enviada com confirmação.

    - Não perde o status de nova só porque foi coletada de novo (dedup em lista/banco continua).
    - Se já consta como enviada (local ou registro externo entre canais), devolve False.
    """
    init_db()
    url = (v.get("url") or v.get("link") or "").strip()
    uc = url_canonica(url)
    vid = url_hash(uc or (v.get("titulo", "") + "|" + v.get("empresa", "")))
    ce = chave_equivalencia(v.get("titulo") or v.get("title", ""), v.get("empresa", ""))
    cidade = v.get("cidade", "") or ""
    agora = datetime.now().isoformat()

    ext = _carregar_envios_externos()
    ext_data = ext["urls"].get(uc) or (ext["chaves"].get(ce) if ce else None)

    c = _conn()
    try:
        row = None
        if uc:
            row = c.execute("SELECT * FROM vagas WHERE url_canon=? OR id=?", (uc, vid)).fetchone()
        if row is None and ce:
            row = c.execute("SELECT * FROM vagas WHERE chave_equiv=?", (ce,)).fetchone()

        # Qualquer linha (mesma URL canônica OU mesma empresa+título) já confirmada como enviada vale como envio
        cond_env = "(enviada_em IS NOT NULL AND enviada_em != '') OR status='enviada'"
        env_row = None
        if uc:
            env_row = c.execute(
                f"SELECT enviada_em, ultima_vez, ultimo_canal_envio FROM vagas WHERE (url_canon=? OR id=?) AND ({cond_env}) LIMIT 1",
                (uc, vid),
            ).fetchone()
        if env_row is None and ce:
            env_row = c.execute(
                f"SELECT enviada_em, ultima_vez, ultimo_canal_envio FROM vagas WHERE chave_equiv=? AND ({cond_env}) LIMIT 1",
                (ce,),
            ).fetchone()
        env_outro = (env_row["enviada_em"] or env_row["ultima_vez"] or agora) if env_row else None

        if row is not None:
            env_em = row["enviada_em"] or env_outro or ext_data
            if not env_em and row["status"] == "enviada":
                env_em = row["ultima_vez"] or agora
            canal_ant = row["ultimo_canal_envio"] or (env_row["ultimo_canal_envio"] if env_row else None)
            st = "enviada" if env_em else "nova"
            titulo = v.get("titulo") or v.get("title") or row["titulo"]
            empresa = v.get("empresa") or row["empresa"]
            cidade_final = cidade or (row["cidade"] or "")
            ce_final = ce or (row["chave_equiv"] or "")
            uc_final = uc or (row["url_canon"] or "")
            url_final = uc or (row["url"] or "")
            c.execute(
                """UPDATE vagas SET titulo=?, empresa=?, fonte=?, score=?, url=?, url_canon=?, cidade=?,
                   chave_equiv=?, ultima_vez=?, status=?, enviada_em=?, ultimo_canal_envio=? WHERE id=?""",
                (
                    titulo, empresa, v.get("fonte") or v.get("source") or row["fonte"],
                    v.get("score", row["score"] or 0), url_final, uc_final, cidade_final, ce_final,
                    agora, st, env_em, canal_ant, row["id"],
                ),
            )
            c.commit()
            return env_em is None

        env_em = ext_data or env_outro
        st = "enviada" if env_em else "nova"
        c.execute(
            """INSERT INTO vagas (id, titulo, empresa, fonte, score, url, primeira_vez, ultima_vez,
               status, enviada_em, ultimo_canal_envio, chave_equiv, cidade, url_canon)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                vid, v.get("titulo") or v.get("title", ""), v.get("empresa", ""),
                v.get("fonte") or v.get("source", ""), v.get("score", 0), uc or url,
                agora, agora, st, env_em, ("externo" if env_em else None), ce, cidade, uc,
            ),
        )
        c.commit()
        return env_em is None
    finally:
        c.close()


def marcar_enviadas(urls, canal: str = "smtp", vagas: list | None = None) -> int:
    """Marca `enviada_em` SOMENTE quando chamada após envio confirmado.

    Marca também outras linhas com a mesma chave empresa+título (reposts com outra URL) e grava no
    estado compartilhado entre canais (ESTADO_ENVIOS_FILE), se configurado.
    """
    init_db()
    url_por_canon: dict[str, dict] = {}
    for u in urls or []:
        uc = url_canonica(u)
        if uc:
            url_por_canon[uc] = url_por_canon.get(uc) or {}
    for v in vagas or []:
        uc = url_canonica(v.get("url") or v.get("link") or "")
        if uc:
            url_por_canon.setdefault(uc, v)
            # Se a mesma URL veio só em `urls`, enriquece com dados do objeto `vagas` quando houver
            if not url_por_canon[uc].get("empresa") and v.get("empresa"):
                url_por_canon[uc] = v

    chaves = set()
    for v in vagas or []:
        ce = chave_equivalencia(v.get("titulo") or v.get("title", ""), v.get("empresa", ""))
        if ce:
            chaves.add(ce)

    agora = datetime.now().isoformat()
    c = _conn()
    try:
        for uc, vinfo in url_por_canon.items():
            existentes = c.execute("SELECT id FROM vagas WHERE url_canon=?", (uc,)).fetchall()
            for r in existentes:
                c.execute(
                    "UPDATE vagas SET status='enviada', enviada_em=COALESCE(enviada_em, ?), ultimo_canal_envio=? WHERE id=?",
                    (agora, canal, r["id"]),
                )
            if not existentes:
                ce = chave_equivalencia(vinfo.get("titulo") or vinfo.get("title", ""), vinfo.get("empresa", ""))
                vid = url_hash(uc)
                try:
                    c.execute(
                        """INSERT INTO vagas (id, titulo, empresa, fonte, score, url, primeira_vez, ultima_vez,
                           status, enviada_em, ultimo_canal_envio, chave_equiv, cidade, url_canon)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            vid, vinfo.get("titulo") or vinfo.get("title", ""), vinfo.get("empresa", ""),
                            vinfo.get("fonte") or vinfo.get("source", ""), vinfo.get("score", 0), uc,
                            agora, agora, "enviada", agora, canal, ce, vinfo.get("cidade", "") or "", uc,
                        ),
                    )
                except sqlite3.IntegrityError:
                    c.execute(
                        "UPDATE vagas SET status='enviada', enviada_em=COALESCE(enviada_em, ?), ultimo_canal_envio=? WHERE id=?",
                        (agora, canal, vid),
                    )

        for ce in chaves:
            c.execute(
                "UPDATE vagas SET status='enviada', enviada_em=COALESCE(enviada_em, ?), ultimo_canal_envio=? WHERE chave_equiv=?",
                (agora, canal, ce),
            )
        c.commit()
    finally:
        c.close()

    # Propaga para o arquivo compartilhado entre canais (preserva a data do primeiro envio confirmado)
    ext = _carregar_envios_externos()
    for uc in url_por_canon:
        ext["urls"].setdefault(uc, agora)
    for ce in chaves:
        ext["chaves"].setdefault(ce, agora)
    try:
        _salvar_envios_externos(ext)
    except OSError as e:
        print(f"[AVISO] Não foi possível gravar estado externo de envios ({ESTADO_ENVIOS_FILE}): {e}")
    return len(url_por_canon)


def registrar_envio_externo(urls, canal: str = "muse-gmail", vagas: list | None = None) -> int:
    """Usado por outro canal (ex.: Muse via Gmail conectado) para informar envios JÁ confirmados."""
    return marcar_enviadas(urls, canal=canal, vagas=vagas)


def listar_novas() -> list[dict]:
    """Vagas ainda NÃO confirmadas como enviadas (no banco local nem no estado externo entre canais)."""
    init_db()
    ext = _carregar_envios_externos()
    c = _conn()
    try:
        rows = c.execute("SELECT * FROM vagas WHERE status != 'enviada' AND (enviada_em IS NULL OR enviada_em='')").fetchall()
    finally:
        c.close()
    out = []
    for r in rows:
        d = dict(r)
        uc = d.get("url_canon") or url_canonica(d.get("url") or "")
        ce = d.get("chave_equiv") or ""
        if uc and uc in ext["urls"]:
            continue
        if ce and ce in ext["chaves"]:
            continue
        out.append(d)
    out.sort(key=lambda x: x.get("score") or 0, reverse=True)
    return out


def ler_urls_de_arquivo(caminho: str | Path) -> tuple[list[str], list[dict]]:
    """Lê URLs (e objetos de vaga opcionais) de .json (lista) ou .txt (1 URL por linha)."""
    p = Path(caminho)
    txt = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".json":
        dados = json.loads(txt)
        if isinstance(dados, dict):
            for k in ("vagas", "enviadas", "urls"):
                if isinstance(dados.get(k), list):
                    dados = dados[k]
                    break
        if not isinstance(dados, list):
            raise ValueError("JSON deve ser uma lista de URLs ou objetos de vaga.")
        if dados and isinstance(dados[0], dict):
            urls = [v.get("url") or v.get("link") or "" for v in dados]
            return [u for u in urls if u], [v for v in dados if isinstance(v, dict)]
        return [str(u) for u in dados if str(u).strip()], []
    urls = [l.strip() for l in txt.splitlines() if l.strip() and not l.strip().startswith("#")]
    return urls, []


if __name__ == "__main__":
    import sys

    args = sys.argv[1:]
    if not args:
        print("Uso:")
        print("  python db.py registrar-envio <canal> <url1> [url2 ...]")
        print("  python db.py registrar-envio-arquivo <canal> <arquivo.json|.txt>")
        print("  python db.py listar-novas")
        sys.exit(0)
    cmd = args[0]
    if cmd == "registrar-envio" and len(args) >= 3:
        canal, urls = args[1], args[2:]
        n = registrar_envio_externo(urls, canal=canal)
        print(f"OK: {n} URL(s) registrada(s) como enviada(s) pelo canal '{canal}'.")
    elif cmd == "registrar-envio-arquivo" and len(args) == 3:
        canal = args[1]
        urls, vagas = ler_urls_de_arquivo(args[2])
        if not urls:
            raise SystemExit("Nenhuma URL encontrada no arquivo.")
        n = registrar_envio_externo(urls, canal=canal, vagas=vagas)
        print(f"OK: {n} URL(s) registrada(s) como enviada(s) pelo canal '{canal}'.")
    elif cmd == "listar-novas":
        novas = listar_novas()
        print(f"{len(novas)} vaga(s) ainda nao enviadas com confirmacao no banco local.")
    else:
        raise SystemExit("Argumentos inválidos. Execute sem argumentos para ver o uso.")
