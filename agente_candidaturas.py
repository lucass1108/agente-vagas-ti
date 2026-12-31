#!/usr/bin/env python3
"""Mini-Agente de Candidaturas - Gerencia candidaturas de vagas."""
import sys, argparse
sys.path.insert(0, ".")
from vagas_agent import (load_applications, track_application, get_application_stats,
                          list_applications, get_followup_reminders, APPLICATION_STATUSES)

def main():
    ap = argparse.ArgumentParser(description="Mini-Agente: Candidaturas")
    ap.add_argument("--listar", action="store_true", help="Listar candidaturas")
    ap.add_argument("--stats", action="store_true", help="Estatísticas")
    ap.add_argument("--followup", action="store_true", help="Lembretes de follow-up")
    ap.add_argument("--registrar", type=str, help="Registrar candidatura (título da vaga)")
    ap.add_argument("--status", type=str, default="candidatado", choices=list(APPLICATION_STATUSES.keys()))
    ap.add_argument("--nota", type=str, default="", help="Notas")
    ap.add_argument("--empresa", type=str, default="", help="Empresa")
    ap.add_argument("--link", type=str, default="", help="Link da vaga (identidade por URL canônica)")
    ap.add_argument("--id-candidatura", type=str, default="", dest="id_candidatura",
                    help="ID estável da candidatura (identificação por ID)")
    ap.add_argument("--score", type=int, default=0, help="Score")
    ap.add_argument("--prazo", type=str, default="", help="Prazo da etapa/teste (YYYY-MM-DD ou DD/MM/AAAA)")
    ap.add_argument("--etapa", type=str, default="", help="Etapa do funil (inscricao, triagem, teste, entrevista, dinamica, proposta, admissional, contratado)")
    ap.add_argument("--data-entrevista", type=str, default="", dest="data_entrevista", help="Data/hora da entrevista")
    ap.add_argument("--retorno", type=str, default="", help="Último retorno recebido da empresa")
    ap.add_argument("--proximo-passo", type=str, default="", dest="proximo_passo", help="Próximo passo planejado")
    ap.add_argument("--local", type=str, default="", help="Cidade/local da vaga (para faixa de distância)")
    args = ap.parse_args()

    print("=" * 50)
    print("  Mini-Agente: CANDIDATURAS")
    print("=" * 50)

    if args.registrar:
        track_application(title=args.registrar, status=args.status, notes=args.nota,
                          link=args.link, score=args.score, empresa=args.empresa,
                          proximo_passo=args.proximo_passo, app_id=args.id_candidatura,
                          prazo=args.prazo, data_entrevista=args.data_entrevista,
                          etapa=args.etapa, retorno=args.retorno, local=args.local)
    elif args.followup:
        reminders = get_followup_reminders()
        if not reminders:
            print("Nenhum follow-up pendente!")
        else:
            print(f"{len(reminders)} follow-ups pendentes:")
            for app, days in reminders:
                print(f"  - {app['vaga']} ({days} dias sem resposta)")
    elif args.stats:
        s = get_application_stats()
        print(f"Total: {s['total']} | Resposta: {s['taxa_resposta']}% | Entrevista: {s['taxa_entrevista']}%")
        for k, info in APPLICATION_STATUSES.items():
            if s.get(k, 0) > 0:
                print(f"  {info['icon']} {info['label']}: {s[k]}")
    else:
        list_applications()

if __name__ == "__main__":
    main()
