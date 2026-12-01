import argparse, json
from pathlib import Path

from curriculo.leitor import ler_curriculo, salvar_base, carregar_base
from curriculo.analisador import analisar
from curriculo.versoes import nova_versao, listar, desfazer
from curriculo.exportador import exportar_docx, exportar_pdf
from curriculo.editor import editar, mostrar_diff, confirmar
from curriculo.sugestoes import sugestoes
from curriculo.adaptador import adaptar


def main():
    ap = argparse.ArgumentParser(description="Mini-agente de currículo IA")
    ap.add_argument("--analisar", action="store_true")
    ap.add_argument("--versoes", action="store_true")
    ap.add_argument("--desfazer", action="store_true")
    ap.add_argument("--editar", type=str, default="")
    ap.add_argument("--chat", action="store_true")
    ap.add_argument("--sugestoes", action="store_true")
    ap.add_argument("--adaptar", type=str, default="")
    ap.add_argument("--perguntas", action="store_true")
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

    if args.editar:
        base = carregar_base()
        if not base:
            print("Carregue um currículo primeiro com --arquivo")
            return
        prop = editar(base, args.editar)
        mostrar_diff(prop)
        confirmar(prop)

    if args.chat:
        base = carregar_base()
        if not base:
            print("Carregue um currículo primeiro com --arquivo")
            return
        print("Modo chat. Digite 'sair' para encerrar.")
        while True:
            instr = input("Pedido: ").strip()
            if instr.lower() in ("sair", "exit", "quit"):
                break
            prop = editar(base, instr)
            mostrar_diff(prop)
            if confirmar(prop):
                base = prop["depois"]

    if args.sugestoes:
        base = carregar_base()
        if not base:
            print("Carregue um currículo primeiro.")
            return
        for s in sugestoes(base):
            print(f"[{s['prioridade'].upper()}] {s['sugestao']}")

    if args.adaptar:
        base = carregar_base()
        if not base:
            print("Carregue um currículo primeiro.")
            return
        r = adaptar(base, args.adaptar)
        print(f"Compatibilidade antes: {r['compatibilidade_antes']} | depois: {r['compatibilidade_depois']}")
        print(f"Keywords: {', '.join(r['keywords'])}")
        nova_versao(r["curriculo"], f"adaptado para vaga")

    if args.perguntas:
        import json
        from pathlib import Path
        respostas = {}
        perguntas = [
            ("financetracker", "O que o FinanceTracker faz hoje (funcionalidades reais)?"),
            ("brutalfit", "O que o BrutalFit Expo faz (funcionalidades reais)?"),
            ("sercom", "Atividades e volume reais no Sercom (chamados/dia, SLA)?"),
            ("certs", "Certificações concluídas e nível de inglês?"),
        ]
        for chave, p in perguntas:
            r = input(p + " ").strip()
            respostas[chave] = r if r else "não sei"
        out = Path("dados/curriculo/respostas.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(respostas, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Salvo em {out}")

if __name__ == "__main__":
    main()