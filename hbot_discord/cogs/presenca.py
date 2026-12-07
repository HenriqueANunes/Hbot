import math
import traceback
from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands, tasks

import BO.anuncios
import BO.presenca
import BO.presenca_mensagens
import BO.votacao
from BO.texto import com_frase

"""
Lista de presença no Discord: slash commands, avisos agendados e a votação das ausências por enquete nativa.
Regras, horários e banco em BO/presenca.py; a votação é compartilhada com o Fluxer (BO/votacao.py): votos das
duas plataformas somam (um por pessoa), e o resultado sai igual nas duas.
"""

PLATAFORMA = 'discord'
VOTO_APROVA = 'Aprovo'
VOTO_REPROVA = 'Não aprovo'
VOTOS = {VOTO_APROVA: BO.votacao.APROVA, VOTO_REPROVA: BO.votacao.REPROVA}


def get_cargo_presenca(guild):
    """(canal, cargo) configurados no servidor, ou None se faltar config ou o canal/cargo sumiu."""
    if guild is None:
        return None
    config = BO.presenca.get_config(guild.id)
    if not config:
        return None
    canal, cargo = guild.get_channel(config[0]), guild.get_role(config[1])
    return (canal, cargo) if canal and cargo else None


def membros_do_cargo(cargo):
    return sorted((m for m in cargo.members if not m.bot), key=lambda m: m.display_name.lower())


def membros_da_lista(guild, cargo):
    """Atualiza quem tem o cargo aqui e devolve a lista unida das plataformas ([BO.presenca.Membro])."""
    BO.presenca.atualizar_membros(guild.id, PLATAFORMA, membros_do_cargo(cargo))
    return BO.presenca.membros_da_lista(guild.id)


def mencionar(guild, membros):
    """([menção ou nome], membros do Discord) — menciona quem está no servidor; quem só está no Fluxer vai pelo nome."""
    partes, mencionados = [], []
    for membro in membros:
        no_discord = guild.get_member(membro.id)
        if no_discord:
            partes.append(no_discord.mention)
            mencionados.append(no_discord)
        else:
            partes.append(membro.display_name)
    return partes, mencionados


def texto_lista(guild, cargo, dia, fechada=False):
    grupos = BO.presenca.agrupar_lista(membros_da_lista(guild, cargo), BO.presenca.get_marcacoes(guild.id, dia), fechada)
    return BO.presenca.texto_lista(grupos, dia, fechada)


async def checar_cargo(interaction):
    """Valida se quem chamou está na lista. Devolve True ou responde o motivo (só pra ele) e devolve False."""
    config = get_cargo_presenca(interaction.guild)
    if not config:
        await interaction.response.send_message('A lista de presença não está configurada. Use `/presenca_config`.',
                                                ephemeral=True)
        return False
    _, cargo = config
    if cargo not in interaction.user.roles:
        await interaction.response.send_message(f'Você não está na lista (cargo **{cargo.name}**).', ephemeral=True)
        return False
    return True


async def buscar_enquete(guild, cd_canal, cd_enquete):
    canal = guild.get_channel(cd_canal)
    if not canal:
        return None
    try:
        return await canal.fetch_message(cd_enquete)
    except discord.HTTPException:
        return None


async def encerrar_enquete(guild, cd_canal, cd_enquete):
    mensagem = await buscar_enquete(guild, cd_canal, cd_enquete)
    if mensagem and mensagem.poll and not mensagem.poll.is_finalized():
        try:
            await mensagem.end_poll()
        except discord.HTTPException:
            pass  # já encerrada (ex.: venceu o prazo ao mesmo tempo)
    return mensagem


def nova_enquete(votacao):
    """Enquete do Discord que dura até o fechamento da sessão (horas inteiras, mín. 1h)."""
    horas = math.ceil((BO.presenca.fechamento_em(votacao['data']) - BO.presenca.agora()).total_seconds() / 3600)
    quando = BO.presenca.formatar_dia(votacao['data'])
    enquete = discord.Poll(question=f'{votacao["nome"]} vai faltar {quando}: "{votacao["motivo"]}". Aprovam?'[:300],
                           duration=timedelta(hours=max(horas, 1)))
    enquete.add_answer(text=VOTO_APROVA, emoji='✅')
    enquete.add_answer(text=VOTO_REPROVA, emoji='❌')
    return enquete


class Presenca(commands.Cog):
    """Lista de presença das sessões de segunda e quinta."""

    def __init__(self, bot):
        self.bot = bot

    def configs_presenca(self):
        """[(guild, canal, cargo)] dos servidores com a lista configurada."""
        resultado = []
        for cd_servidor, cd_canal, cd_cargo in BO.presenca.get_configs():
            guild = self.bot.get_guild(cd_servidor)
            canal = guild and guild.get_channel(cd_canal)
            cargo = guild and guild.get_role(cd_cargo)
            if canal and cargo:
                resultado.append((guild, canal, cargo))
        return resultado

    def _loops(self):
        return (self.abrir_lista, self.lembrar_lista, self.fechar_lista, self.premiar_faltas,
                self.sincronizar_votacoes)

    @commands.Cog.listener()
    async def on_ready(self):
        # on_ready pode disparar de novo em reconexões: só inicia os loops uma vez
        for loop in self._loops():
            if not loop.is_running():
                loop.start()
        await self.recuperar_presenca()

    async def cog_unload(self):
        for loop in self._loops():
            loop.cancel()

    # --- comandos ---

    @app_commands.command(name="presente", description="Marca presença na sessão de hoje.")
    @app_commands.guild_only()
    async def presente(self, interaction: discord.Interaction):
        if not await checar_cargo(interaction):
            return
        erro = BO.presenca.erro_presente()
        if erro:
            await interaction.response.send_message(erro, ephemeral=True)
            return
        hoje = BO.presenca.agora().date()
        cancelada = BO.votacao.cancelar(interaction.guild_id, interaction.user.id, hoje)
        BO.presenca.marcar(interaction.guild_id, interaction.user, hoje, 'presente', plataforma=PLATAFORMA)
        if cancelada:
            await interaction.response.send_message(BO.votacao.texto_desfecho(cancelada, None, None))
            await self.anunciar_desfecho(cancelada, avisar=False)  # já avisou aqui: só encerra a enquete
        else:
            await interaction.response.send_message(f'✅ {interaction.user.display_name} vai hoje!')

    @app_commands.command(name="ausente", description="Avisa que não vai à sessão. Abre uma votação para o cargo.")
    @app_commands.describe(motivo="Por que não vai (a galera vota em cima disso)",
                           quando="Sessão: seg, qui ou DD/MM. Sem preencher, vale a próxima sessão")
    @app_commands.guild_only()
    async def ausente(self, interaction: discord.Interaction, motivo: app_commands.Range[str, 1, 200],
                      quando: str = None):
        if not await checar_cargo(interaction):
            return
        dia, erro = BO.presenca.dia_da_ausencia(quando)
        if erro:
            await interaction.response.send_message(erro, ephemeral=True)
            return

        quando = BO.presenca.formatar_dia(dia)
        anterior = BO.presenca.get_marcacao(interaction.guild_id, interaction.user.id, dia)
        if anterior and anterior['status'] in ('ausente', 'pendente'):
            situacao = 'em votação' if anterior['status'] == 'pendente' else 'aprovada'
            await interaction.response.send_message(f'Você já tem uma ausência {situacao} para {quando}.',
                                                    ephemeral=True)
            return

        canal, cargo = get_cargo_presenca(interaction.guild)
        votantes = [m for m in membros_da_lista(interaction.guild, cargo) if m.id != interaction.user.id]
        if not votantes:  # ninguém pra votar
            BO.presenca.marcar(interaction.guild_id, interaction.user, dia, 'ausente', motivo, plataforma=PLATAFORMA)
            await interaction.response.send_message(
                f'🙋 Ausência marcada para {quando} (ninguém mais no cargo pra votar).')
            return

        # A frase do Claude leva uns segundos: segura a resposta (o Discord exige uma em até 3 s)
        await interaction.response.defer()
        votacao = {'nome': interaction.user.display_name, 'data': dia, 'motivo': motivo}
        frase = await BO.presenca_mensagens.frase_votacao(interaction.user.display_name, motivo)
        texto = BO.votacao.texto_votacao(cargo.mention, votacao, 'Votem na enquete')
        try:
            mensagem = await canal.send(com_frase(frase, texto), poll=nova_enquete(votacao),
                                        allowed_mentions=discord.AllowedMentions(everyone=False, users=False,
                                                                                 roles=[cargo]))
        except discord.HTTPException as erro:
            print(f'[Hbot] Erro ao criar enquete de ausência: {erro}')
            await interaction.followup.send(
                'Não consegui abrir a votação (o bot precisa da permissão de enviar enquetes no canal).')
            return

        BO.votacao.abrir(interaction.guild_id, interaction.user, dia, motivo, PLATAFORMA, canal.id, mensagem.id, frase)
        await interaction.followup.send(f'🗳️ {interaction.user.display_name} não vai {quando} ("{motivo}"). '
                                        f'Votação aberta: {mensagem.jump_url}',
                                        allowed_mentions=discord.AllowedMentions.none())

    @ausente.autocomplete('quando')
    async def ausente_quando(self, interaction: discord.Interaction, atual: str):
        """Sugere as próximas sessões (com a lista ainda aberta), filtrando pelo que já foi digitado."""
        dia = BO.presenca.sessao_alvo()
        opcoes = []
        while len(opcoes) < 8:
            nome = BO.presenca.formatar_dia(dia)
            if atual.lower() in nome:
                opcoes.append(app_commands.Choice(name=nome, value=dia.strftime('%d/%m/%Y')))
            dia = BO.presenca.proxima_sessao(dia + timedelta(days=1))
            if (dia - BO.presenca.agora().date()).days > BO.presenca.DIAS_MAX_ANTECEDENCIA:
                break
        return opcoes

    @app_commands.command(name="lista", description="Quem já marcou presença/ausência na sessão de hoje (ou na próxima).")
    @app_commands.guild_only()
    async def lista(self, interaction: discord.Interaction):
        config = get_cargo_presenca(interaction.guild)
        if not config:
            await interaction.response.send_message('A lista de presença não está configurada. Use `/presenca_config`.',
                                                    ephemeral=True)
            return
        # Em dia de sessão mostra a de hoje (mesmo fechada); senão, a próxima, com as ausências já avisadas
        dia = BO.presenca.dia_da_lista()
        fechada = dia == BO.presenca.agora().date() and not BO.presenca.lista_aberta()
        await interaction.response.send_message(texto_lista(interaction.guild, config[1], dia, fechada),
                                                allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="faltas", description="Faltas e ausências do mês.")
    @app_commands.describe(mes="Mês no formato MM/AAAA (padrão: mês atual)")
    @app_commands.guild_only()
    async def faltas(self, interaction: discord.Interaction, mes: str = None):
        if mes:
            mes = BO.presenca.ler_mes(mes)
            if mes is None:
                await interaction.response.send_message('Use o mês no formato `MM/AAAA`. Ex.: `10/2026`.',
                                                        ephemeral=True)
                return
        else:
            mes = BO.presenca.agora().date().replace(day=1)
        await interaction.response.send_message(BO.presenca.texto_faltas(interaction.guild_id, mes),
                                                allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="presenca_config", description="Define o canal dos avisos e o cargo da lista de presença.")
    @app_commands.describe(canal="Canal dos avisos e das votações", cargo="Cargo de quem precisa marcar presença")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def presenca_config(self, interaction: discord.Interaction, canal: discord.TextChannel,
                              cargo: discord.Role):
        BO.presenca.set_config(interaction.guild_id, canal.id, cargo.id)
        await interaction.response.send_message(f'Feito! Avisos em {canal.mention}, lista do cargo **{cargo.name}**.',
                                                allowed_mentions=discord.AllowedMentions.none())

    # --- votação das ausências (compartilhada, ver BO/votacao.py) ---

    async def sincronizar(self, votacao):
        """Copia para o banco os votos da enquete daqui e decide a votação se todos já votaram."""
        guild = self.bot.get_guild(votacao['cd_servidor'])
        ids = BO.votacao.mensagem(votacao['id'], PLATAFORMA)
        mensagem = guild and ids and await buscar_enquete(guild, *ids)
        if mensagem and mensagem.poll:
            votos = {}
            for resposta in mensagem.poll.answers:
                async for usuario in resposta.voters():
                    if not usuario.bot and resposta.text in VOTOS:
                        votos[usuario.id] = VOTOS[resposta.text]
            BO.votacao.sincronizar_votos(votacao['id'], PLATAFORMA, votos)
        config = get_cargo_presenca(guild)
        if config:
            membros_da_lista(guild, config[1])  # votantes em dia
        if BO.votacao.todos_votaram(votacao) and BO.votacao.decidir(votacao['id']):
            await self.anunciar_desfechos()

    @commands.Cog.listener()
    async def on_raw_poll_vote_add(self, payload):
        votacao = BO.votacao.por_mensagem(PLATAFORMA, payload.message_id)
        if votacao:
            await self.sincronizar(votacao)

    @commands.Cog.listener()
    async def on_raw_poll_vote_remove(self, payload):
        votacao = BO.votacao.por_mensagem(PLATAFORMA, payload.message_id)
        if votacao:
            await self.sincronizar(votacao)

    async def abrir_votacoes_de_fora(self):
        """Abre aqui a enquete das votações pedidas em outra plataforma."""
        for votacao in BO.votacao.abertas_sem_mensagem(PLATAFORMA):
            guild = self.bot.get_guild(votacao['cd_servidor'])
            config = get_cargo_presenca(guild)
            if not config:
                continue
            canal, cargo = config
            frase = await BO.anuncios.frase(f'votacao:{votacao["id"]}', lambda: BO.presenca_mensagens.frase_votacao(
                votacao['nome'], votacao['motivo']))
            texto = BO.votacao.texto_votacao(cargo.mention, votacao, 'Votem na enquete')
            try:
                mensagem = await canal.send(com_frase(frase, texto), poll=nova_enquete(votacao),
                                            allowed_mentions=discord.AllowedMentions(everyone=False, users=False,
                                                                                     roles=[cargo]))
            except discord.HTTPException as erro:
                print(f'[Hbot] Erro ao abrir a enquete da votação {votacao["id"]}: {erro}')
                continue
            BO.votacao.registrar_mensagem(votacao['id'], PLATAFORMA, canal.id, mensagem.id)

    async def decidir_vencidas(self, ate):
        """Decide as votações cujo prazo (fechamento da sessão) já passou, de qualquer plataforma."""
        momento = BO.presenca.agora()
        for votacao in BO.votacao.abertas(ate=ate):
            if momento >= BO.presenca.fechamento_em(votacao['data']):
                await self.sincronizar(votacao)  # últimos votos daqui (decide se todos votaram)
                BO.votacao.decidir(votacao['id'])  # senão, decide pelo prazo (no-op se já decidida)

    async def anunciar_desfecho(self, votacao, avisar=True):
        """Encerra a enquete daqui e anuncia o resultado (o mesmo das outras plataformas). Uma vez por votação."""
        guild = self.bot.get_guild(votacao['cd_servidor'])
        config = get_cargo_presenca(guild)
        if BO.presenca.get_config(votacao['cd_servidor']) and not config:
            return  # servidor ainda não disponível: tenta de novo na próxima sincronização
        if not BO.anuncios.reivindicar('votacao', votacao['id'], PLATAFORMA):
            return
        ids = BO.votacao.mensagem(votacao['id'], PLATAFORMA)
        mensagem = guild and ids and await encerrar_enquete(guild, *ids)
        if not (avisar and config):
            return
        texto = BO.votacao.texto_desfecho(votacao, f'<@{votacao["cd_user"]}>', '/presente')
        frase = None
        if votacao['resultado'] != 'cancelada':
            frase = await BO.anuncios.frase(f'resultado:{votacao["id"]}', lambda: BO.presenca_mensagens.frase_resultado(
                votacao['nome'], votacao['motivo'], votacao['resultado'] == 'aprovada', votacao['lista_fechada']))
        canal = (mensagem and mensagem.channel) or config[0]
        await canal.send(com_frase(frase, texto), allowed_mentions=discord.AllowedMentions(
            everyone=False, roles=False, users=[discord.Object(votacao['cd_user'])]))

    async def anunciar_desfechos(self):
        for votacao in BO.votacao.decididas_sem_anuncio(PLATAFORMA):
            await self.anunciar_desfecho(votacao)

    @tasks.loop(minutes=1)
    async def sincronizar_votacoes(self):
        """Atualiza quem está no cargo daqui, abre as votações pedidas no Fluxer, decide as vencidas e anuncia os
        resultados ainda não anunciados. Também cobre o bot ter ficado fora do ar."""
        try:
            for guild, _, cargo in self.configs_presenca():
                BO.presenca.atualizar_membros(guild.id, PLATAFORMA, membros_do_cargo(cargo))
            await self.abrir_votacoes_de_fora()
            await self.decidir_vencidas(BO.presenca.agora().date())
            await self.anunciar_desfechos()
        except Exception:  # noqa: BLE001 - no discord.py um erro aqui pararia o loop de vez
            traceback.print_exc()

    # --- avisos agendados ---

    @tasks.loop(time=BO.presenca.ABERTURA)
    async def abrir_lista(self):
        hoje = BO.presenca.agora().date()
        if not BO.presenca.eh_dia_de_sessao(hoje):
            return
        fechamento = BO.presenca.FECHAMENTO.strftime('%Hh')
        for guild, canal, cargo in self.configs_presenca():
            frase = await BO.anuncios.frase(f'abertura:{guild.id}:{hoje}', lambda: BO.presenca_mensagens.frase_abertura(hoje))
            texto = (f'📋 {cargo.mention} Lista de presença aberta! '
                     f'Marquem `/presente` (ou `/ausente`) até as {fechamento}.')
            await canal.send(com_frase(frase, texto),
                             allowed_mentions=discord.AllowedMentions(everyone=False, users=False, roles=[cargo]))

    @tasks.loop(time=BO.presenca.LEMBRETE)
    async def lembrar_lista(self):
        hoje = BO.presenca.agora().date()
        if not BO.presenca.eh_dia_de_sessao(hoje):
            return
        fechamento = BO.presenca.FECHAMENTO.strftime('%Hh')
        for guild, canal, cargo in self.configs_presenca():
            marcacoes = BO.presenca.get_marcacoes(guild.id, hoje)
            pendentes = [m for m in membros_da_lista(guild, cargo) if m.id not in marcacoes]
            if pendentes:
                nomes = [m.display_name for m in pendentes]
                frase = await BO.anuncios.frase(f'lembrete:{guild.id}:{hoje}',
                                                lambda: BO.presenca_mensagens.frase_lembrete(nomes))
                mencoes, mencionados = mencionar(guild, pendentes)
                texto = f'⏰ {" ".join(mencoes)} a lista fecha às {fechamento}! `/presente` ou `/ausente`, senão é falta.'
                await canal.send(com_frase(frase, texto),
                                 allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=mencionados))

    @tasks.loop(time=BO.presenca.FECHAMENTO)
    async def fechar_lista(self):
        hoje = BO.presenca.agora().date()
        if not BO.presenca.eh_dia_de_sessao(hoje):
            return
        await self.decidir_vencidas(hoje)
        await self.anunciar_desfechos()
        for guild, canal, cargo in self.configs_presenca():
            membros = membros_da_lista(guild, cargo)
            BO.presenca.registrar_faltas(guild.id, membros, hoje, PLATAFORMA)
            grupos = BO.presenca.agrupar_lista(membros, BO.presenca.get_marcacoes(guild.id, hoje), fechada=True)
            frase = await BO.anuncios.frase(f'fechamento:{guild.id}:{hoje}', lambda: BO.presenca_mensagens.frase_fechamento(
                [m.display_name for m in grupos['presentes']], [m.display_name for m, _ in grupos['ausentes']],
                [m.display_name for m in grupos['faltas']]))
            await canal.send(com_frase(frase, BO.presenca.texto_lista(grupos, hoje, fechada=True)),
                             allowed_mentions=discord.AllowedMentions.none())

    @tasks.loop(time=BO.presenca.PREMIACAO)
    async def premiar_faltas(self):
        await self.premiar_mes_anterior()

    async def premiar_mes_anterior(self):
        """Quem mais faltou no mês anterior ganha uma mamada (empate: todos). A premiação é feita uma vez (por
        qualquer bot) e anunciada aqui uma vez."""
        mes = BO.presenca.mes_anterior()
        for guild, canal, _ in self.configs_presenca():
            BO.presenca.premiar(guild.id, mes)
            resultado = BO.presenca.premiacao(guild.id, mes)
            chave = BO.presenca.chave_premiacao(guild.id, mes)
            if not resultado or not BO.anuncios.reivindicar('rei', chave, PLATAFORMA):
                continue
            maior, reis = resultado
            nomes = [nome for _, nome in reis]
            mencoes, mencionados = mencionar(guild, [BO.presenca.Membro(cd_user, nome) for cd_user, nome in reis])
            frase = await BO.anuncios.frase(f'rei:{chave}', lambda: BO.presenca_mensagens.frase_rei_das_faltas(
                nomes, maior, BO.presenca.nome_mes(mes)))
            texto = (f'🏆 Rei das faltas de {BO.presenca.nome_mes(mes)}: {", ".join(mencoes)} '
                     f'({maior} falta(s)). {"Ganharam" if len(reis) > 1 else "Ganhou"} uma mamada! 😈')
            await canal.send(com_frase(frase, texto),
                             allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=mencionados))

    async def recuperar_presenca(self):
        """Recupera o que o bot perdeu se estava fora do ar no horário (ex.: deploy no horário do fechamento).
        Sincroniza as votações, fecha a lista de hoje em silêncio e faz a premiação do mês anterior."""
        await self.sincronizar_votacoes()
        hoje = BO.presenca.agora().date()
        if BO.presenca.eh_dia_de_sessao(hoje) and not BO.presenca.lista_aberta():
            for guild, _, cargo in self.configs_presenca():
                BO.presenca.registrar_faltas(guild.id, membros_da_lista(guild, cargo), hoje, PLATAFORMA)
        await self.premiar_mes_anterior()


async def setup(bot):
    await bot.add_cog(Presenca(bot))
