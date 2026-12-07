from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from BO.usuario import pool

"""
Lista de presença das sessões de jogo (segunda e quinta).

Fluxo de um dia de sessão (horários abaixo, fuso de São Paulo):
- ABERTURA:   o bot avisa no canal configurado, mencionando o cargo.
- LEMBRETE:   menciona quem do cargo ainda não marcou nada.
- FECHAMENTO: quem do cargo não marcou presença nem ausência leva uma falta.
`/presente` só vale entre a ABERTURA e o FECHAMENTO. `/ausente` também pode ser
marcado com antecedência para qualquer sessão futura (ver ler_data()).

Ausência passa por votação (BO/votacao.py; enquete no Discord, reações no Fluxer) e a
ausência fica `pendente` até ela acabar — quando todos os votantes (cargo, menos quem
pediu) votarem ou no FECHAMENTO da sessão. Quem não vota conta a favor: é reprovada
se metade ou mais dos votantes votar contra (empate reprova). Reprovada com a lista ainda aberta, a
marcação some (dá pra marcar presença); com a lista fechada, vira falta.

No dia 1 de cada mês (PREMIACAO), quem teve mais faltas no mês anterior
ganha uma mamada (empate: todos os empatados). Ausência avisada não conta.

Tabelas (PostgreSQL, criadas em migrations/0002_presenca.sql):
- `presenca_config`: canal e cargo da lista, por servidor (definidos com /presenca_config)
- `presencas`: um registro por usuário/servidor/dia, status presente | ausente | pendente | falta
  (`cd_canal_enquete`/`cd_enquete`: legado, a votação agora fica em `votacoes`)
- `presenca_premiacoes`: meses já premiados (evita premiar duas vezes)
Desde a 0004 (Fluxer): os ids continuam sendo os do Discord (o bot do Fluxer traduz pelo BO/depara.py), então
presença marcada em qualquer plataforma conta igual. `presenca_membros` guarda quem tem o cargo em cada
plataforma: lista, lembrete, faltas e votantes usam a união, e saem iguais nos dois bots. A votação da
ausência é compartilhada (BO/votacao.py) e o rei das faltas fica guardado para todos anunciarem.
"""

TZ = ZoneInfo('America/Sao_Paulo')
DIAS_SESSAO = (0, 3)  # segunda, quinta (datetime.weekday())
ABERTURA = time(20, 0, tzinfo=TZ)
LEMBRETE = time(21, 0, tzinfo=TZ)
FECHAMENTO = time(23, 0, tzinfo=TZ)
PREMIACAO = time(0, 5, tzinfo=TZ)
DIAS_MAX_ANTECEDENCIA = 32  # limite da enquete do Discord, vale para todas as plataformas

DIAS_SEMANA = ['seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom']
APELIDOS_DIA = {'seg': 0, 'segunda': 0, 'qui': 3, 'quinta': 3}
MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho',
         'agosto', 'setembro', 'outubro', 'novembro', 'dezembro']


def agora():
    return datetime.now(TZ)


def eh_dia_de_sessao(dia: date) -> bool:
    return dia.weekday() in DIAS_SESSAO


def lista_aberta() -> bool:
    """Hoje é dia de sessão e ainda não passou do fechamento."""
    momento = agora()
    return eh_dia_de_sessao(momento.date()) and momento.time() < FECHAMENTO.replace(tzinfo=None)


def presenca_liberada() -> bool:
    """Lista aberta e já passou da abertura: horário em que dá pra marcar /presente."""
    return lista_aberta() and agora().time() >= ABERTURA.replace(tzinfo=None)


def fechamento_em(dia: date) -> datetime:
    return datetime.combine(dia, FECHAMENTO.replace(tzinfo=None), tzinfo=TZ)


def proxima_sessao(dia: date) -> date:
    """Próximo dia de sessão a partir de `dia` (inclusive)."""
    while not eh_dia_de_sessao(dia):
        dia += timedelta(days=1)
    return dia


def sessao_alvo() -> date:
    """Sessão de hoje se a lista ainda está aberta; senão, a próxima."""
    hoje = agora().date()
    return hoje if lista_aberta() else proxima_sessao(hoje + timedelta(days=1))


def ler_data(texto: str, hoje: date):
    """Lê `seg`/`segunda`/`qui`/`quinta` (a próxima ocorrência) ou `DD/MM[/AAAA]`.
    Sem ano, assume a próxima vez que a data acontece. Devolve None se não for uma data."""
    texto = texto.lower()
    if texto in APELIDOS_DIA:
        dia = hoje + timedelta(days=(APELIDOS_DIA[texto] - hoje.weekday()) % 7)
        if dia == hoje and not lista_aberta():
            dia += timedelta(days=7)
        return dia
    try:
        partes = [int(p) for p in texto.split('/')]
        if len(partes) == 3:
            return date(partes[2], partes[1], partes[0])
        if len(partes) == 2:
            dia = date(hoje.year, partes[1], partes[0])
            return dia if dia >= hoje else dia.replace(year=hoje.year + 1)
    except ValueError:
        pass
    return None


def formatar_dia(dia: date) -> str:
    return f'{DIAS_SEMANA[dia.weekday()]} {dia.strftime("%d/%m")}'


def nome_mes(mes: date) -> str:
    return f'{MESES[mes.month - 1]}/{mes.year}'


def ler_mes(texto: str):
    """Lê `MM/AAAA` e devolve o dia 1 do mês, ou None se não for um mês."""
    try:
        numero, ano = texto.split('/')
        return date(int(ano), int(numero), 1)
    except ValueError:
        return None


def mes_anterior() -> date:
    return (agora().date().replace(day=1) - timedelta(days=1)).replace(day=1)


def dia_da_lista() -> date:
    """Dia mostrado pela lista: hoje em dia de sessão (mesmo fechada); senão, a próxima sessão."""
    hoje = agora().date()
    return hoje if eh_dia_de_sessao(hoje) else proxima_sessao(hoje)


def erro_presente():
    """Motivo de não dar para marcar presença agora (texto para quem chamou), ou None se dá."""
    hoje = agora().date()
    if not lista_aberta():
        proxima = proxima_sessao(hoje + timedelta(days=1))
        if eh_dia_de_sessao(hoje):
            return f'A lista de hoje já fechou. Próxima sessão: {proxima.strftime("%d/%m")}.'
        return f'Hoje não tem sessão. Próxima: {proxima.strftime("%d/%m")}.'
    if not presenca_liberada():
        return f'A lista de hoje só abre às {ABERTURA.strftime("%Hh")}.'
    return None


def dia_da_ausencia(quando):
    """Sessão de uma ausência a partir do `quando` digitado (None = próxima sessão).
    Devolve (dia, None) ou (None, motivo do erro)."""
    if quando is None:
        return sessao_alvo(), None
    hoje = agora().date()
    dia = ler_data(quando.strip(), hoje)
    if dia is None:
        return None, f'Não entendi a data `{quando}`. Use `seg`, `qui` ou `DD/MM`.'
    if not eh_dia_de_sessao(dia):
        return None, f'{formatar_dia(dia)} não tem sessão (só segunda e quinta).'
    if dia < hoje or (dia == hoje and not lista_aberta()):
        return None, f'A lista de {formatar_dia(dia)} já fechou.'
    if fechamento_em(dia) - agora() > timedelta(days=DIAS_MAX_ANTECEDENCIA):
        return None, f'Dá pra avisar com no máximo {DIAS_MAX_ANTECEDENCIA} dias de antecedência.'
    return dia, None


def ausencia_aprovada(contra: int, qtd_votantes: int) -> bool:
    """Quem não votou conta a favor; empate reprova. Sem ninguém para votar, aprova."""
    return qtd_votantes == 0 or contra * 2 < qtd_votantes


def texto_resultado(mencao, dia: date, contra, qtd_votaram, qtd_votantes, aprovada, lista_fechada,
                    cmd_presente='/presente'):
    """Texto fixo do resultado da votação de uma ausência. `mencao` já vem no formato da plataforma."""
    quando = formatar_dia(dia)
    placar = f'{contra} de {qtd_votantes} contra, {qtd_votaram} votaram'
    if aprovada:
        return f'✅ Ausência de {mencao} em {quando} **aprovada** ({placar}).'
    if lista_fechada:
        return f'❌ Ausência de {mencao} em {quando} **reprovada** ({placar}). Ficou com falta.'
    return (f'❌ Ausência de {mencao} em {quando} **reprovada** ({placar}). '
            f'Marque `{cmd_presente}` entre {ABERTURA.strftime("%Hh")} e {FECHAMENTO.strftime("%Hh")} '
            f'do dia, senão é falta.')


def agrupar_lista(membros, marcacoes, fechada=False):
    """Separa os membros do cargo (objetos com `id` e `display_name`) por situação no dia:
    presentes, ausentes, votacao, faltas, pendentes. Ausentes e votacao vêm como (membro, motivo)."""
    grupos = {'presentes': [], 'ausentes': [], 'votacao': [], 'faltas': [], 'pendentes': []}
    for membro in membros:
        status, motivo = marcacoes.get(membro.id, (None, None))
        if status == 'presente':
            grupos['presentes'].append(membro)
        elif status == 'ausente':
            grupos['ausentes'].append((membro, motivo))
        elif status == 'pendente':
            grupos['votacao'].append((membro, motivo))
        elif status == 'falta' or fechada:
            grupos['faltas'].append(membro)
        else:
            grupos['pendentes'].append(membro)
    return grupos


def texto_lista(grupos, dia: date, fechada=False):
    presentes = [m.display_name for m in grupos['presentes']]
    ausentes = [f'{m.display_name} ({motivo})' if motivo else m.display_name for m, motivo in grupos['ausentes']]
    votacao = [f'{m.display_name} ({motivo})' for m, motivo in grupos['votacao']]
    faltas = [m.display_name for m in grupos['faltas']]
    pendentes = [m.display_name for m in grupos['pendentes']]

    linhas = [f'📋 **Lista de presença — {formatar_dia(dia)}**']
    linhas.append(f'✅ Presentes ({len(presentes)}): {", ".join(presentes) or "—"}')
    linhas.append(f'🙋 Ausentes ({len(ausentes)}): {", ".join(ausentes) or "—"}')
    if votacao:
        linhas.append(f'🗳️ Ausência em votação ({len(votacao)}): {", ".join(votacao)}')
    if fechada or faltas:
        linhas.append(f'❌ Faltas ({len(faltas)}): {", ".join(faltas) or "—"}')
    if not fechada:
        linhas.append(f'⏳ Não marcaram ({len(pendentes)}): {", ".join(pendentes) or "—"}')
    return '\n'.join(linhas)


# --- config ---

def set_config(cd_servidor, cd_canal, cd_cargo):
    with pool.connection() as conn:
        conn.execute(
            """
            INSERT INTO presenca_config (cd_servidor, cd_canal, cd_cargo)
            VALUES (%s, %s, %s)
            ON CONFLICT (cd_servidor)
            DO UPDATE SET cd_canal = EXCLUDED.cd_canal, cd_cargo = EXCLUDED.cd_cargo
            """,
            (str(cd_servidor), str(cd_canal), str(cd_cargo)),
        )


def get_config(cd_servidor):
    """Devolve (cd_canal, cd_cargo) como int, ou None se o servidor não configurou."""
    with pool.connection() as conn:
        row = conn.execute(
            'SELECT cd_canal, cd_cargo FROM presenca_config WHERE cd_servidor = %s',
            (str(cd_servidor),),
        ).fetchone()
    return (int(row[0]), int(row[1])) if row else None


def get_configs():
    """Todos os servidores configurados: lista de (cd_servidor, cd_canal, cd_cargo) como int."""
    with pool.connection() as conn:
        rows = conn.execute('SELECT cd_servidor, cd_canal, cd_cargo FROM presenca_config').fetchall()
    return [(int(s), int(c), int(r)) for s, c, r in rows]


# --- marcação ---

def marcar(cd_servidor, user, dia: date, status, motivo=None, plataforma='discord', conn=None):
    """Marca presente/ausente/pendente no dia. Sobrescreve a marcação anterior do mesmo dia.
    `cd_servidor` e `user.id` são ids do Discord (outra plataforma traduz antes, ver BO/depara.py);
    `plataforma` diz onde foi marcado. A votação de uma ausência fica em BO/votacao.py."""
    if conn is None:
        with pool.connection() as conn:
            return marcar(cd_servidor, user, dia, status, motivo, plataforma, conn)
    conn.execute(
        """
        INSERT INTO presencas (cd_servidor, cd_user, nome, data, status, motivo, plataforma)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (cd_servidor, cd_user, data)
        DO UPDATE SET nome = EXCLUDED.nome, status = EXCLUDED.status, motivo = EXCLUDED.motivo,
                      cd_canal_enquete = NULL, cd_enquete = NULL,
                      plataforma = EXCLUDED.plataforma, marcado_em = now()
        """,
        (str(cd_servidor), str(user.id), user.display_name, dia, status, motivo, plataforma),
    )


def get_marcacao(cd_servidor, cd_user, dia: date):
    """Marcação de um usuário no dia: dict com status, motivo, plataforma; ou None."""
    with pool.connection() as conn:
        row = conn.execute(
            """
            SELECT status, motivo, plataforma FROM presencas
            WHERE cd_servidor = %s AND cd_user = %s AND data = %s
            """,
            (str(cd_servidor), str(cd_user), dia),
        ).fetchone()
    if not row:
        return None
    return {'status': row[0], 'motivo': row[1], 'plataforma': row[2]}


# --- membros da lista (união das plataformas) ---

class Membro:
    """Pessoa da lista: id do Discord e nome (o do Discord quando ela está lá)."""
    __slots__ = ('id', 'display_name')

    def __init__(self, id_, display_name):
        self.id, self.display_name = id_, display_name

    def __eq__(self, outro):
        return isinstance(outro, Membro) and (self.id, self.display_name) == (outro.id, outro.display_name)

    def __repr__(self):
        return f'Membro({self.id}, {self.display_name!r})'


def atualizar_membros(cd_servidor, plataforma, membros):
    """Deixa quem está no cargo da lista nesta plataforma igual a `membros` (objetos com `id` do Discord e
    `display_name`). Os bots chamam a cada minuto: só grava o que mudou."""
    novos = {str(membro.id): membro.display_name for membro in membros}
    with pool.connection() as conn, conn.transaction():
        atuais = dict(conn.execute(
            'SELECT cd_user, nome FROM presenca_membros WHERE cd_servidor = %s AND plataforma = %s FOR UPDATE',
            (str(cd_servidor), plataforma),
        ).fetchall())
        saiu = [cd_user for cd_user in atuais if cd_user not in novos]
        if saiu:
            conn.execute(
                'DELETE FROM presenca_membros WHERE cd_servidor = %s AND plataforma = %s AND cd_user = ANY(%s)',
                (str(cd_servidor), plataforma, saiu),
            )
        for cd_user, nome in novos.items():
            if atuais.get(cd_user) != nome:
                conn.execute(
                    """
                    INSERT INTO presenca_membros (cd_servidor, plataforma, cd_user, nome) VALUES (%s, %s, %s, %s)
                    ON CONFLICT (cd_servidor, plataforma, cd_user)
                    DO UPDATE SET nome = EXCLUDED.nome, atualizado_em = now()
                    """,
                    (str(cd_servidor), plataforma, cd_user, nome),
                )


def membros_da_lista(cd_servidor, conn=None):
    """[Membro] de quem está no cargo em qualquer plataforma, em ordem de nome. É a mesma lista para todos
    os bots: lista, lembrete, faltas e votantes saem iguais nas plataformas."""
    if conn is None:
        with pool.connection() as conn:
            return membros_da_lista(cd_servidor, conn)
    rows = conn.execute(
        """
        SELECT DISTINCT ON (cd_user) cd_user, nome FROM presenca_membros
        WHERE cd_servidor = %s ORDER BY cd_user, (plataforma = 'discord') DESC, atualizado_em DESC
        """,
        (str(cd_servidor),),
    ).fetchall()
    return sorted((Membro(int(cd_user), nome) for cd_user, nome in rows), key=lambda m: m.display_name.lower())


def get_marcacoes(cd_servidor, dia: date):
    """{cd_user (int): (status, motivo)} do dia."""
    with pool.connection() as conn:
        rows = conn.execute(
            'SELECT cd_user, status, motivo FROM presencas WHERE cd_servidor = %s AND data = %s',
            (str(cd_servidor), dia),
        ).fetchall()
    return {int(cd_user): (status, motivo) for cd_user, status, motivo in rows}


def registrar_faltas(cd_servidor, membros, dia: date, plataforma='discord'):
    """Dá falta a quem não marcou nada no dia. Idempotente (os dois bots podem chamar: quem marcou em
    qualquer plataforma já tem linha e não leva falta). Devolve quem levou falta agora."""
    faltosos = []
    with pool.connection() as conn:
        for membro in membros:
            row = conn.execute(
                """
                INSERT INTO presencas (cd_servidor, cd_user, nome, data, status, plataforma)
                VALUES (%s, %s, %s, %s, 'falta', %s)
                ON CONFLICT (cd_servidor, cd_user, data) DO NOTHING
                RETURNING id
                """,
                (str(cd_servidor), str(membro.id), membro.display_name, dia, plataforma),
            ).fetchone()
            if row:
                faltosos.append(membro)
    return faltosos


# --- relatórios ---

def get_faltas_mes(cd_servidor, mes: date):
    """[(cd_user, nome, faltas, ausencias)] do mês, mais faltas primeiro. Só quem tem alguma."""
    inicio = mes.replace(day=1)
    fim = (inicio + timedelta(days=32)).replace(day=1)
    with pool.connection() as conn:
        rows = conn.execute(
            """
            SELECT cd_user,
                   (array_agg(nome ORDER BY data DESC))[1] AS nome,
                   count(*) FILTER (WHERE status = 'falta')   AS faltas,
                   count(*) FILTER (WHERE status = 'ausente') AS ausencias
            FROM presencas
            WHERE cd_servidor = %s AND data >= %s AND data < %s
            GROUP BY cd_user
            HAVING count(*) FILTER (WHERE status IN ('falta', 'ausente')) > 0
            ORDER BY faltas DESC, ausencias DESC, nome
            """,
            (str(cd_servidor), inicio, fim),
        ).fetchall()
    return [(int(cd_user), nome, faltas, ausencias) for cd_user, nome, faltas, ausencias in rows]


def texto_faltas(cd_servidor, mes: date):
    linhas = [f'📋 **Faltas de {nome_mes(mes)}**']
    for posicao, (_, nome, qtd_faltas, qtd_ausencias) in enumerate(get_faltas_mes(cd_servidor, mes), 1):
        linhas.append(f'{posicao}. {nome} — {qtd_faltas} falta(s), {qtd_ausencias} ausência(s)')
    if len(linhas) == 1:
        linhas.append('Ninguém faltou nem se ausentou. 👏')
    return '\n'.join(linhas)


def premiar(cd_servidor, mes: date):
    """Rei das faltas do mês: quem mais faltou (empate: todos) ganha uma mamada. Feito uma vez só, por qualquer
    bot; o resultado fica guardado para cada plataforma anunciar (ver premiacao()). Idempotente."""
    if ja_premiado(cd_servidor, mes):
        return
    ranking = get_faltas_mes(cd_servidor, mes)
    maior = max((qtd_faltas for _, _, qtd_faltas, _ in ranking), default=0)
    reis = [[str(cd_user), nome] for cd_user, nome, qtd_faltas, _ in ranking if maior and qtd_faltas == maior]
    with pool.connection() as conn, conn.transaction():
        row = conn.execute(
            """
            INSERT INTO presenca_premiacoes (cd_servidor, mes, faltas, ganhadores) VALUES (%s, %s, %s, %s)
            ON CONFLICT DO NOTHING RETURNING 1
            """,
            (str(cd_servidor), mes.replace(day=1), maior, Jsonb(reis)),
        ).fetchone()
        if row is None:
            return  # outro bot premiou ao mesmo tempo
        for cd_user, nome in reis:
            conn.execute(
                """
                INSERT INTO usuarios (cd_servidor, cd_user, nome, qtd_mamadas) VALUES (%s, %s, %s, 1)
                ON CONFLICT (cd_servidor, cd_user) DO UPDATE SET qtd_mamadas = usuarios.qtd_mamadas + 1
                """,
                (str(cd_servidor), cd_user, nome),
            )


def premiacao(cd_servidor, mes: date):
    """(faltas, [(cd_user, nome)]) do rei das faltas do mês; None se não premiado ou ninguém faltou."""
    with pool.connection() as conn:
        row = conn.execute(
            'SELECT faltas, ganhadores FROM presenca_premiacoes WHERE cd_servidor = %s AND mes = %s',
            (str(cd_servidor), mes.replace(day=1)),
        ).fetchone()
    if not row or not row[0] or not row[1]:
        return None
    return row[0], [(int(cd_user), nome) for cd_user, nome in row[1]]


def chave_premiacao(cd_servidor, mes: date):
    return f'{cd_servidor}:{mes.replace(day=1).isoformat()}'


def ja_premiado(cd_servidor, mes: date) -> bool:
    with pool.connection() as conn:
        row = conn.execute(
            'SELECT 1 FROM presenca_premiacoes WHERE cd_servidor = %s AND mes = %s',
            (str(cd_servidor), mes.replace(day=1)),
        ).fetchone()
    return row is not None
