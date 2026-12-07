-- Hbot em mais de uma plataforma (Fluxer, v1.7.0). Ver BO/depara.py, BO/votacao.py e BO/anuncios.py.
-- Os ids "oficiais" continuam sendo os do Discord: o bot de outra plataforma traduz servidor e pessoa
-- pelo de-para antes de ler ou gravar, então mamadas, presença e votos somam nas duas plataformas.

-- Onde a marcação foi feita (informativo).
ALTER TABLE presencas ADD COLUMN plataforma TEXT NOT NULL DEFAULT 'discord';

-- De-para preenchido à mão (é só para alguns amigos). cd_externo = id na outra plataforma.
CREATE TABLE depara_servidores (
    plataforma  TEXT NOT NULL,
    cd_externo  TEXT NOT NULL,
    cd_servidor TEXT NOT NULL,  -- id do servidor no Discord
    PRIMARY KEY (plataforma, cd_externo),
    UNIQUE (plataforma, cd_servidor)
);

CREATE TABLE depara_usuarios (
    plataforma TEXT NOT NULL,
    cd_externo TEXT NOT NULL,
    cd_user    TEXT NOT NULL,  -- id do usuário no Discord
    PRIMARY KEY (plataforma, cd_externo),
    UNIQUE (plataforma, cd_user)
);

-- Canal dos avisos e cargo da lista na outra plataforma (ids de lá). presenca_config continua sendo do Discord.
CREATE TABLE presenca_config_externa (
    plataforma TEXT NOT NULL,
    cd_externo TEXT NOT NULL,  -- id do servidor na outra plataforma
    cd_canal   TEXT NOT NULL,
    cd_cargo   TEXT NOT NULL,
    PRIMARY KEY (plataforma, cd_externo)
);

-- Quem está no cargo da lista em cada plataforma (ids do Discord). Cada bot atualiza a sua parte; lista,
-- lembrete, faltas e votantes usam a união das plataformas, então saem iguais nas duas.
CREATE TABLE presenca_membros (
    cd_servidor   TEXT NOT NULL,
    plataforma    TEXT NOT NULL,
    cd_user       TEXT NOT NULL,
    nome          TEXT NOT NULL,
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (cd_servidor, plataforma, cd_user)
);

-- Votação de uma ausência, compartilhada entre as plataformas. Enquanto aberta (resultado NULL), a presença
-- do dia fica 'pendente' em presencas. Decidida uma vez só (por qualquer bot), anunciada em todas.
CREATE TABLE votacoes (
    id            BIGSERIAL PRIMARY KEY,
    cd_servidor   TEXT NOT NULL,
    cd_user       TEXT NOT NULL,   -- quem pediu
    nome          TEXT,
    data          DATE NOT NULL,   -- sessão
    motivo        TEXT,
    plataforma    TEXT NOT NULL,   -- onde foi pedida
    aberta_em     TIMESTAMPTZ NOT NULL DEFAULT now(),
    resultado     TEXT CHECK (resultado IN ('aprovada', 'reprovada', 'cancelada')),
    lista_fechada BOOLEAN,         -- decidida depois do fechamento (reprovada vira falta)
    contra        INTEGER,
    votaram       INTEGER,
    votantes      INTEGER,
    decidida_em   TIMESTAMPTZ
);
CREATE UNIQUE INDEX votacoes_uma_aberta ON votacoes (cd_servidor, cd_user, data) WHERE resultado IS NULL;

-- A mensagem da votação em cada plataforma (enquete no Discord, mensagem com reações no Fluxer).
CREATE TABLE votacao_mensagens (
    id_votacao  BIGINT NOT NULL REFERENCES votacoes ON DELETE CASCADE,
    plataforma  TEXT NOT NULL,
    cd_canal    TEXT NOT NULL,
    cd_mensagem TEXT NOT NULL,
    PRIMARY KEY (id_votacao, plataforma)
);
CREATE INDEX votacao_mensagens_mensagem ON votacao_mensagens (plataforma, cd_mensagem);

-- Votos como estão em cada plataforma (ids do Discord). Vale o mais recente de cada pessoa, em qualquer
-- plataforma: quem votou nas duas conta uma vez.
CREATE TABLE votacao_votos (
    id_votacao BIGINT NOT NULL REFERENCES votacoes ON DELETE CASCADE,
    cd_user    TEXT NOT NULL,
    plataforma TEXT NOT NULL,
    voto       TEXT NOT NULL CHECK (voto IN ('aprova', 'reprova')),
    votado_em  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id_votacao, cd_user, plataforma)
);

-- O que já foi anunciado em cada plataforma (resultado de votação, rei das faltas...).
CREATE TABLE anuncios (
    tipo         TEXT NOT NULL,
    chave        TEXT NOT NULL,
    plataforma   TEXT NOT NULL,
    anunciado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tipo, chave, plataforma)
);

-- Frase do Claude gerada uma vez e reaproveitada pelos outros bots (mensagens iguais nas plataformas).
-- frase '' = gerou sem Claude (todos usam só o texto fixo).
CREATE TABLE frases (
    chave     TEXT PRIMARY KEY,
    frase     TEXT NOT NULL,
    criada_em TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Rei das faltas guardado, para o bot de cada plataforma anunciar o mesmo resultado.
ALTER TABLE presenca_premiacoes ADD COLUMN faltas INTEGER, ADD COLUMN ganhadores JSONB;  -- [[cd_user, nome], ...]

-- Ausências em votação antes desta migration (enquetes do Discord) viram votações.
WITH novas AS (
    INSERT INTO votacoes (cd_servidor, cd_user, nome, data, motivo, plataforma, aberta_em)
    SELECT cd_servidor, cd_user, nome, data, motivo, 'discord', marcado_em
    FROM presencas WHERE status = 'pendente'
    RETURNING id, cd_servidor, cd_user, data
)
INSERT INTO votacao_mensagens (id_votacao, plataforma, cd_canal, cd_mensagem)
SELECT n.id, 'discord', p.cd_canal_enquete, p.cd_enquete
FROM novas n JOIN presencas p USING (cd_servidor, cd_user, data)
WHERE p.cd_canal_enquete IS NOT NULL AND p.cd_enquete IS NOT NULL;

-- Premiações antigas já foram anunciadas no Discord e não devem sair agora no Fluxer.
INSERT INTO anuncios (tipo, chave, plataforma)
SELECT 'rei', cd_servidor || ':' || mes::text, p.plataforma
FROM presenca_premiacoes, (VALUES ('discord'), ('fluxer')) AS p (plataforma);
