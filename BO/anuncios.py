from BO.usuario import pool

"""
Sincronia das mensagens entre as plataformas (migrations/0004_multiplataforma.sql).

- `reivindicar`: marca que algo foi anunciado numa plataforma. Só quem reivindica primeiro anuncia, então cada
  resultado sai uma vez por plataforma, mesmo com o bot reiniciando ou rodando a rotina de novo.
- `frase`: a frase de zoeira do Claude é gerada por um bot e reaproveitada pelos outros, para a mensagem sair
  igual em todas as plataformas.
"""


def reivindicar(tipo, chave, plataforma) -> bool:
    """True se ainda não tinha sido anunciado nesta plataforma (e agora fica marcado)."""
    with pool.connection() as conn:
        row = conn.execute(
            """
            INSERT INTO anuncios (tipo, chave, plataforma) VALUES (%s, %s, %s)
            ON CONFLICT DO NOTHING RETURNING 1
            """,
            (tipo, str(chave), plataforma),
        ).fetchone()
    return row is not None


def ja_anunciado(tipo, chave, plataforma) -> bool:
    with pool.connection() as conn:
        row = conn.execute(
            'SELECT 1 FROM anuncios WHERE tipo = %s AND chave = %s AND plataforma = %s',
            (tipo, str(chave), plataforma),
        ).fetchone()
    return row is not None


def _ler_frase(chave):
    with pool.connection() as conn:
        row = conn.execute('SELECT frase FROM frases WHERE chave = %s', (chave,)).fetchone()
    return row[0] if row else None


async def frase(chave, gerar):
    """Frase compartilhada: a já gerada para `chave`, ou gera com `gerar()` (corrotina) e guarda.
    Se dois bots gerarem ao mesmo tempo, vale a primeira gravada e os dois usam ela. None = sem frase."""
    guardada = _ler_frase(chave)
    if guardada is None:
        nova = await gerar() or ''
        with pool.connection() as conn:
            guardada = conn.execute(
                """
                INSERT INTO frases (chave, frase) VALUES (%s, %s)
                ON CONFLICT (chave) DO UPDATE SET chave = EXCLUDED.chave
                RETURNING frase
                """,
                (chave, nova),
            ).fetchone()[0]
    return guardada or None
