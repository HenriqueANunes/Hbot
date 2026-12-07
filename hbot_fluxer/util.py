import asyncio

import fluxer

import BO.depara
from hbot_fluxer import PLATAFORMA

"""Ajudas do bot do Fluxer: resposta que some e tradução de pessoas pelo de-para."""

TEMPO_AVISO = 15  # segundos até o aviso (e o comando que o gerou) sumirem

# Referências às tasks em segundo plano (evita que o asyncio as colete antes de terminar)
_tarefas = set()


def em_segundo_plano(coro):
    tarefa = asyncio.create_task(coro)
    _tarefas.add(tarefa)
    tarefa.add_done_callback(_tarefas.discard)
    return tarefa


async def _apagar_depois(*mensagens):
    await asyncio.sleep(TEMPO_AVISO)
    for mensagem in mensagens:
        try:
            await mensagem.delete()
        except fluxer.HTTPException:
            pass  # já apagada ou sem permissão


async def avisar(ctx, texto):
    """No lugar da resposta efêmera do Discord: responde e apaga a resposta e o comando depois de uns segundos."""
    resposta = await ctx.reply(texto)
    em_segundo_plano(_apagar_depois(resposta, ctx.message))


# --- pessoas: membro do Fluxer com o id do Discord ---

_avisados = set()  # quem já apareceu no log como fora do de-para

class Pessoa:
    """Membro do Fluxer que está no de-para. `id` é o id do Discord (o que vai para o banco);
    `membro` é o membro do Fluxer (para mencionar)."""

    def __init__(self, membro, cd_discord):
        self.membro = membro
        self.id = cd_discord
        self.display_name = membro.display_name
        self.name = membro.display_name
        self.mention = membro.mention

    def __repr__(self):
        return f'Pessoa({self.display_name!r}, discord={self.id})'


def pessoa(membro):
    """Pessoa do membro, ou None se ele não está no de-para."""
    cd_discord = BO.depara.usuario(PLATAFORMA, membro.id)
    return Pessoa(membro, cd_discord) if cd_discord else None


async def pessoas_do_cargo(guild, cd_cargo):
    """Pessoas (no de-para, sem bots) com o cargo, em ordem de nome."""
    membros = [m for m in await guild.fetch_members(limit=None) if m.has_role(cd_cargo) and not m.bot]
    ids = BO.depara.usuarios(PLATAFORMA, [m.id for m in membros])
    novos_sem_cadastro = [m for m in membros if m.id not in ids and m.id not in _avisados]
    if novos_sem_cadastro:
        _avisados.update(m.id for m in novos_sem_cadastro)
        print('[Hbot] Fora do de-para (não contam presença): '
              + ', '.join(f'{m.display_name} ({m.id})' for m in novos_sem_cadastro))
    pessoas = [Pessoa(m, ids[m.id]) for m in membros if m.id in ids]
    return sorted(pessoas, key=lambda p: p.display_name.lower())
