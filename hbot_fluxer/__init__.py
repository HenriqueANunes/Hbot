"""Hbot no Fluxer (fluxer.py, fork em github.com/HenriqueANunes/fluxer.py, branch `rework`).
Ponto de entrada: `python -m hbot_fluxer`.

Usa o mesmo banco do Hbot do Discord: servidor e pessoas são traduzidos para os ids do Discord pelo
de-para (BO/depara.py), então mamadas e presença somam nas duas plataformas.

Diferenças para o Discord (o Fluxer não tem slash commands nem resposta efêmera):
- comandos de prefixo `h.` (ex.: `h.presente`);
- erros respondem e somem depois de alguns segundos (no lugar da resposta efêmera);
- votação da ausência por enquete do Fluxer, igual à do Discord e somada com ela.
"""

PLATAFORMA = 'fluxer'
PREFIXO = 'h.'
