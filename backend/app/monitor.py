"""Hilo en segundo plano que busca commits nuevos cada INTERVALO_REVISION_SEG segundos."""

import logging
import threading

from . import repositorios
from .config import config

log = logging.getLogger(__name__)


class Monitor:
    def __init__(self, intervalo: int):
        self.intervalo = intervalo
        self._detener = threading.Event()
        self._hilo: threading.Thread | None = None

    def iniciar(self) -> None:
        if self.intervalo <= 0 or self._hilo:
            return
        self._hilo = threading.Thread(target=self._ciclo, name="monitor-commits", daemon=True)
        self._hilo.start()
        log.info("Monitor de commits activo (cada %s s)", self.intervalo)

    def detener(self) -> None:
        self._detener.set()
        if self._hilo:
            self._hilo.join(timeout=5)
            self._hilo = None

    def _ciclo(self) -> None:
        while not self._detener.is_set():
            repositorios.escanear_todos()
            self._detener.wait(self.intervalo)


monitor = Monitor(config.intervalo_revision_seg)
