import os

import BO.usuario
from hbot_fluxer.bot import Hbot

token = os.getenv('FLUXER_TOKEN')
if not token:
    raise SystemExit('[Hbot] FLUXER_TOKEN não definido (.env).')

BO.usuario.init_db()
Hbot().run(token)
