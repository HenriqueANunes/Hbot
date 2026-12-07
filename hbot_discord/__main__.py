import os

import BO.usuario
from hbot_discord.bot import Hbot

BO.usuario.init_db()
Hbot().run(os.getenv('TOKEN'))
