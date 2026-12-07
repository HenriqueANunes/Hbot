import os

import fluxer
from fluxer.ext import commands

from hbot_fluxer import PREFIXO
from hbot_fluxer.util import avisar

# Cogs carregados no boot: cada um traz os seus comandos, eventos e agendamentos
EXTENSOES = ('hbot_fluxer.cogs.geral', 'hbot_fluxer.cogs.presenca')


class Hbot(fluxer.Bot):
    def __init__(self):
        super().__init__(
            command_prefix=PREFIXO,
            help_command=None,  # o h.help é o nosso (cogs/geral.py)
            case_insensitive=True,
            # Descoberta da API (/.well-known/fluxer); vazio = padrão da biblioteca
            instance_url=os.getenv('FLUXER_INSTANCE') or None,
            # Ninguém é notificado, a não ser quem cada mensagem libera explicitamente
            allowed_mentions=fluxer.AllowedMentions.none(),
        )

    async def setup_hook(self):
        for extensao in EXTENSOES:
            await self.load_extension(extensao)

    # Diferente do discord.py, o fluxer.py não despacha eventos para métodos da subclasse (on_ready etc.):
    # eventos ficam nos listeners dos cogs. on_command_error é exceção: o Bot chama o método direto.
    async def on_command_error(self, ctx, error):
        if isinstance(error, commands.CommandNotFound):
            return
        if isinstance(error, commands.NoPrivateMessage):
            await avisar(ctx, 'Esse comando só funciona num servidor.')
        elif isinstance(error, commands.CheckFailure):
            await avisar(ctx, 'Você não tem permissão para esse comando.')
        elif isinstance(error, commands.UserInputError):
            await avisar(ctx, f'Uso: `{PREFIXO}{ctx.command.qualified_name} {ctx.command.signature}`'.rstrip()
                         + f' (veja `{PREFIXO}help`).')
        else:
            erro = getattr(error, 'original', error)
            print(f'[Hbot] Erro no comando {PREFIXO}{ctx.command and ctx.command.name}: {erro!r}')
            await avisar(ctx, 'Deu ruim aqui, tenta de novo.')
