import discord
from discord import app_commands
from discord.ext import commands

# Cogs carregados no boot: cada um traz os seus slash commands, eventos e loops
EXTENSOES = ('hbot_discord.cogs.geral', 'hbot_discord.cogs.presenca')


class Arvore(app_commands.CommandTree):
    async def on_error(self, interaction, error):
        print(f'[Hbot] Erro no comando /{interaction.command and interaction.command.name}: {error!r}')
        texto = 'Deu ruim aqui, tenta de novo.'
        if interaction.response.is_done():
            await interaction.followup.send(texto, ephemeral=True)
        else:
            await interaction.response.send_message(texto, ephemeral=True)


class Hbot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True  # privilegiado: a mamada aleatória e o aviso do `prune` leem message.content
        # Só slash commands: o prefixo nunca é usado (on_message abaixo não processa comandos de texto)
        super().__init__(command_prefix=commands.when_mentioned, intents=intents, help_command=None,
                         tree_cls=Arvore)

    async def setup_hook(self):
        for extensao in EXTENSOES:
            await self.load_extension(extensao)
        # Registra os comandos de barra no Discord (globais: valem em todo servidor em que o bot está)
        comandos = await self.tree.sync()
        print(f'{len(comandos)} comandos de barra sincronizados')

    async def on_ready(self):
        print(f'Logged in as {self.user}')

    async def on_message(self, message):
        """Não há comandos de texto: as reações às mensagens ficam nos listeners dos cogs."""
