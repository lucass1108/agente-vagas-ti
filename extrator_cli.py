"""CLI local do Extrator de Vagas (melhoria #1), com gate de confirmação.

Sem `--confirmar`, nada é gravado. Com `--confirmar`, a candidatura passa por
`extrator_store.salvar_candidatura_confirmada` (que deduplica antes de gravar).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import vagas_agent
import extrator_store as store
from extrator_vagas import extrair_vaga, validar_extracao


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Extrai vagas coladas localmente e registra candidatura só após confirmação (--confirmar).",
    )
    parser.add_argument("--texto-arquivo", metavar="CAMINHO", help="Arquivo .txt/.md com o texto da vaga")
    parser.add_argument("--texto", metavar="TEXTO", help="Texto da vaga informado diretamente")
    parser.add_argument("--url", default="", help="URL da vaga (opcional)")
    parser.add_argument("--confirmar", action="store_true", help="Confirma o gate e grava a candidatura")
    parser.add_argument("--status", default="candidatado", choices=list(vagas_agent.APPLICATION_STATUSES))
    parser.add_argument("--nota", default="", help="Nota curta do usuário para a candidatura")
    parser.add_argument("--listar", action="store_true", help="Lista o histórico salvo")
    parser.add_argument("--exportar-json", metavar="CAMINHO", help="Exporta o histórico em JSON")
    parser.add_argument("--exportar-csv", metavar="CAMINHO", help="Exporta o histórico em CSV (Excel PT-BR)")
    return parser


def _ler_texto(caminho: str) -> str | None:
    try:
        return Path(caminho).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as e:
        print(f"[ERRO] Não foi possível ler o arquivo '{caminho}': {e}", file=sys.stderr)
        return None


def _imprimir_lista(registros: list[dict]) -> None:
    print(f"Histórico do extrator: {len(registros)} candidatura(s) salva(s).")
    if not registros:
        print("Nenhuma candidatura registrada ainda. Use --texto ou --texto-arquivo para começar.")
        return
    for r in registros:
        d = r.get("dados") or {}
        print(
            f"{r.get('salvo_em', '')} | {r.get('score', '')} | "
            f"{d.get('senioridade', '')} | {d.get('cargo', '')} — {d.get('empresa', '')} | "
            f"{d.get('local', '')}"
        )


def _exportar(caminho: str, conteudo: str, rotulo: str) -> int:
    try:
        p = Path(caminho)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(conteudo, encoding="utf-8")
    except OSError as e:
        print(f"[ERRO] Não foi possível exportar {rotulo} para '{caminho}': {e}", file=sys.stderr)
        return 2
    print(f"[OK] {rotulo} exportado para '{caminho}'.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _construir_parser()
    args = parser.parse_args(argv)

    tem_texto = bool(args.texto or args.texto_arquivo)
    tem_operacao = bool(args.listar or args.exportar_json or args.exportar_csv)
    if not tem_texto and not tem_operacao:
        parser.print_help()
        return 0

    codigo = 0

    if args.listar:
        _imprimir_lista(store.listar_historico())

    if args.exportar_json:
        rc = _exportar(args.exportar_json, store.exportar_json(), "JSON")
        codigo = codigo or rc
    if args.exportar_csv:
        rc = _exportar(args.exportar_csv, store.exportar_csv(), "CSV")
        codigo = codigo or rc

    if not tem_texto:
        return codigo

    if args.texto_arquivo:
        texto = _ler_texto(args.texto_arquivo)
        if texto is None:
            return 2
    else:
        texto = args.texto or ""

    dados = extrair_vaga(texto, url=args.url or "")
    avisos = validar_extracao(dados) or []
    print("=== Dados extraídos ===")
    print(json.dumps(dados, ensure_ascii=False, indent=2))
    if avisos:
        print("Avisos:")
        for aviso in avisos:
            print(f" - {aviso}")

    if not args.confirmar:
        print("[GATE] Nada foi salvo. Revise os campos acima. Para gravar esta candidatura, rode de novo com --confirmar.")
        return 0

    resultado = store.salvar_candidatura_confirmada(dados, status=args.status, notas=args.nota)
    if resultado.get("salvo"):
        print(f"[OK] Candidatura salva (hash={resultado['hash']}).")
        if resultado.get("aviso"):
            print(f"[AVISO] {resultado['aviso']}")
        return 0
    if resultado.get("duplicada"):
        print(f"[DUPLICADA] Nada foi gravado: {resultado.get('motivo', '')}")
        return 0
    print(f"[ERRO] Nada foi salvo: {resultado.get('erro', 'erro desconhecido')}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
