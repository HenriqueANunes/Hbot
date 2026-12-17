import math

from BO import presenca
from BO.usuario import pool

"""
Votação das ausências, compartilhada entre as plataformas (tabelas em migrations/0004_multiplataforma.sql).

- Uma votação por pedido de ausência (`votacoes`). Enquanto aberta, a presença do dia fica 'pendente'.
- Cada plataforma tem a sua mensagem da votação (`votacao_mensagens`): uma enquete nativa em cada uma.
  O bot de cada plataforma abre a sua para as votações pedidas em outra.
- Cada bot copia para `votacao_votos` os votos como estão na sua plataforma (`sincronizar_votos`). Por pessoa
  (id do Discord) vale o voto mais recente, em qualquer plataforma: quem votou nas duas conta uma vez.
- Votam os membros da lista (união das plataformas, ver presenca.membros_da_lista), menos quem pediu.
  Quem não vota conta a favor; empate reprova.
- Encerra quando todos os votantes votaram ou no fechamento da sessão. Qualquer bot pode decidir; a decisão
  é atômica (só a primeira vale) e os bots de todas as plataformas anunciam o mesmo resultado.
"""

APROVA = 'aprova'
REPROVA = 'reprova'

# Respostas da enquete (iguais nas plataformas): (texto, emoji, voto)
RESPOSTAS = (('Aprovo', '✅', APROVA), ('Não aprovo', '❌', REPROVA))
VOTO_DA_RESPOSTA = {texto: voto for texto, _, voto in RESPOSTAS}

_COLUNAS = ('id, cd_servidor, cd_user, nome, data, motivo, plataforma, resultado, lista_fechada, '
            'contra, votaram, votantes')


def _votacao(row):
    if row is None:
        return None
    (id_, cd_servidor, cd_user, nome, data, motivo, plataforma, resultado, lista_fechada,
     contra, votaram, votantes) = row
    return {'id': id_, 'cd_servidor': int(cd_servidor), 'cd_user': int(cd_user), 'nome': nome, 'data': data,
            'motivo': motivo, 'plataforma': plataforma, 'resultado': resultado, 'lista_fechada': lista_fechada,
            'contra': contra, 'votaram': votaram, 'votantes': votantes}


def abrir(cd_servidor, user, dia, motivo, plataforma, cd_canal, cd_mensagem, frase=None):
    """Abre a votação da ausência de `user` (id do Discord + display_name) com a mensagem já enviada na
    plataforma de origem, e marca a presença do dia como 'pendente'. A `frase` do Claude usada na mensagem fica
    guardada (chave `votacao:<id>`) para as outras plataformas abrirem a votação com a mesma. Devolve o id."""
    with pool.connection() as conn, conn.transaction():
        id_ = conn.execute(
            """
            INSERT INTO votacoes (cd_servidor, cd_user, nome, data, motivo, plataforma)
            VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
            """,
            (str(cd_servidor), str(user.id), user.display_name, dia, motivo, plataforma),
        ).fetchone()[0]
        conn.execute(
            'INSERT INTO votacao_mensagens (id_votacao, plataforma, cd_canal, cd_mensagem) VALUES (%s, %s, %s, %s)',
            (id_, plataforma, str(cd_canal), str(cd_mensagem)),
        )
        conn.execute('INSERT INTO frases (chave, frase) VALUES (%s, %s) ON CONFLICT DO NOTHING',
                     (f'votacao:{id_}', frase or ''))
        presenca.marcar(cd_servidor, user, dia, 'pendente', motivo, plataforma=plataforma, conn=conn)
    return id_


def registrar_mensagem(id_votacao, plataforma, cd_canal, cd_mensagem):
    """Guarda a mensagem da votação aberta nesta plataforma para uma votação pedida em outra."""
    with pool.connection() as conn:
        conn.execute(
            """
            INSERT INTO votacao_mensagens (id_votacao, plataforma, cd_canal, cd_mensagem) VALUES (%s, %s, %s, %s)
            ON CONFLICT (id_votacao, plataforma) DO NOTHING
            """,
            (id_votacao, plataforma, str(cd_canal), str(cd_mensagem)),
        )


def mensagem(id_votacao, plataforma):
    """(cd_canal, cd_mensagem) como int da votação nesta plataforma, ou None."""
    with pool.connection() as conn:
        row = conn.execute(
            'SELECT cd_canal, cd_mensagem FROM votacao_mensagens WHERE id_votacao = %s AND plataforma = %s',
            (id_votacao, plataforma),
        ).fetchone()
    return (int(row[0]), int(row[1])) if row else None


def por_mensagem(plataforma, cd_mensagem):
    """Votação ABERTA cuja mensagem nesta plataforma é `cd_mensagem`, ou None."""
    with pool.connection() as conn:
        row = conn.execute(
            f"""
            SELECT {', '.join('v.' + c.strip() for c in _COLUNAS.split(','))}
            FROM votacoes v JOIN votacao_mensagens m ON m.id_votacao = v.id
            WHERE m.plataforma = %s AND m.cd_mensagem = %s AND v.resultado IS NULL
            """,
            (plataforma, str(cd_mensagem)),
        ).fetchone()
    return _votacao(row)


def abertas(ate=None):
    """Votações abertas; com `ate`, só as de sessões até essa data (inclusive)."""
    with pool.connection() as conn:
        rows = conn.execute(
            f"""
            SELECT {_COLUNAS} FROM votacoes
            WHERE resultado IS NULL AND (%s::date IS NULL OR data <= %s::date)
            ORDER BY id
            """,
            (ate, ate),
        ).fetchall()
    return [_votacao(r) for r in rows]


def abertas_sem_mensagem(plataforma):
    """Votações abertas que ainda não têm mensagem nesta plataforma (pedidas em outra)."""
    with pool.connection() as conn:
        rows = conn.execute(
            f"""
            SELECT {_COLUNAS} FROM votacoes v
            WHERE resultado IS NULL
              AND NOT EXISTS (SELECT 1 FROM votacao_mensagens m WHERE m.id_votacao = v.id AND m.plataforma = %s)
            ORDER BY id
            """,
            (plataforma,),
        ).fetchall()
    return [_votacao(r) for r in rows]


ANUNCIO_ATRASADO = '12 hours'  # resultado decidido há mais tempo que isso não é mais anunciado (bot estava fora)


def decididas_sem_anuncio(plataforma):
    """Votações decididas cujo resultado ainda não foi anunciado nesta plataforma (mais antigas primeiro).
    As decididas há mais de ANUNCIO_ATRASADO são dadas como anunciadas em silêncio: um bot que fica fora do ar
    (ou entra no ar depois) não despeja resultados velhos."""
    with pool.connection() as conn:
        conn.execute(
            f"""
            INSERT INTO anuncios (tipo, chave, plataforma)
            SELECT 'votacao', id::text, %s FROM votacoes
            WHERE resultado IS NOT NULL AND decidida_em < now() - interval '{ANUNCIO_ATRASADO}'
            ON CONFLICT DO NOTHING
            """,
            (plataforma,),
        )
        rows = conn.execute(
            f"""
            SELECT {_COLUNAS} FROM votacoes v
            WHERE resultado IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM anuncios a
                              WHERE a.tipo = 'votacao' AND a.chave = v.id::text AND a.plataforma = %s)
            ORDER BY decidida_em, id
            """,
            (plataforma,),
        ).fetchall()
    return [_votacao(r) for r in rows]


# --- votos ---

def sincronizar_votos(id_votacao, plataforma, votos):
    """Deixa os votos da plataforma no banco iguais a `votos` ({cd_user do Discord: APROVA | REPROVA}).
    Voto novo ou trocado ganha a hora de agora (vira o mais recente da pessoa); voto retirado some."""
    votos = {str(cd_user): voto for cd_user, voto in votos.items()}
    with pool.connection() as conn, conn.transaction():
        atuais = dict(conn.execute(
            'SELECT cd_user, voto FROM votacao_votos WHERE id_votacao = %s AND plataforma = %s FOR UPDATE',
            (id_votacao, plataforma),
        ).fetchall())
        retirados = [cd_user for cd_user in atuais if cd_user not in votos]
        if retirados:
            conn.execute(
                'DELETE FROM votacao_votos WHERE id_votacao = %s AND plataforma = %s AND cd_user = ANY(%s)',
                (id_votacao, plataforma, retirados),
            )
        for cd_user, voto in votos.items():
            if atuais.get(cd_user) != voto:
                conn.execute(
                    """
                    INSERT INTO votacao_votos (id_votacao, cd_user, plataforma, voto) VALUES (%s, %s, %s, %s)
                    ON CONFLICT (id_votacao, cd_user, plataforma)
                    DO UPDATE SET voto = EXCLUDED.voto, votado_em = now()
                    """,
                    (id_votacao, cd_user, plataforma, voto),
                )


def votos_valendo(id_votacao, conn=None):
    """{cd_user (int): voto} — o voto mais recente de cada pessoa, somando as plataformas."""
    def ler(c):
        return c.execute(
            """
            SELECT DISTINCT ON (cd_user) cd_user, voto FROM votacao_votos
            WHERE id_votacao = %s ORDER BY cd_user, votado_em DESC
            """,
            (id_votacao,),
        ).fetchall()
    if conn is None:
        with pool.connection() as conn:
            rows = ler(conn)
    else:
        rows = ler(conn)
    return {int(cd_user): voto for cd_user, voto in rows}


def placar(votacao, conn=None):
    """(contra, votaram, votantes) com ids do Discord: só conta quem é da lista (união das plataformas),
    menos quem pediu."""
    votantes = {m.id for m in presenca.membros_da_lista(votacao['cd_servidor'], conn=conn)} - {votacao['cd_user']}
    votos = {cd_user: voto for cd_user, voto in votos_valendo(votacao['id'], conn).items() if cd_user in votantes}
    contra = sum(voto == REPROVA for voto in votos.values())
    return contra, set(votos), votantes


def todos_votaram(votacao) -> bool:
    _, votaram, votantes = placar(votacao)
    return votantes <= votaram


def decidir(id_votacao):
    """Apura e aplica o resultado (aprovada → ausente; reprovada → falta se a lista fechou, senão a marcação
    some). Atômico: se outro bot já decidiu (ou cancelou), devolve None; senão, a votação decidida."""
    with pool.connection() as conn, conn.transaction():
        votacao = _votacao(conn.execute(
            f'SELECT {_COLUNAS} FROM votacoes WHERE id = %s AND resultado IS NULL FOR UPDATE', (id_votacao,),
        ).fetchone())
        if votacao is None:
            return None
        contra, votaram, votantes = placar(votacao, conn)
        aprovada = presenca.ausencia_aprovada(contra, len(votantes))
        lista_fechada = presenca.agora() >= presenca.fechamento_em(votacao['data'])
        row = conn.execute(
            f"""
            UPDATE votacoes SET resultado = %s, lista_fechada = %s, contra = %s, votaram = %s, votantes = %s,
                                decidida_em = now()
            WHERE id = %s RETURNING {_COLUNAS}
            """,
            ('aprovada' if aprovada else 'reprovada', lista_fechada, contra, len(votaram), len(votantes), id_votacao),
        ).fetchone()
        chave = (str(votacao['cd_servidor']), str(votacao['cd_user']), votacao['data'])
        if aprovada or lista_fechada:
            conn.execute(
                """
                UPDATE presencas SET status = %s
                WHERE cd_servidor = %s AND cd_user = %s AND data = %s AND status = 'pendente'
                """,
                ('ausente' if aprovada else 'falta', *chave),
            )
        else:
            conn.execute(
                "DELETE FROM presencas WHERE cd_servidor = %s AND cd_user = %s AND data = %s AND status = 'pendente'",
                chave,
            )
    return _votacao(row)


def cancelar(cd_servidor, cd_user, dia):
    """Cancela a votação aberta da ausência (a pessoa marcou presença). Devolve a votação cancelada ou None."""
    with pool.connection() as conn:
        row = conn.execute(
            f"""
            UPDATE votacoes SET resultado = 'cancelada', decidida_em = now()
            WHERE cd_servidor = %s AND cd_user = %s AND data = %s AND resultado IS NULL
            RETURNING {_COLUNAS}
            """,
            (str(cd_servidor), str(cd_user), dia),
        ).fetchone()
    return _votacao(row)


def pergunta_enquete(votacao):
    """Pergunta da enquete (limite de 300 caracteres nas duas plataformas)."""
    quando = presenca.formatar_dia(votacao['data'])
    return f'{votacao["nome"]} vai faltar {quando}: "{votacao["motivo"]}". Aprovam?'[:300]


def horas_enquete(votacao):
    """Duração da enquete: até o fechamento da sessão, em horas inteiras (mín. 1h)."""
    segundos = (presenca.fechamento_em(votacao['data']) - presenca.agora()).total_seconds()
    return max(math.ceil(segundos / 3600), 1)


def texto_votacao(nome_cargo_mencao, votacao):
    """Texto fixo da mensagem da votação (a enquete vai junto)."""
    quando = presenca.formatar_dia(votacao['data'])
    return (f'🗳️ {nome_cargo_mencao} {votacao["nome"]} vai faltar {quando}: "{votacao["motivo"]}". Aprovam? '
            f'Votem na enquete até {quando} às {presenca.FECHAMENTO.strftime("%Hh")}. '
            f'Quem não votar conta a favor (empate reprova). Vale um voto por pessoa, no Discord ou no Fluxer.')


def texto_desfecho(votacao, mencao, cmd_presente):
    """Texto fixo do desfecho (resultado ou cancelamento), igual em todas as plataformas."""
    if votacao['resultado'] == 'cancelada':
        return f'✅ {votacao["nome"]} vai sim! Votação da ausência de {presenca.formatar_dia(votacao["data"])} cancelada.'
    return presenca.texto_resultado(mencao, votacao['data'], votacao['contra'], votacao['votaram'],
                                    votacao['votantes'], votacao['resultado'] == 'aprovada', votacao['lista_fechada'],
                                    cmd_presente=cmd_presente)
