"""Testes do adaptador único SQLite do funil (`funil_store`) — dados 100% fictícios em `tmp_path`.

Cobre:
1) Migração única do `candidaturas.json` legado sem perda (campos extras, histórico, meta de topo),
   com backup antes da migração, origem movida para `dados/backups/` e zero dual-write depois.
2) Importação de 17 candidaturas sem link 2x sem duplicar nem fundir com itens que têm URL.
3) Append-only de eventos (`candidatura_eventos`) com histórico completo além do cap 20 do item,
   diff inteligente (sem escrita e sem mudar `mtime` quando nada muda) e remoção sem órfãos.
4) `vagas_agent` (`track_application`/`load_applications`) e `radar_candidaturas` (`carregar_apps`)
   usando exatamente o mesmo banco SQLite.
5) GitHub Actions (`EM_ACTIONS=True`): e-mail do Actions não lê nem escreve o funil pessoal real.
6) Higiene de privacidade no código público (sem caminhos pessoais hardcoded nem status pessoal em seed/UI).
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

import pytest

import db
import funil_store
import ia_vagas
import radar_candidaturas as rc
import vagas_agent as va


def _item_ficticio(i: int, **kw) -> dict:
    base = {
        "id": f"app-ficticio{i:02d}",
        "vaga": f"Estágio em Dados {i}",
        "empresa": f"Empresa Ficticia {i}",
        "link": f"https://empresa{i}.example.com/jobs/{1000 + i}",
        "status": "candidatado",
        "etapa": "inscricao",
        "prazo": "",
        "data_entrevista": "",
        "ultimo_retorno": "",
        "proximo_passo": "Aguardar retorno",
        "data_candidatura": "2026-12-20",
        "data_atualizacao": "2026-12-30T10:00:00",
        "plataforma": "Outro",
        "origem": "teste",
        "score": 70 + i,
        "local": "Taboão da Serra - SP",
        "distancia": "perto",
        "notas": f"Nota acentuada nº {i} — çãõé",
        "historico": [
            {"data": f"2026-12-20T10:0{i}:00", "tipo": "criacao", "texto": "Registro inicial"},
            {"data": f"2026-12-21T11:0{i}:00", "tipo": "atualizacao", "texto": "Nota adicionada"},
        ],
    }
    base.update(kw)
    return base


# 1. Migração única sem perda + backup + zero dual-write

def test_migracao_json_legado_unica_sem_perda_com_backup_e_sem_regravar_json(tmp_path):
    p = tmp_path / "candidaturas.json"
    orig1 = _item_ficticio(
        1, bolsa="R$ 1.500 fictícios", modalidade="Híbrido", inscricao_confirmada=True,
        pre_requisito="texto livre fictício",
    )
    orig2 = _item_ficticio(2, link="", status="teste", etapa="teste", historico=[], score=0)
    orig3 = _item_ficticio(3)
    orig3.pop("historico")  # item legado sem chave historico
    bruto = {
        "candidaturas": [orig1, orig2, orig3],
        "meta_topo_teste": "preservar",
        "meta_gupy": 17,
    }
    p.write_text(json.dumps(bruto, ensure_ascii=False, indent=2), encoding="utf-8")
    bytes_originais = p.read_bytes()

    r = funil_store.migrar_json_legado(apps_path=p)
    assert r["ok"] is True and r["importado"] is True
    assert r["total_banco"] == 3
    info = r["info"]
    assert info["inseridos"] == 3 and info["ignorados_existentes"] == 0
    assert info["eventos_importados"] == 2  # 2 do orig1 + 0 do orig2 + 0 do orig3 (sem chave historico)

    # Origem saiu do caminho vivo, mas há cópias idênticas de backup em dados/backups/
    assert not p.exists()
    backups = sorted((tmp_path / "dados" / "backups").glob("candidaturas_*.json"))
    assert backups, "backup do JSON legado deve existir"
    assert any(b.read_bytes() == bytes_originais for b in backups)

    # Comparação campo a campo: zero perda em campos e histórico
    migrados = funil_store.listar(apps_path=p)
    por_id = {a["id"]: a for a in migrados}
    assert set(por_id) == {orig1["id"], orig2["id"], orig3["id"]}
    for orig in (orig1, orig2, orig3):
        assert por_id[orig["id"]] == orig, f"perda ou alteração no item {orig['id']}"

    # Meta de topo preservada no SQLite
    assert funil_store.ler_meta_topo(p) == {"meta_topo_teste": "preservar", "meta_gupy": 17}

    # Estrutura SQL real + integridade referencial
    conn = sqlite3.connect(str(funil_store.caminho_db(apps_path=p)))
    try:
        tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"candidaturas", "candidatura_eventos", "funil_meta"} <= tabelas
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        n_ev = conn.execute("SELECT COUNT(*) FROM candidatura_eventos").fetchone()[0]
        assert n_ev == 2
    finally:
        conn.close()

    # JSON paralelo colocado depois NÃO sobrescreve o SQLite (fonte única é o banco)
    p.write_text(json.dumps({"candidaturas": [{**orig1, "status": "rejeitado"}]}), encoding="utf-8")
    assert funil_store.listar(apps_path=p) == migrados
    p.unlink()


def test_reimportacao_com_forcar_nao_duplica_nem_sobrescreve_sqlite(tmp_path):
    p = tmp_path / "candidaturas.json"
    p.write_text(json.dumps({"candidaturas": [_item_ficticio(1)]}), encoding="utf-8")
    r1 = funil_store.migrar_json_legado(apps_path=p)
    assert r1["importado"] is True

    # Item mais novo já gravado direto no SQLite
    apps = funil_store.listar(apps_path=p)
    apps[0]["status"] = "entrevista"
    apps[0]["notas"] = "Atualização feita no SQLite"
    funil_store.salvar_todos(apps, apps_path=p)

    # JSON antigo reaparece: migração não forçada nem olha; forçada não sobrescreve nem duplica
    p.write_text(json.dumps({"candidaturas": [_item_ficticio(1), _item_ficticio(4)]}), encoding="utf-8")
    r2 = funil_store.migrar_json_legado(apps_path=p, forcar=False)
    assert r2["importado"] is False and r2["total_banco"] == 1

    r3 = funil_store.migrar_json_legado(apps_path=p, forcar=True)
    assert r3["ok"] and r3["total_banco"] == 2
    itens = {a["id"]: a for a in funil_store.listar(apps_path=p)}
    assert itens[apps[0]["id"]]["status"] == "entrevista"
    assert itens[apps[0]["id"]]["notas"] == "Atualização feita no SQLite"
    assert itens["app-ficticio04"]["vaga"] == "Estágio em Dados 4"


# 2. 17 Gupy sem link, idempotência e não-colisão

def test_importacao_17_sem_link_duas_vezes_sem_duplicar_e_sem_colisao(tmp_path):
    p = tmp_path / "candidaturas.json"
    apps_ini = [
        _item_ficticio(90, id="app-cogna", vaga="Estágio em TI", empresa="Empresa Alpha",
                       link="https://alpha.example.com/jobs/55", score=88, notas="notas preservadas",
                       data_candidatura="2026-11-06"),
    ]
    p.write_text(json.dumps({"candidaturas": apps_ini}), encoding="utf-8")

    gupy17 = [
        {
            "empresa": f"Gupy Ficticia {i}",
            "vaga": f"Estagiário(a) {i}",
            "link": "",
            "status": "teste" if i in (2, 5, 9, 12) else "candidatado",
            "etapa": "teste" if i in (2, 5, 9, 12) else "inscricao",
            "prazo": "",
            "data_entrevista": "",
            "ultimo_retorno": "2026-12-30" if i in (2, 5, 9, 12) else "",
            "proximo_passo": "Fazer mapeamento comportamental" if i in (2, 5, 9, 12) else "Aguardar retorno da Gupy",
            "data_candidatura": "2026-12-30",
            "plataforma": "Gupy",
            "local": "São Paulo - SP",
            "distancia": "",
        }
        for i in range(17)
    ]
    fonte = tmp_path / "fonte_muse.json"
    fonte.write_text(json.dumps({"meta_gupy": 17, "candidaturas": gupy17}, ensure_ascii=False), encoding="utf-8")
    fonte_bytes = fonte.read_bytes()

    # Duas execuções seguidas do ciclo completo com a mesma fonte
    r1 = rc.executar_ciclo(
        apps_path=p, estado_path=tmp_path / "dados" / "estado.json",
        nota_path=tmp_path / "Radar.md", fontes_json=[fonte],
        usar_imap=False, enviar_alertas=False, hoje="2026-12-31",
    )
    assert r1["ok"] is True and r1["total"] == 19  # 17 + Alpha + Claro seed

    r2 = rc.executar_ciclo(
        apps_path=p, estado_path=tmp_path / "dados" / "estado.json",
        nota_path=tmp_path / "Radar.md", fontes_json=[fonte],
        usar_imap=False, enviar_alertas=False, hoje="2026-12-31",
    )
    assert r2["adicionados"] == 0 and r2["atualizados"] == 0 and r2["total"] == 19
    assert fonte.read_bytes() == fonte_bytes, "fonte da ponte nunca é alterada nem apagada"

    apps = rc.carregar_apps(p)
    assert len(apps) == 19
    alpha = next(a for a in apps if a["id"] == "app-cogna")
    assert alpha["score"] == 88 and alpha["notas"] == "notas preservadas" and alpha["data_candidatura"] == "2026-11-06"
    em_teste = [a for a in apps if a["status"] == "teste"]
    assert len(em_teste) == 4

    # Testes liberados sem prazo geram alerta deduplicado por faixa estável
    alertas_teste = [a for a in rc.gerar_alertas(apps, hoje="2026-12-31") if a["tipo"] == "teste" and a["faixa"] == "liberado"]
    assert len(alertas_teste) == 4
    assert len({a["chave"] for a in alertas_teste}) == 4  # chaves distintas por candidatura


# 3. Eventos append-only, diff sem escrita ociosa e remoção sem órfãos

def test_eventos_append_only_diff_sem_escrita_e_delete_em_cascata(tmp_path):
    p = tmp_path / "candidaturas.json"
    a = _item_ficticio(1, historico=[{"data": "2026-12-01T10:00:00", "tipo": "criacao", "texto": "e0"}])
    b = _item_ficticio(2)
    funil_store.salvar_todos([a, b], apps_path=p)
    db_p = funil_store.caminho_db(apps_path=p)
    bytes1, mtime1 = db_p.read_bytes(), db_p.stat().st_mtime_ns

    # Regravar idêntico: zero escrita, zero eventos duplicados
    st = funil_store.salvar_todos(funil_store.listar(apps_path=p), apps_path=p)
    assert st["gravado"] is False and st["inseridos"] == st["atualizados"] == st["removidos"] == st["eventos_novos"] == 0
    assert db_p.read_bytes() == bytes1 and db_p.stat().st_mtime_ns == mtime1

    # 25 eventos com MESMO timestamp e texto (mesmo segundo) devem ser 25 eventos distintos no banco
    atuais = funil_store.listar(apps_path=p)
    item_a = next(x for x in atuais if x["id"] == a["id"])
    for k in range(25):
        item_a["historico"].append({"data": "2026-12-31T12:00:00", "tipo": "track_application", "texto": "atualizado"})
    funil_store.salvar_todos(atuais, apps_path=p)

    ev_completos = funil_store.eventos(a["id"], apps_path=p)
    assert len(ev_completos) == 26  # 1 original + 25 novos (append-only sem fundir iguais)
    item_a_lido = next(x for x in funil_store.listar(apps_path=p) if x["id"] == a["id"])
    assert len(item_a_lido["historico"]) == 20
    assert item_a_lido["historico"] == ev_completos[-20:]

    # Remover b pela lista não deixa eventos órfãos
    restantes = [x for x in funil_store.listar(apps_path=p) if x["id"] != b["id"]]
    st_del = funil_store.salvar_todos(restantes, apps_path=p)
    assert st_del["removidos"] == 1
    assert funil_store.contar(apps_path=p) == 1
    assert funil_store.eventos(b["id"], apps_path=p) == []

    # Backup consistente do banco
    dest = tmp_path / "backups_teste" / "copia.db"
    funil_store.backup_banco(dest, apps_path=p)
    assert funil_store.contar(db_path=dest) == 1

    # Exportação explícita (única forma de gerar JSON a partir do funil)
    out_json = tmp_path / "exportado_manualmente.json"
    funil_store.exportar_json(out_json, apps_path=p)
    assert len(json.loads(out_json.read_text(encoding="utf-8"))["candidaturas"]) == 1
    assert not p.exists(), "exportar nunca recria o candidaturas.json legado"


# 4. Adaptador único compartilhado por vagas_agent e radar_candidaturas

def test_vagas_agent_e_radar_usam_exatamente_o_mesmo_banco(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    monkeypatch.setattr(va, "_VAULT", tmp_path)
    monkeypatch.setattr(va, "_CAND_FILE", tmp_path / "candidaturas.json")

    item = va.track_application(
        "Estágio Fictício X", link="https://x.example.com/jobs/1", empresa="ACME", score=80,
    )
    assert len(rc.carregar_apps()) == 1
    assert rc.carregar_apps()[0]["id"] == item["id"]

    atualizado = rc.atualizar_candidatura_manual(item["id"], status="teste")
    assert atualizado is not None and atualizado["status"] == "teste"
    assert va.load_applications()[0]["status"] == "teste"
    assert va.load_applications()[0]["etapa"] == "teste"

    assert funil_store.caminho_db(tmp_path / "candidaturas.json") == rc.funil_db_path(tmp_path / "candidaturas.json")
    assert (tmp_path / "dados" / funil_store.DB_FILENAME).is_file()
    assert not (tmp_path / "candidaturas.json").exists()


# 5. E-mail do GitHub Actions não enxerga nem toca o funil real

def test_email_github_actions_nao_le_nem_altera_funil_real(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    monkeypatch.setattr(va, "_VAULT", tmp_path)
    monkeypatch.setattr(va, "_CAND_FILE", tmp_path / "candidaturas.json")
    monkeypatch.setattr(va, "BASE", tmp_path)
    monkeypatch.setattr(va, "EM_ACTIONS", True)

    va.track_application(
        "Vaga Pessoal Sigilosa", link="https://privada.example.com/jobs/777",
        empresa="EmpresaPessoalSigilosaFicticia", status="teste",
    )
    db_p = funil_store.caminho_db(va._CAND_FILE)
    db_bytes_antes, db_mtime_antes = db_p.read_bytes(), db_p.stat().st_mtime_ns

    vaga_publica = {
        "titulo": "Estágio em Python", "empresa": "Empresa Publica Exemplo",
        "url": "https://publica.example.com/jobs/1", "cidade": "São Paulo",
        "score": 80, "motivos": ["Estágio", "Python"], "nivel_label": "Estágio",
        "sp_ok": True, "ti_ok": True, "modalidade": "Híbrido", "fonte": "Gupy", "nova": True,
    }
    monkeypatch.setattr(va, "coletar", lambda: ([dict(vaga_publica)], [], {"total": 1}))
    monkeypatch.setattr(ia_vagas, "analisar_com_ia", lambda *a, **k: {
        "fonte": "regras", "analise_geral": "ok fictício", "vagas_recomendadas": [],
    }, raising=False)

    radar_recebidos = []
    monta_html_real = va.monta_html

    def _spy_monta_html(*args, **kwargs):
        radar_recebidos.append(kwargs.get("radar"))
        return monta_html_real(*args, **kwargs)

    enviados = []
    monkeypatch.setattr(va, "monta_html", _spy_monta_html)
    monkeypatch.setattr(va, "envia_email", lambda html, assunto: (enviados.append((html, assunto)) or True))
    monkeypatch.setattr(db, "marcar_enviadas", lambda *a, **k: 1)

    args = argparse.Namespace(email=True, dry_run=False, telegram=False, ia=False)
    assert va.executar(args) is True

    assert len(enviados) == 1
    html_enviado = enviados[0][0]
    assert radar_recebidos == [None], "no GitHub Actions o radar pessoal nunca é embutido no e-mail"
    assert "EmpresaPessoalSigilosaFicticia" not in html_enviado
    assert "Vaga Pessoal Sigilosa" not in html_enviado
    assert "Empresa Publica Exemplo" in html_enviado

    assert db_p.read_bytes() == db_bytes_antes and db_p.stat().st_mtime_ns == db_mtime_antes
    assert not (tmp_path / "Radar - Candidaturas.md").exists()
    assert not (tmp_path / "Vagas TI - Lucas.md").exists()


# 6. Privacidade no código público e .gitignore

def test_privacidade_codigo_publico_e_gitignore():
    base = Path(__file__).resolve().parent.parent
    gitignore = (base / ".gitignore").read_text(encoding="utf-8")
    assert "!funil_store.py" in gitignore
    assert "\ndados/" in gitignore and "funil_candidaturas.db" in gitignore

    for nome in ("funil_store.py", "db.py", "vagas_agent.py", "localizacao_taboao.py", "migrar_para_sqlite.py"):
        txt = (base / nome).read_text(encoding="utf-8")
        assert "C:\\Users\\Pichau" not in txt and "Nova pasta" not in txt, f"caminho pessoal exposto em {nome}"

    rc_txt = (base / "radar_candidaturas.py").read_text(encoding="utf-8")
    assert "Lucas precisa confirmar" not in rc_txt
    ui_txt = (base / "ui_radar.py").read_text(encoding="utf-8")
    assert "Lucas está no 2º semestre" not in ui_txt
