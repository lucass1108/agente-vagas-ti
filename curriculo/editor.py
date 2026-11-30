def editar(curriculo, instrucao):
    """Retorna proposta de alteração (antes/depois). Requer confirmação manual."""
    return {"antes": curriculo, "depois": curriculo, "instrucao": instrucao, "confirmado": False}


def confirmar_edicao(proposta):
    proposta["confirmado"] = True
    return proposta