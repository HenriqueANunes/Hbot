import asyncio
from types import SimpleNamespace

import fluxer

import BO.claude
import BO.depara
import BO.mamada
import BO.usuario
from hbot_fluxer import PLATAFORMA
from hbot_fluxer.util import em_segundo_plano

"""Mamadinha aleatória no Fluxer. Sorteio, prompt e frase fixa em BO/mamada.py.
A mamada só soma no contador se o servidor e a pessoa estiverem no de-para."""

ESPERA_EMBED = 3  # segundos: a prévia de links chega depois da mensagem


def talvez_mandar(message):
    """Sorteia (sacola por servidor) e, se for a vez, manda a mamada em segundo plano."""
    if message.guild_id is None:
        return  # em DM, não
    if BO.mamada.sortear(('fluxer', message.guild_id)):
        em_segundo_plano(mandar(message))


async def mandar(message):
    canal = message.channel
    if canal is not None:
        await canal.trigger_typing()
    texto = await gerar(message) or BO.mamada.frase_fixa(message.author.display_name)
    await message.send(texto, tts=True)

    cd_servidor = BO.depara.servidor(PLATAFORMA, message.guild_id)
    cd_user = BO.depara.usuario(PLATAFORMA, message.author.id)
    if cd_servidor and cd_user:
        autor = SimpleNamespace(id=cd_user, name=message.author.display_name)
        BO.usuario.Usuario(user=autor, cd_servidor=cd_servidor, atualizar_nome=False).add_mamada()


def descrever_mensagem(message) -> str:
    return BO.mamada.descrever(
        message.content,
        anexos=[(a.content_type, a.filename) for a in message.attachments],
        figurinhas=[s.name for s in message.stickers],
        previas=[(e.provider.name if e.provider else None, e.title, e.description) for e in message.embeds],
    )


async def gerar(message) -> str | None:
    if not BO.claude.disponivel():
        return None

    # Link sem prévia ainda: espera gerar e busca a mensagem de novo
    if 'http' in (message.content or '') and not message.embeds and message.channel is not None:
        await asyncio.sleep(ESPERA_EMBED)
        try:
            message = await message.channel.fetch_message(message.id)
        except fluxer.HTTPException:
            pass

    return await BO.mamada.gerar(message.author.display_name, message.author.bot, descrever_mensagem(message))
