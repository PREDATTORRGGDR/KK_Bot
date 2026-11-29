"""Service container passed to handlers as `svc`."""
from __future__ import annotations

from dataclasses import dataclass

from aiogram import Bot

from keykey.config import Config
from keykey.db import Database
from keykey.prefs import Prefs
from keykey.services.archive import ArchiveService
from keykey.services.autoreply import AutoReplyService
from keykey.services.backup import BackupService
from keykey.services.connections import ConnectionService
from keykey.services.contacts import ContactsService
from keykey.services.export import ExportService
from keykey.services.fun import FunService
from keykey.services.modes import ModesService
from keykey.services.stats import StatsService
from keykey.services.unanswered import UnansweredService


@dataclass(slots=True)
class Services:
    config: Config
    db: Database
    bot: Bot
    prefs: Prefs
    modes: ModesService
    connections: ConnectionService
    archive: ArchiveService
    autoreply: AutoReplyService
    contacts: ContactsService
    fun: FunService
    unanswered: UnansweredService
    stats: StatsService
    export: ExportService
    backup: BackupService

    @classmethod
    def build(cls, config: Config, db: Database, bot: Bot) -> "Services":
        prefs = Prefs(db, config)
        modes = ModesService(db, config, prefs)
        connections = ConnectionService(db, bot, config)
        archive = ArchiveService(db, bot, config, prefs)
        contacts = ContactsService(db, prefs)
        unanswered = UnansweredService(db, prefs)
        return cls(
            config=config, db=db, bot=bot, prefs=prefs, modes=modes, connections=connections, archive=archive,
            autoreply=AutoReplyService(db, bot, config, modes, prefs, archive),
            contacts=contacts,
            fun=FunService(db, bot, archive, connections),
            unanswered=unanswered,
            stats=StatsService(db, prefs, unanswered),
            export=ExportService(db, prefs),
            backup=BackupService(db, bot, config, prefs),
        )
