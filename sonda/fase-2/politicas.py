"""As duas políticas de retenção da régua da fase 2. O tempo é contado em ciclos."""
JANELA, ULTIMO, POLITICAS = 7, 16, ("diaria", "semanal")

def recebe(politica, ciclo):
    """O repositório recebe o backup deste ciclo?"""
    return politica == "diaria" or ciclo % JANELA == 0

def guardar(politica, backups, ciclo):
    """Os backups que ficam depois do expurgo do ciclo."""
    if politica == "diaria": return sorted(backups)[-JANELA:]
    velhos = [b for b in backups if ciclo - b >= JANELA]
    return sorted([b for b in backups if ciclo - b < JANELA] + ([max(velhos)] if velhos else []))

def previsto(politica, pedido):
    """O ciclo em que H1 prevê o repositório zerado."""
    return pedido + 6 if politica == "diaria" else 14

def pedido_da_semente(semente):
    return (semente - 1) % 5 + 1        # 21 a 25: ciclos 1 a 5
