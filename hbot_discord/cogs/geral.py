import discord
from discord import app_commands
from discord.ext import commands

import BO.presenca
import BO.usuario
from BO.texto import juntar_em_mensagens
from BO.versao import HBOT_VERSION
from hbot_discord import mamada


class Geral(commands.Cog):
    """Comandos utilitários, mamadas e as reações a mensagens comuns."""

    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author == self.bot.user:
            return

        if 'prune' in message.content.lower():
            await message.channel.send('Não pode usar esse comando lixo!!')
            await message.channel.send('Use /del')

        if message.author == self.bot.get_user('184405311681986560'):
            await message.channel.send('Bot lixo!')

        # Quando um usuario envia uma mensagem no chat, há uma chance de o bot mandar ele mamar
        # (1 a cada 10 mensagens, por servidor; em DM, por canal) — ver BO/mamada.py
        mamada.talvez_mandar(message)

    # Lista os comandos disponíveis com uma breve explicação
    @app_commands.command(name="help", description="Lista os comandos do Hbot com uma breve explicação.")
    async def help_command(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="Comandos do Hbot",
            description="Digite `/` no chat para ver os comandos e os parâmetros de cada um.",
            color=discord.Color.blurple(),
        )
        embed.add_field(name="/help", value="Mostra esta lista de comandos.", inline=False)
        embed.add_field(name="/version", value="Mostra a versão atual do Hbot.", inline=False)
        embed.add_field(name="/del quantidade",
                        value="Apaga as últimas mensagens do canal. Requer permissão de gerenciar mensagens.",
                        inline=False)
        embed.add_field(name="/fbe extensao [profundidade=100]",
                        value="Procura no histórico e posta as URLs dos anexos que terminam em `extensao`. Ex.: `pdf`.",
                        inline=False)
        embed.add_field(name="/mamadas", value="Mostra quantas mamadas você acumulou.", inline=False)
        embed.add_field(name="/rank", value="Ranking de mamadas do servidor.", inline=False)
        embed.add_field(name="/presente",
                        value=f"Marca presença na sessão de hoje (segunda e quinta, das "
                              f"{BO.presenca.ABERTURA.strftime('%Hh')} às {BO.presenca.FECHAMENTO.strftime('%Hh')}).",
                        inline=False)
        embed.add_field(name="/ausente motivo [quando]",
                        value="Avisa que não vai. Sem `quando`, vale a próxima sessão; com antecedência: `seg`, `qui` ou "
                              "`DD/MM`. O cargo vota numa enquete até o fechamento: "
                              "quem não vota conta a favor; com metade ou mais contra, a ausência é cancelada "
                              "(vira falta se a lista já fechou).", inline=False)
        embed.add_field(name="/lista",
                        value="Mostra quem já marcou presença/ausência na sessão de hoje (ou na próxima) "
                              "e quem falta.", inline=False)
        embed.add_field(name="/faltas [mes]",
                        value="Faltas e ausências do mês (`MM/AAAA`). No dia 1, quem mais faltou no mês anterior "
                              "ganha uma mamada.",
                        inline=False)
        embed.add_field(name="/presenca_config canal cargo",
                        value="Define o canal dos avisos e o cargo de quem precisa marcar. Requer permissão de "
                              "gerenciar o servidor.",
                        inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # Mostra a versão atual do Hbot
    @app_commands.command(name="version", description="Mostra a versão atual do Hbot.")
    async def version_command(self, interaction: discord.Interaction):
        await interaction.response.send_message(f"Hbot v{HBOT_VERSION}")

    # Encontra os anexos com uma extensão no histórico do canal
    @app_commands.command(name="fbe",
                          description="Posta as URLs dos anexos do histórico do canal com a extensão informada.")
    @app_commands.describe(extensao="Final do nome do arquivo. Ex.: pdf",
                           profundidade="Quantas mensagens do histórico varrer (padrão 100)")
    async def get_file_by_extension(self, interaction: discord.Interaction, extensao: str,
                                    profundidade: app_commands.Range[int, 1, 1000] = 100):
        await interaction.response.defer()
        urls = []
        async for message in interaction.channel.history(before=interaction.created_at, limit=profundidade):
            urls.extend(a.url for a in message.attachments if a.filename.lower().endswith(extensao.lower()))
        if not urls:
            await interaction.followup.send(f'Nenhum anexo `{extensao}` nas últimas {profundidade} mensagens.')
            return
        for texto in juntar_em_mensagens(urls):
            await interaction.followup.send(texto)

    # Apaga as últimas mensagens do canal
    @app_commands.command(name="del", description="Apaga as últimas mensagens do canal.")
    @app_commands.describe(quantidade="Quantas mensagens apagar")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    async def delete_messages(self, interaction: discord.Interaction, quantidade: app_commands.Range[int, 1, 500]):
        await interaction.response.defer(ephemeral=True)
        try:
            apagadas = await interaction.channel.purge(limit=quantidade, before=interaction.created_at)
        except discord.Forbidden:
            await interaction.followup.send('Não tenho permissão de gerenciar mensagens neste canal.', ephemeral=True)
            return
        await interaction.followup.send(f'🗑️ {len(apagadas)} mensagem(ns) apagada(s).', ephemeral=True)

    @app_commands.command(name="mamadas", description="Mostra quantas mamadas você acumulou.")
    @app_commands.guild_only()
    async def get_mamadas(self, interaction: discord.Interaction):
        qtd_mamadas = BO.usuario.Usuario(user=interaction.user, cd_servidor=interaction.guild_id).get_mamadas()
        await interaction.response.send_message(f'Você mamou {qtd_mamadas} vezes.')

    @app_commands.command(name="rank", description="Ranking de mamadas do servidor.")
    @app_commands.guild_only()
    async def get_rank(self, interaction: discord.Interaction):
        rank_mamadas = BO.usuario.Usuario(user=interaction.user, cd_servidor=interaction.guild_id).get_rank_mamadas()
        await interaction.response.send_message(rank_mamadas)


async def setup(bot):
    await bot.add_cog(Geral(bot))
