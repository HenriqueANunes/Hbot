import asyncio

import discord

import BO.claude
import BO.mamada
import BO.usuario

"""Mamadinha aleatória no Discord. Sorteio, prompt e frase fixa em BO/mamada.py."""

ESPERA_EMBED = 3  # segundos: o Discord gera a prévia de links depois da mensagem

# Referências às tasks em andamento (evita que o asyncio as colete antes de terminar)
_tarefas = set()


def talvez_mandar(message):
    """Sorteia e, se for a vez, manda a mamada em segundo plano (a geração leva alguns segundos)."""
    chave = message.guild.id if message.guild else message.channel.id
    if BO.mamada.sortear(chave):
        tarefa = asyncio.create_task(mandar(message))
        _tarefas.add(tarefa)
        tarefa.add_done_callback(_tarefas.discard)


async def mandar(message):
    async with message.channel.typing():
        texto = await gerar(message)
    if not texto:
        texto = BO.mamada.frase_fixa(message.author.display_name)
    await message.channel.send(texto, tts=True, allowed_mentions=discord.AllowedMentions.none())
    BO.usuario.Usuario(user=message.author, cd_servidor=message.guild.id).add_mamada()


def descrever_mensagem(message) -> str:
    """Descreve a mensagem do Discord em texto: conteúdo, anexos, figurinhas e embeds."""
    return BO.mamada.descrever(
        message.content,
        anexos=[(a.content_type, a.filename) for a in message.attachments],
        figurinhas=[f.name for f in message.stickers],
        previas=[(e.provider.name if e.provider else None, e.title, e.description) for e in message.embeds],
    )


async def gerar(message) -> str | None:
    """Gera a frase da mamadinha para o autor de `message`, reagindo a ela. None se falhar."""
    if not BO.claude.disponivel():
        return None

    # Link sem prévia ainda: espera o Discord gerar e busca a mensagem de novo
    if 'http' in message.content and not message.embeds:
        await asyncio.sleep(ESPERA_EMBED)
        try:
            message = await message.channel.fetch_message(message.id)
        except discord.HTTPException:
            pass

    return await BO.mamada.gerar(message.author.display_name, message.author.bot, descrever_mensagem(message))
