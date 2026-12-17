import re
from datetime import timedelta

import fluxer
from fluxer.ext import commands, tasks

import BO.anuncios
import BO.depara
import BO.presenca
import BO.presenca_mensagens
import BO.votacao
from BO.texto import com_frase
from hbot_fluxer import PLATAFORMA, PREFIXO
from hbot_fluxer.util import avisar, pessoa, pessoas_do_cargo

"""
Lista de presença no Fluxer. Regras, horários e banco em BO/presenca.py; os ids gravados são os do Discord
(de-para), então presença marcada aqui conta igual à do Discord, e a lista sai igual nas duas plataformas.

A votação da ausência é por enquete nativa, como no Discord, e é compartilhada com ele (BO/votacao.py): vale um
voto por pessoa somando as duas plataformas (o mais recente), e o resultado é anunciado nas duas.
"""

P = PREFIXO


def _id(texto):
    """Id de uma menção (`<#123>`, `<@&123>`) ou de um número solto; None se não tiver."""
    achado = re.search(r'\d+', texto or '')
    return int(achado.group()) if achado else None


def nova_enquete(votacao):
    """Enquete do Fluxer que dura até o fechamento da sessão (horas inteiras, mín. 1h)."""
    enquete = fluxer.Poll(question=BO.votacao.pergunta_enquete(votacao),
                          duration=timedelta(hours=BO.votacao.horas_enquete(votacao)))
    for texto, emoji, _ in BO.votacao.RESPOSTAS:
        enquete.add_answer(text=texto, emoji=emoji)
    return enquete


def mencionar(membros):
    """([menção ou nome], [ids do Fluxer]) — menciona quem está no de-para; os outros vão pelo nome."""
    ids = BO.depara.externos(PLATAFORMA, [m.id for m in membros])
    partes = [f'<@{ids[m.id]}>' if m.id in ids else m.display_name for m in membros]
    return partes, [ids[m.id] for m in membros if m.id in ids]


class Presenca(commands.Cog):
    """Lista de presença das sessões de segunda e quinta."""

    def __init__(self, bot):
        self.bot = bot

    # --- config e membros ---

    def config(self, guild):
        """(cd_servidor do Discord, canal, cargo) do servidor, ou None se falta config, de-para ou canal/cargo sumiu."""
        if guild is None:
            return None
        config = BO.depara.get_config(PLATAFORMA, guild.id)
        cd_servidor = BO.depara.servidor(PLATAFORMA, guild.id)
        if not (config and cd_servidor):
            return None
        canal, cargo = guild.get_channel(config[0]), guild.get_role(config[1])
        return (cd_servidor, canal, cargo) if canal and cargo else None

    def configs(self):
        """[(guild, cd_servidor, canal, cargo)] dos servidores do Fluxer com a lista configurada."""
        resultado = []
        for cd_guild, _, _ in BO.depara.get_configs(PLATAFORMA):
            guild = self.bot.get_guild(cd_guild)
            config = self.config(guild)
            if config:
                resultado.append((guild, *config))
        return resultado

    def guild_do_servidor(self, cd_servidor):
        """(guild do Fluxer, configurado no banco) do servidor do Discord `cd_servidor`. guild None = indisponível."""
        cd_guild = BO.depara.servidor_externo(PLATAFORMA, cd_servidor)
        configurado = bool(cd_guild and BO.depara.get_config(PLATAFORMA, cd_guild))
        return (self.bot.get_guild(cd_guild) if configurado else None), configurado

    async def membros_da_lista(self, guild, cd_servidor, cargo):
        """Atualiza quem tem o cargo aqui e devolve a lista unida das plataformas ([BO.presenca.Membro])."""
        BO.presenca.atualizar_membros(cd_servidor, PLATAFORMA, await pessoas_do_cargo(guild, cargo.id))
        return BO.presenca.membros_da_lista(cd_servidor)

    async def checar(self, ctx):
        """(cd_servidor, canal, cargo, pessoa) de quem chamou, ou None depois de avisar o motivo."""
        config = self.config(ctx.guild)
        if not config:
            await avisar(ctx, f'A lista de presença não está configurada (ou o servidor não está no de-para). '
                              f'Use `{P}presenca_config`.')
            return None
        cd_servidor, canal, cargo = config
        membro = await ctx.guild.fetch_member(ctx.author.id)
        if not membro.has_role(cargo.id):
            await avisar(ctx, f'Você não está na lista (cargo **{cargo.name}**).')
            return None
        quem = pessoa(membro)
        if quem is None:
            await avisar(ctx, 'Você não está cadastrado no Hbot (falta o de-para com a sua conta do Discord).')
            return None
        return cd_servidor, canal, cargo, quem

    # --- ciclo de vida ---

    def _loops(self):
        return (self.abrir_lista, self.lembrar_lista, self.fechar_lista, self.premiar_faltas,
                self.sincronizar_votacoes)

    @commands.Cog.listener()
    async def on_ready(self):
        # on_ready pode disparar de novo em reconexões: só inicia os loops uma vez
        for loop in self._loops():
            if not loop.is_running():
                loop.start()

    async def cog_unload(self):
        for loop in self._loops():
            loop.cancel()

    @commands.Cog.listener()
    async def on_guild_available(self, guild):
        """Recupera o que o bot perdeu fora do ar: fecha a lista de hoje em silêncio e faz a premiação."""
        config = self.config(guild)
        if not config:
            return
        cd_servidor, _, cargo = config
        hoje = BO.presenca.agora().date()
        if BO.presenca.eh_dia_de_sessao(hoje) and not BO.presenca.lista_aberta():
            BO.presenca.registrar_faltas(cd_servidor, await self.membros_da_lista(guild, cd_servidor, cargo), hoje,
                                         PLATAFORMA)
        await self.premiar_mes_anterior()

    # --- comandos ---

    @commands.command(name='presente')
    @commands.guild_only()
    async def presente(self, ctx):
        """Marca presença na sessão de hoje."""
        checado = await self.checar(ctx)
        if not checado:
            return
        cd_servidor, _, _, quem = checado
        erro = BO.presenca.erro_presente()
        if erro:
            await avisar(ctx, erro)
            return
        hoje = BO.presenca.agora().date()
        cancelada = BO.votacao.cancelar(cd_servidor, quem.id, hoje)
        BO.presenca.marcar(cd_servidor, quem, hoje, 'presente', plataforma=PLATAFORMA)
        if cancelada:
            await ctx.send(BO.votacao.texto_desfecho(cancelada, None, None))
            await self.anunciar_desfecho(cancelada, avisar=False)  # já avisou aqui (o Discord avisa lá)
        else:
            await ctx.send(f'✅ {quem.display_name} vai hoje!')

    @commands.command(name='ausente')
    @commands.guild_only()
    async def ausente(self, ctx, *, texto: str):
        """[quando] motivo — avisa que não vai; o cargo vota por enquete (aqui e no Discord)."""
        checado = await self.checar(ctx)
        if not checado:
            return
        cd_servidor, canal, cargo, quem = checado

        # `quando` opcional na frente: h.ausente qui viagem / h.ausente 15/12 dentista / h.ausente doente
        primeira, _, resto = texto.strip().partition(' ')
        if resto.strip() and BO.presenca.ler_data(primeira, BO.presenca.agora().date()) is not None:
            quando, motivo = primeira, resto.strip()
        else:
            quando, motivo = None, texto.strip()
        motivo = motivo[:200]

        dia, erro = BO.presenca.dia_da_ausencia(quando)
        if erro:
            await avisar(ctx, erro)
            return
        quando = BO.presenca.formatar_dia(dia)
        anterior = BO.presenca.get_marcacao(cd_servidor, quem.id, dia)
        if anterior and anterior['status'] in ('ausente', 'pendente'):
            situacao = 'em votação' if anterior['status'] == 'pendente' else 'aprovada'
            await avisar(ctx, f'Você já tem uma ausência {situacao} para {quando}.')
            return

        votantes = [m for m in await self.membros_da_lista(ctx.guild, cd_servidor, cargo) if m.id != quem.id]
        if not votantes:  # ninguém pra votar
            BO.presenca.marcar(cd_servidor, quem, dia, 'ausente', motivo, plataforma=PLATAFORMA)
            await ctx.send(f'🙋 Ausência marcada para {quando} (ninguém mais no cargo pra votar).')
            return

        await ctx.channel.trigger_typing()  # a frase do Claude leva uns segundos
        votacao = {'nome': quem.display_name, 'data': dia, 'motivo': motivo}
        frase = await BO.presenca_mensagens.frase_votacao(quem.display_name, motivo)
        mensagem = await self.enviar_votacao(canal, cargo, votacao, frase)
        if mensagem is None:
            await avisar(ctx, 'Não consegui abrir a votação (o bot precisa da permissão de enviar enquetes no canal '
                              'da lista).')
            return
        BO.votacao.abrir(cd_servidor, quem, dia, motivo, PLATAFORMA, canal.id, mensagem.id, frase)
        if canal.id != ctx.channel.id:
            await ctx.send(f'🗳️ {quem.display_name} não vai {quando} ("{motivo}"). Votação aberta: {mensagem.jump_url}')

    @commands.command(name='lista')
    @commands.guild_only()
    async def lista(self, ctx):
        """Quem já marcou presença/ausência na sessão de hoje (ou na próxima)."""
        config = self.config(ctx.guild)
        if not config:
            await avisar(ctx, f'A lista de presença não está configurada. Use `{P}presenca_config`.')
            return
        cd_servidor, _, cargo = config
        dia = BO.presenca.dia_da_lista()
        fechada = dia == BO.presenca.agora().date() and not BO.presenca.lista_aberta()
        grupos = BO.presenca.agrupar_lista(await self.membros_da_lista(ctx.guild, cd_servidor, cargo),
                                           BO.presenca.get_marcacoes(cd_servidor, dia), fechada)
        await ctx.send(BO.presenca.texto_lista(grupos, dia, fechada))

    @commands.command(name='faltas')
    @commands.guild_only()
    async def faltas(self, ctx, mes: str = None):
        """[MM/AAAA] — faltas e ausências do mês."""
        cd_servidor = BO.depara.servidor(PLATAFORMA, ctx.guild.id)
        if not cd_servidor:
            await avisar(ctx, 'Este servidor não está cadastrado no Hbot (de-para).')
            return
        if mes:
            mes = BO.presenca.ler_mes(mes)
            if mes is None:
                await avisar(ctx, 'Use o mês no formato `MM/AAAA`. Ex.: `10/2026`.')
                return
        else:
            mes = BO.presenca.agora().date().replace(day=1)
        await ctx.send(BO.presenca.texto_faltas(cd_servidor, mes))

    @commands.command(name='presenca_config')
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def presenca_config(self, ctx, canal: str, cargo: str):
        """#canal @cargo — canal dos avisos e cargo de quem precisa marcar."""
        canal_obj, cargo_obj = ctx.guild.get_channel(_id(canal)), ctx.guild.get_role(_id(cargo))
        if not (canal_obj and cargo_obj):
            await avisar(ctx, f'Não achei o canal ou o cargo. Use `{P}presenca_config #canal @cargo`.')
            return
        BO.depara.set_config(PLATAFORMA, ctx.guild.id, canal_obj.id, cargo_obj.id)
        texto = f'Feito! Avisos em {canal_obj.mention}, lista do cargo **{cargo_obj.name}**.'
        if not BO.depara.servidor(PLATAFORMA, ctx.guild.id):
            texto += (f'\n⚠️ Este servidor ainda não está no de-para (id `{ctx.guild.id}`): '
                      f'a lista só funciona depois de cadastrado.')
        await ctx.send(texto)

    # --- votação das ausências (compartilhada, ver BO/votacao.py) ---

    async def enviar_votacao(self, canal, cargo, votacao, frase):
        """Manda a mensagem da votação com a enquete. None se não conseguiu."""
        texto = BO.votacao.texto_votacao(cargo.mention, votacao)
        try:
            return await canal.send(com_frase(frase, texto), poll=nova_enquete(votacao),
                                    allowed_mentions=fluxer.AllowedMentions(roles=[cargo]))
        except fluxer.HTTPException as erro:
            print(f'[Hbot] Erro ao abrir a enquete da votação de ausência: {erro}')
            return None

    async def buscar_enquete(self, votacao):
        """Mensagem da enquete daqui desta votação, ou None (sem mensagem aqui, canal sumiu ou apagada)."""
        ids = BO.votacao.mensagem(votacao['id'], PLATAFORMA)
        canal = ids and self.bot.get_channel(ids[0])
        if canal is None:
            return None
        try:
            return await canal.fetch_message(ids[1])
        except fluxer.HTTPException:
            return None

    async def sincronizar(self, votacao):
        """Copia para o banco os votos da enquete daqui e decide a votação se todos já votaram."""
        guild, _ = self.guild_do_servidor(votacao['cd_servidor'])
        mensagem = await self.buscar_enquete(votacao)
        if mensagem is not None and mensagem.poll is not None:
            votaram = {}  # id do Fluxer → voto
            for resposta in mensagem.poll.answers:
                voto = BO.votacao.VOTO_DA_RESPOSTA.get(resposta.text)
                if voto:
                    async for usuario in resposta.voters():
                        if not usuario.bot:
                            votaram[usuario.id] = voto
            discord_de = BO.depara.usuarios(PLATAFORMA, set(votaram))
            votos = {discord_de[i]: voto for i, voto in votaram.items() if i in discord_de}
            BO.votacao.sincronizar_votos(votacao['id'], PLATAFORMA, votos)
        config = self.config(guild)
        if config:
            cd_servidor, _, cargo = config
            await self.membros_da_lista(guild, cd_servidor, cargo)  # votantes em dia
        if BO.votacao.todos_votaram(votacao) and BO.votacao.decidir(votacao['id']):
            await self.anunciar_desfechos()

    async def _voto(self, payload):
        votacao = BO.votacao.por_mensagem(PLATAFORMA, payload.message_id)
        if votacao:
            await self.sincronizar(votacao)

    @commands.Cog.listener()
    async def on_raw_poll_vote_add(self, payload):
        await self._voto(payload)

    @commands.Cog.listener()
    async def on_raw_poll_vote_remove(self, payload):
        await self._voto(payload)

    async def abrir_votacoes_de_fora(self):
        """Abre aqui a votação das ausências pedidas no Discord."""
        for votacao in BO.votacao.abertas_sem_mensagem(PLATAFORMA):
            guild, _ = self.guild_do_servidor(votacao['cd_servidor'])
            config = self.config(guild)
            if not config:
                continue
            _, canal, cargo = config
            frase = await BO.anuncios.frase(f'votacao:{votacao["id"]}', lambda: BO.presenca_mensagens.frase_votacao(
                votacao['nome'], votacao['motivo']))
            mensagem = await self.enviar_votacao(canal, cargo, votacao, frase)
            if mensagem is not None:
                BO.votacao.registrar_mensagem(votacao['id'], PLATAFORMA, canal.id, mensagem.id)

    async def decidir_vencidas(self, ate):
        """Decide as votações cujo prazo (fechamento da sessão) já passou, de qualquer plataforma."""
        momento = BO.presenca.agora()
        for votacao in BO.votacao.abertas(ate=ate):
            if momento >= BO.presenca.fechamento_em(votacao['data']):
                await self.sincronizar(votacao)  # últimos votos daqui (decide se todos votaram)
                BO.votacao.decidir(votacao['id'])  # senão, decide pelo prazo (no-op se já decidida)

    async def encerrar_enquete(self, votacao):
        mensagem = await self.buscar_enquete(votacao)
        if mensagem is not None and mensagem.poll is not None and not mensagem.poll.is_finalized():
            try:
                await mensagem.end_poll()
            except fluxer.HTTPException:
                pass  # já encerrada (ex.: venceu o prazo ao mesmo tempo)

    async def anunciar_desfecho(self, votacao, avisar=True):
        """Encerra a enquete daqui e anuncia o resultado (o mesmo do Discord). Uma vez por votação."""
        guild, configurado = self.guild_do_servidor(votacao['cd_servidor'])
        config = self.config(guild)
        if configurado and not config:
            return  # servidor ainda não disponível: tenta de novo na próxima sincronização
        if not BO.anuncios.reivindicar('votacao', votacao['id'], PLATAFORMA):
            return
        await self.encerrar_enquete(votacao)
        if not (avisar and config):
            return
        _, canal, _ = config
        mencoes, ids = mencionar([BO.presenca.Membro(votacao['cd_user'], votacao['nome'])])
        texto = BO.votacao.texto_desfecho(votacao, mencoes[0], f'{P}presente')
        frase = None
        if votacao['resultado'] != 'cancelada':
            frase = await BO.anuncios.frase(f'resultado:{votacao["id"]}', lambda: BO.presenca_mensagens.frase_resultado(
                votacao['nome'], votacao['motivo'], votacao['resultado'] == 'aprovada', votacao['lista_fechada']))
        await canal.send(com_frase(frase, texto), allowed_mentions=fluxer.AllowedMentions(users=ids))

    async def anunciar_desfechos(self):
        for votacao in BO.votacao.decididas_sem_anuncio(PLATAFORMA):
            await self.anunciar_desfecho(votacao)

    @tasks.loop(minutes=1)
    async def sincronizar_votacoes(self):
        """Atualiza quem está no cargo daqui, abre as votações pedidas no Discord, decide as vencidas e anuncia os
        resultados ainda não anunciados. Também cobre o bot ter ficado fora do ar. (Erro aqui vai pro log e o
        loop continua.)"""
        for guild, cd_servidor, _, cargo in self.configs():
            await self.membros_da_lista(guild, cd_servidor, cargo)
        await self.abrir_votacoes_de_fora()
        await self.decidir_vencidas(BO.presenca.agora().date())
        await self.anunciar_desfechos()

    # --- avisos agendados ---

    @tasks.loop(time=BO.presenca.ABERTURA)
    async def abrir_lista(self):
        hoje = BO.presenca.agora().date()
        if not BO.presenca.eh_dia_de_sessao(hoje):
            return
        fechamento = BO.presenca.FECHAMENTO.strftime('%Hh')
        for _, cd_servidor, canal, cargo in self.configs():
            frase = await BO.anuncios.frase(f'abertura:{cd_servidor}:{hoje}',
                                            lambda: BO.presenca_mensagens.frase_abertura(hoje))
            texto = f'📋 {cargo.mention} Lista de presença aberta! Marquem `{P}presente` (ou `{P}ausente`) até as {fechamento}.'
            await canal.send(com_frase(frase, texto), allowed_mentions=fluxer.AllowedMentions(roles=[cargo]))

    @tasks.loop(time=BO.presenca.LEMBRETE)
    async def lembrar_lista(self):
        hoje = BO.presenca.agora().date()
        if not BO.presenca.eh_dia_de_sessao(hoje):
            return
        fechamento = BO.presenca.FECHAMENTO.strftime('%Hh')
        for guild, cd_servidor, canal, cargo in self.configs():
            marcacoes = BO.presenca.get_marcacoes(cd_servidor, hoje)
            pendentes = [m for m in await self.membros_da_lista(guild, cd_servidor, cargo) if m.id not in marcacoes]
            if pendentes:
                nomes = [m.display_name for m in pendentes]
                frase = await BO.anuncios.frase(f'lembrete:{cd_servidor}:{hoje}',
                                                lambda: BO.presenca_mensagens.frase_lembrete(nomes))
                mencoes, ids = mencionar(pendentes)
                texto = f'⏰ {" ".join(mencoes)} a lista fecha às {fechamento}! `{P}presente` ou `{P}ausente`, senão é falta.'
                await canal.send(com_frase(frase, texto), allowed_mentions=fluxer.AllowedMentions(users=ids))

    @tasks.loop(time=BO.presenca.FECHAMENTO)
    async def fechar_lista(self):
        hoje = BO.presenca.agora().date()
        if not BO.presenca.eh_dia_de_sessao(hoje):
            return
        await self.decidir_vencidas(hoje)
        await self.anunciar_desfechos()
        for guild, cd_servidor, canal, cargo in self.configs():
            membros = await self.membros_da_lista(guild, cd_servidor, cargo)
            BO.presenca.registrar_faltas(cd_servidor, membros, hoje, PLATAFORMA)
            grupos = BO.presenca.agrupar_lista(membros, BO.presenca.get_marcacoes(cd_servidor, hoje), fechada=True)
            frase = await BO.anuncios.frase(f'fechamento:{cd_servidor}:{hoje}', lambda: BO.presenca_mensagens.frase_fechamento(
                [m.display_name for m in grupos['presentes']], [m.display_name for m, _ in grupos['ausentes']],
                [m.display_name for m in grupos['faltas']]))
            await canal.send(com_frase(frase, BO.presenca.texto_lista(grupos, hoje, fechada=True)))

    @tasks.loop(time=BO.presenca.PREMIACAO)
    async def premiar_faltas(self):
        await self.premiar_mes_anterior()

    async def premiar_mes_anterior(self):
        """Rei das faltas do mês anterior: premia (se nenhum bot premiou ainda) e anuncia aqui uma vez."""
        mes = BO.presenca.mes_anterior()
        for _, cd_servidor, canal, _ in self.configs():
            BO.presenca.premiar(cd_servidor, mes)
            resultado = BO.presenca.premiacao(cd_servidor, mes)
            chave = BO.presenca.chave_premiacao(cd_servidor, mes)
            if not resultado or not BO.anuncios.reivindicar('rei', chave, PLATAFORMA):
                continue
            maior, reis = resultado
            nomes = [nome for _, nome in reis]
            mencoes, ids = mencionar([BO.presenca.Membro(cd_user, nome) for cd_user, nome in reis])
            frase = await BO.anuncios.frase(f'rei:{chave}', lambda: BO.presenca_mensagens.frase_rei_das_faltas(
                nomes, maior, BO.presenca.nome_mes(mes)))
            texto = (f'🏆 Rei das faltas de {BO.presenca.nome_mes(mes)}: {", ".join(mencoes)} '
                     f'({maior} falta(s)). {"Ganharam" if len(reis) > 1 else "Ganhou"} uma mamada! 😈')
            await canal.send(com_frase(frase, texto), allowed_mentions=fluxer.AllowedMentions(users=ids))


async def setup(bot):
    await bot.add_cog(Presenca(bot))
