from __future__ import annotations

import logging

from app.config import Settings
from app.interfaces.api import create_app

logging.basicConfig(level=logging.INFO)

settings = Settings.from_env()
app = create_app(settings)
