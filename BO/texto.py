"""Ajudas de texto comuns às plataformas."""


def com_frase(frase, texto):
    """Junta a frase de zoeira do Claude (pode ser None) com o texto fixo da mensagem."""
    return f'{frase}\n{texto}' if frase else texto


def juntar_em_mensagens(linhas, limite=2000):
    """Agrupa linhas em textos de até `limite` caracteres (limite de uma mensagem)."""
    mensagens = []
    for linha in linhas:
        if mensagens and len(mensagens[-1]) + 1 + len(linha) <= limite:
            mensagens[-1] += '\n' + linha
        else:
            mensagens.append(linha)
    return mensagens
