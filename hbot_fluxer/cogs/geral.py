import fluxer
from fluxer.ext import commands

import BO.depara
import BO.presenca
import BO.usuario
from BO.texto import juntar_em_mensagens
from BO.versao import HBOT_VERSION
from hbot_fluxer import PLATAFORMA, PREFIXO, mamada
from hbot_fluxer.util import avisar, pessoa

class Geral(commands.Cog):
    """Comandos utilitários, mamadas e as reações a mensagens comuns."""

    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_ready(self):
        print(f'Logged in as {self.bot.user}')

    @commands.Cog.listener()
    async def on_message(self, message):
        if self.bot.user is not None and message.author.id == self.bot.user.id:
            return
        if (message.content or '').lower().startswith(PREFIXO):
            return  # comando: não entra no sorteio da mamada

        if 'prune' in (message.content or '').lower():
            await message.send('Não pode usar esse comando lixo!!')
            await message.send(f'Use {PREFIXO}del')

        # Quando alguém manda uma mensagem, há uma chance de o bot mandar ele mamar
        # (1 a cada 10 mensagens, por servidor) — ver BO/mamada.py
        mamada.talvez_mandar(message)

    @commands.command(name='help')
    async def help_command(self, ctx):
        """Lista os comandos do Hbot."""
        p = PREFIXO
        abertura, fechamento = BO.presenca.ABERTURA.strftime('%Hh'), BO.presenca.FECHAMENTO.strftime('%Hh')
        linhas = [
            '**Comandos do Hbot** (parâmetros entre `[]` são opcionais)',
            f'`{p}help` — esta lista.',
            f'`{p}version` — versão do Hbot.',
            f'`{p}del quantidade` — apaga as últimas mensagens do canal (até 500). Requer gerenciar mensagens.',
            f'`{p}fbe extensao [profundidade=100]` — posta as URLs dos anexos do histórico que terminam em '
            f'`extensao` (ex.: `pdf`).',
            f'`{p}mamadas` — quantas mamadas você acumulou (soma com o Discord).',
            f'`{p}rank` — ranking de mamadas.',
            f'`{p}presente` — marca presença na sessão de hoje (segunda e quinta, das {abertura} às {fechamento}).',
            f'`{p}ausente [quando] motivo` — avisa que não vai. Sem `quando`, vale a próxima sessão; com antecedência: '
            f'`seg`, `qui` ou `DD/MM` (ex.: `{p}ausente qui viagem`). O cargo vota reagindo 👍/👎 até o fechamento: '
            f'quem não vota conta a favor; com metade ou mais contra, a ausência é cancelada (vira falta se a lista '
            f'já fechou).',
            f'`{p}lista` — quem já marcou presença/ausência na sessão de hoje (ou na próxima) e quem falta.',
            f'`{p}faltas [MM/AAAA]` — faltas e ausências do mês.',
            f'`{p}presenca_config #canal @cargo` — canal dos avisos e cargo de quem precisa marcar. Requer '
            f'gerenciar o servidor.',
        ]
        await ctx.send('\n'.join(linhas))

    @commands.command(name='version')
    async def version_command(self, ctx):
        """Mostra a versão do Hbot."""
        await ctx.send(f'Hbot v{HBOT_VERSION}')

    @commands.command(name='fbe')
    async def get_file_by_extension(self, ctx, extensao: str, profundidade: int = 100):
        """Posta as URLs dos anexos do histórico com a extensão informada."""
        profundidade = max(1, min(profundidade, 1000))
        urls = []
        async for message in ctx.channel.history(limit=profundidade, before=ctx.message.id):
            urls.extend(a.url for a in message.attachments if a.filename.lower().endswith(extensao.lower()))
        if not urls:
            await ctx.send(f'Nenhum anexo `{extensao}` nas últimas {profundidade} mensagens.')
            return
        for texto in juntar_em_mensagens(urls):
            await ctx.send(texto)

    @commands.command(name='del')
    @commands.guild_only()
    @commands.has_permissions(manage_messages=True)
    async def delete_messages(self, ctx, quantidade: int):
        """Apaga as últimas mensagens do canal (e o próprio comando)."""
        if not 1 <= quantidade <= 500:
            await avisar(ctx, 'Dá pra apagar de 1 a 500 mensagens.')
            return
        try:
            apagadas = await ctx.channel.purge(limit=quantidade, before=ctx.message.id)
        except fluxer.Forbidden:
            await avisar(ctx, 'Não tenho permissão de gerenciar mensagens neste canal.')
            return
        await avisar(ctx, f'🗑️ {len(apagadas)} mensagem(ns) apagada(s).')

    def _servidor_e_pessoa(self, ctx):
        return BO.depara.servidor(PLATAFORMA, ctx.guild.id), pessoa(ctx.author)

    @commands.command(name='mamadas')
    @commands.guild_only()
    async def get_mamadas(self, ctx):
        """Quantas mamadas você acumulou."""
        cd_servidor, quem = self._servidor_e_pessoa(ctx)
        if not (cd_servidor and quem):
            await avisar(ctx, 'Você (ou este servidor) não está cadastrado no Hbot.')
            return
        qtd = BO.usuario.Usuario(user=quem, cd_servidor=cd_servidor, atualizar_nome=False).get_mamadas()
        await ctx.send(f'Você mamou {qtd} vezes.')

    @commands.command(name='rank')
    @commands.guild_only()
    async def get_rank(self, ctx):
        """Ranking de mamadas (nomes do Discord)."""
        cd_servidor, quem = self._servidor_e_pessoa(ctx)
        if not (cd_servidor and quem):
            await avisar(ctx, 'Você (ou este servidor) não está cadastrado no Hbot.')
            return
        await ctx.send(BO.usuario.Usuario(user=quem, cd_servidor=cd_servidor, atualizar_nome=False).get_rank_mamadas())


async def setup(bot):
    await bot.add_cog(Geral(bot))
