from BO.usuario import pool

"""
De-para entre as plataformas (migrations/0004_multiplataforma.sql).

Os ids do Discord são os "oficiais": usuarios, presencas e presenca_premiacoes só guardam ids do
Discord. O bot de outra plataforma (ex.: 'fluxer') traduz servidor e pessoa por aqui antes de ler ou
gravar. As tabelas são preenchidas à mão, por SQL:

    INSERT INTO depara_servidores (plataforma, cd_externo, cd_servidor) VALUES ('fluxer', '<id>', '<id discord>');
    INSERT INTO depara_usuarios   (plataforma, cd_externo, cd_user)     VALUES ('fluxer', '<id>', '<id discord>');

Quem não está no de-para não conta presença nem mamada pelo outro bot.
"""


def servidor(plataforma, cd_externo):
    """Id do servidor do Discord (int) ligado ao servidor da outra plataforma, ou None."""
    with pool.connection() as conn:
        row = conn.execute(
            'SELECT cd_servidor FROM depara_servidores WHERE plataforma = %s AND cd_externo = %s',
            (plataforma, str(cd_externo)),
        ).fetchone()
    return int(row[0]) if row else None


def usuarios(plataforma, cds_externos):
    """{id na outra plataforma (int): id do Discord (int)} de quem está no de-para."""
    cds = [str(cd) for cd in cds_externos]
    if not cds:
        return {}
    with pool.connection() as conn:
        rows = conn.execute(
            'SELECT cd_externo, cd_user FROM depara_usuarios WHERE plataforma = %s AND cd_externo = ANY(%s)',
            (plataforma, cds),
        ).fetchall()
    return {int(externo): int(cd_user) for externo, cd_user in rows}


def externos(plataforma, cds_users):
    """{id do Discord (int): id na outra plataforma (int)} de quem está no de-para (para mencionar lá)."""
    cds = [str(cd) for cd in cds_users]
    if not cds:
        return {}
    with pool.connection() as conn:
        rows = conn.execute(
            'SELECT cd_user, cd_externo FROM depara_usuarios WHERE plataforma = %s AND cd_user = ANY(%s)',
            (plataforma, cds),
        ).fetchall()
    return {int(cd_user): int(externo) for cd_user, externo in rows}


def servidor_externo(plataforma, cd_servidor):
    """Id do servidor na outra plataforma ligado ao servidor do Discord, ou None."""
    with pool.connection() as conn:
        row = conn.execute(
            'SELECT cd_externo FROM depara_servidores WHERE plataforma = %s AND cd_servidor = %s',
            (plataforma, str(cd_servidor)),
        ).fetchone()
    return int(row[0]) if row else None


def usuario(plataforma, cd_externo):
    """Id do Discord (int) da pessoa, ou None se ela não está no de-para."""
    return usuarios(plataforma, [cd_externo]).get(int(cd_externo))


# --- config da lista de presença na outra plataforma (ids de lá) ---

def set_config(plataforma, cd_externo, cd_canal, cd_cargo):
    with pool.connection() as conn:
        conn.execute(
            """
            INSERT INTO presenca_config_externa (plataforma, cd_externo, cd_canal, cd_cargo)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (plataforma, cd_externo)
            DO UPDATE SET cd_canal = EXCLUDED.cd_canal, cd_cargo = EXCLUDED.cd_cargo
            """,
            (plataforma, str(cd_externo), str(cd_canal), str(cd_cargo)),
        )


def get_config(plataforma, cd_externo):
    """(cd_canal, cd_cargo) como int, ou None se o servidor não configurou."""
    with pool.connection() as conn:
        row = conn.execute(
            'SELECT cd_canal, cd_cargo FROM presenca_config_externa WHERE plataforma = %s AND cd_externo = %s',
            (plataforma, str(cd_externo)),
        ).fetchone()
    return (int(row[0]), int(row[1])) if row else None


def get_configs(plataforma):
    """[(cd_externo, cd_canal, cd_cargo)] como int, de todos os servidores configurados."""
    with pool.connection() as conn:
        rows = conn.execute(
            'SELECT cd_externo, cd_canal, cd_cargo FROM presenca_config_externa WHERE plataforma = %s',
            (plataforma,),
        ).fetchall()
    return [(int(s), int(c), int(r)) for s, c, r in rows]
