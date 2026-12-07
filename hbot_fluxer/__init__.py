"""Hbot no Fluxer (fluxer.py, fork em github.com/HenriqueANunes/fluxer.py, branch `rework`).
Ponto de entrada: `python -m hbot_fluxer`.

Usa o mesmo banco do Hbot do Discord: servidor e pessoas são traduzidos para os ids do Discord pelo
de-para (BO/depara.py), então mamadas e presença somam nas duas plataformas.

Diferenças para o Discord (o Fluxer não tem slash commands, enquetes nem resposta efêmera):
- comandos de prefixo `h.` (ex.: `h.presente`);
- votação da ausência por reação 👍/👎, contando só quem é do cargo;
- erros respondem e somem depois de alguns segundos (no lugar da resposta efêmera);
- o rei das faltas fica só com o bot do Discord.
"""

PLATAFORMA = 'fluxer'
PREFIXO = 'h.'
