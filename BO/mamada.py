import random

import BO.claude

"""
"Mamadinha" aleatória: de vez em quando o bot interrompe alguém no chat mandando mamar.

- Sorteio por "sacola" (shuffle bag) por servidor (em DM, por canal): 10 fichas
  embaralhadas, só uma premiada. Exatamente 1 mamada a cada 10 mensagens, sem
  sequências longas sem nada. As sacolas ficam só em memória.
- A frase é gerada pelo Claude reagindo à mensagem (BO/claude.py); sem Claude
  (erro, timeout, sem token, outra geração rodando), usa a frase fixa.

Aqui fica só o que não depende da plataforma (sorteio, prompt, frase fixa). Ler a mensagem,
mostrar "digitando…", enviar e somar a mamada ficam em cada bot (ex.: hbot_discord/mamada.py).
"""

TAMANHO_SACOLA = 10
MAX_CHARS_MENSAGEM = 500

# Instruções da mamada (vêm depois da PERSONA do BO/claude.py) — personalizar aqui.
INSTRUCOES = (
    'A piada interna do servidor é "mamar": de vez em quando você interrompe alguém e zoa a pessoa com isso. '
    'Quem mama é sempre o usuário, e quem é mamado é sempre você (o Hbot). Não precisa usar '
    'a expressão "dar uma mamadinha": vale qualquer variação (mamar, mamada, mamadinha, '
    'perguntar se não quer mamar, cobrar a mamada do dia...). \n\n'
    'Tom bem pesado de zoeira entre amigos: deve xingar, humilhar e falar palavrão à vontade. '
    'Escreva UMA frase curta (no máximo 20 palavras), informal, só em português do Brasil, que '
    'zoe o usuário com base no que ele acabou de mandar e puxe a piada de mamar. Se for um link, '
    'zoe o conteúdo do link (o vídeo, o jogo, a reunião...). Varie a estrutura e o jeito '
    '(ordem, pergunta, ironia, chantagem, troca, "castigo"). Responda só com a frase, sem aspas.'
)

_sacolas = {}


def sortear(chave) -> bool:
    sacola = _sacolas.get(chave)
    if not sacola:
        sacola = [True] + [False] * (TAMANHO_SACOLA - 1)
        random.shuffle(sacola)
        _sacolas[chave] = sacola
    return sacola.pop()


def frase_fixa(nome: str) -> str:
    """Frase usada quando o Claude não gera nada."""
    return f'Da uma mamadinha aqui {nome}'


def descrever(conteudo, anexos=(), figurinhas=(), previas=()) -> str:
    """Descreve uma mensagem em texto para o prompt.
    anexos: [(content_type, nome do arquivo)] · figurinhas: [nome] · previas: [(site, título, descrição)]."""
    partes = []
    if conteudo:
        partes.append(f'o texto "{conteudo[:MAX_CHARS_MENSAGEM]}"')
    for content_type, nome_arquivo in anexos:
        tipo = (content_type or '').split('/')[0]
        tipo = {'image': 'uma imagem', 'video': 'um vídeo', 'audio': 'um áudio'}.get(tipo, 'um arquivo')
        partes.append(f'{tipo} ({nome_arquivo})')
    for nome in figurinhas:
        partes.append(f'a figurinha "{nome}"')
    for site, titulo, descricao in previas:
        if not (titulo or descricao):
            continue
        origem = f' do {site}' if site else ''
        resumo = ' — '.join(t for t in (titulo, (descricao or '')[:200]) if t)
        partes.append(f'a prévia{origem}: "{resumo}"')
    return ' + '.join(partes) or 'uma mensagem sem texto'


async def gerar(nome_autor: str, autor_eh_bot: bool, descricao: str) -> str | None:
    """Gera a frase da mamadinha para quem mandou a mensagem descrita. None se falhar."""
    if not BO.claude.disponivel():
        return None
    quem = 'O bot' if autor_eh_bot else 'O usuário'
    prompt = f'{quem} {nome_autor} acabou de mandar no chat: {descricao}'
    return await BO.claude.gerar(prompt, INSTRUCOES)
