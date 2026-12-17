# Deploy do Hbot no homelab

Bot de Discord (Python + discord.py) com persistência em **PostgreSQL compartilhado**,
rodando como stack Docker no servidor ([[Portainer]]). Convenções do homelab: bind
mount em `/home/hman/<app>/`, restart `unless-stopped`, segredos via `.env`
(guardados no Vaultwarden, nunca commitados).

## Arquitetura
```
[stack postgres]  postgres:16  ──rede docker `postgres`──  [stack hbot]  bot (python)
   dbs: hbot, my_platform, ...                                 DATABASE_URL → postgres:5432/hbot
```
- O Postgres é **um só container, compartilhado** entre projetos (hbot, futuramente `my_platform`),
  cada um com **seu próprio banco e usuário**. Ver nota `[[PostgreSQL]]` no vault do homelab.
- A stack do hbot **não** sobe banco: só o container `bot`, que conecta no Postgres
  compartilhado pela rede Docker externa `postgres`.
- O bot cria a tabela `usuarios` sozinho no primeiro boot (com retry enquanto o banco não responde).

---

## Pré-requisito: Postgres compartilhado (fazer uma vez)

Se a stack `postgres` ainda não existe no servidor, suba-a primeiro. Compose sugerido
(pasta `/home/hman/postgres/`), também documentado em `[[PostgreSQL]]` no vault:

```yaml
services:
  postgres:
    image: postgres:16-alpine
    restart: unless-stopped
    environment:
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: ${POSTGRES_SUPERUSER_PASSWORD:?}
    volumes:
      - /home/hman/postgres/data:/var/lib/postgresql/data
    networks:
      - postgres
networks:
  postgres:
    name: postgres
```

A senha do superusuário `postgres` vai no `.env` dessa stack e no Vaultwarden.

### Provisionar o banco/usuário do hbot (uma vez)
Com a stack `postgres` no ar:
```bash
docker exec -it postgres psql -U postgres -c \
  "CREATE USER hbot WITH PASSWORD 'GERE_UMA_SENHA_FORTE';"
docker exec -it postgres psql -U postgres -c \
  "CREATE DATABASE hbot OWNER hbot;"
```
Guarde a senha do `hbot` no Vaultwarden — é ela que vai no `DATABASE_URL` do bot.
(Para o `my_platform` no futuro: repetir criando `my_platform` user + database.)

---

## Variáveis de ambiente do bot (`.env`)
Copie `.env.example` para `.env` e preencha:

| Var | O quê |
|-----|-------|
| `TOKEN` | Token do bot (Discord Developer Portal → Bot). Guardar no Vaultwarden. |
| `DATABASE_URL` | `postgresql://hbot:<senha>@postgres:5432/hbot` — host `postgres` é o nome do serviço na rede compartilhada. |
| `CLAUDE_CODE_OAUTH_TOKEN` | *Opcional.* Token da assinatura do Claude, para a mamadinha gerada na hora (`BO/claude.py`). Vazio = frase fixa. Guardar no Vaultwarden. |
| `COMPOSE_PROFILES` | *Opcional.* `fluxer` liga o serviço `bot-fluxer` (Hbot no Fluxer). Sem isso, só o bot do Discord sobe. |
| `FLUXER_TOKEN` | Com o perfil `fluxer`: token da aplicação Hbot no Fluxer (`<application_id>.<segredo>`, aparece uma vez só ao criar). Guardar no Vaultwarden. |

### Gerar o `CLAUDE_CODE_OAUTH_TOKEN` (uma vez)
O login é interativo (abre o navegador), então rode em qualquer máquina com o
Claude Code instalado e logado na sua conta:
```bash
claude setup-token
```
Copie o token gerado para o `.env` do servidor e para o Vaultwarden, depois
`docker compose up -d` para o container pegar a variável. A CLI já vem instalada na
imagem (Dockerfile, instalador nativo, auto-update desligado — atualiza a cada rebuild).

## Antes de subir — no Discord Developer Portal
O bot lê o conteúdo das mensagens (mamada aleatória, aviso do `prune`), então habilite os
**Privileged Gateway Intents**:
- ✅ **MESSAGE CONTENT INTENT**
- ✅ **SERVER MEMBERS INTENT**

(No código já estão ligados: `intents.message_content` e `intents.members`.)

## Subir o bot (via SSH — build no servidor)
```bash
ssh hserver
mkdir -p /home/hman/discord-bot
cd /home/hman/discord-bot
git clone <URL_DO_REPO_GITHUB> app   # ou git pull se já existir
cd app
cp .env.example .env
nano .env                            # preencher TOKEN e DATABASE_URL
docker compose up -d --build
docker compose logs -f bot           # deve mostrar "[Hbot] Banco pronto." e "Logged in as ..."
```
> A rede `postgres` precisa existir (criada pela stack `postgres`). Se der
> `network postgres declared as external, but could not be found`, suba a stack `postgres` antes.

## Atualizar o bot depois
```bash
cd /home/hman/discord-bot/app
git pull
docker compose up -d --build
```

## Hbot no Fluxer (opcional)
1. Aplicação **Hbot** criada no Fluxer e instalada no servidor pelo link
   `https://fluxer.com/api/v1/oauth2/authorize?client_id=<APP_ID>&scope=bot&permissions=562949953682496`
   (inclui enviar enquetes; o Hbot, instalado antes de o Fluxer ter enquetes, ganhou essa permissão junto com a de
   enviar mensagens).
2. No `.env` do servidor: `COMPOSE_PROFILES=fluxer` e `FLUXER_TOKEN=...`.
3. `docker compose up -d --build` → `docker compose logs -f bot-fluxer` (deve mostrar "Logged in as ...").
4. Cadastrar o de-para (servidor e pessoas, SQL no README) e rodar `h.presenca_config #canal @cargo` no Fluxer.

Com os dois no ar, a votação das ausências é compartilhada: pedida numa plataforma, o outro bot abre a dele em até
1 minuto, um voto por pessoa somando as duas, resultado anunciado nas duas. Sem o `bot-fluxer` (perfil desligado),
o Discord segue sozinho como antes. A migration `0004` (aplicada quando o bot liga) leva as votações em andamento
para o modelo novo; o rei das faltas de meses já premiados não é anunciado de novo no Fluxer.

A biblioteca vem do fork `HenriqueANunes/fluxer.py`, fixada num commit no `requirements.txt`. Mudou o fork:
commit + push lá, troque o commit no `requirements.txt` e faça o deploy normal.

## Backup do banco
Como o Postgres é compartilhado, o backup deve cobrir todos os bancos de uma vez
(ex.: `pg_dumpall` ou `pg_dump` por base) — a definir, junto da linha de backup do homelab.
Dados em `/home/hman/postgres/data`.
