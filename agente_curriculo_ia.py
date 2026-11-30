import argparse, json
from pathlib import Path

from curriculo.leitor import ler_curriculo, salvar_base, carregar_base
from curriculo.analisador import analisar
from curriculo.versoes import nova_versao, listar, desfazer
from curriculo.exportador import exportar_docx, exportar_pdf


def main():
    ap = argparse.ArgumentParser(description="Mini-agente de currículo IA")
    ap.add_argument("--analisar", action="store_true")
    ap.add_argument("--versoes", action="store_true")
    ap.add_argument("--desfazer", action="store_true")
    ap.add_argument("--exportar", action="store_true")
    ap.add_argument("--arquivo", type=str, default="")
    args = ap.parse_args()

    if args.arquivo:
        dados = ler_curriculo(args.arquivo)
        salvar_base(dados)
        print(f"Currículo carregado e salvo em dados/curriculo/curriculo_base.json")

    if args.analisar:
        base = carregar_base()
        if not base:
            print("Carregue um currículo primeiro com --arquivo")
            return
        res = analisar(base)
        print(f"\nNota: {res['nota']}/100")
        for c in res["criterios"]:
            print(f"  - {c['nome']}: {c['nota']} pts — {c['motivo']}")
            print(f"      Correção: {c['correcao']}")
        if "gemini" in res:
            print("\nGemini:", res["gemini"])
        nova_versao(base, "análise inicial")

    if args.versoes:
        for v in listar():
            print(f"v{v['versao']} — {v['data']} — {v['instrucao']}")

    if args.desfazer:
        r = desfazer()
        print("Desfeito." if r else "Nada a desfazer.")

    if args.exportar:
        base = carregar_base()
        if not base:
            print("Carregue um currículo primeiro.")
            return
        d = exportar_docx(base)
        t = exportar_pdf(base)
        print(f"Exportado: {d} e {t}")

if __name__ == "__main__":
    main()