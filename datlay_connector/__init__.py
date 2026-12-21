from odoo import SUPERUSER_ID, api

from . import models
from . import wizard


def post_init_hook(cr, registry):
    """The Datlay reader's group gets its read rights on the apps installed now (the daily job adds later ones)."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["datlay.connector"]._sync_reader_access()


def uninstall_hook(cr, registry):
    """329 D14: the keys the module issued are deleted, the reader it made is archived, its rights and rules go.

    Runs before Odoo removes the module's records: a rule whose group is gone would apply to everyone.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["datlay.connector"]._uninstall_cleanup()
