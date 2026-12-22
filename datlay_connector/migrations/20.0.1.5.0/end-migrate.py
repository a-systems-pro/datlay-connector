"""DT-620c: the reader reads the reorder rules from the upgrade on, not from the next day's sync. Odoo opens them to
Inventory's, Purchase's and Sales' users only; the stock on hand and the vendors' lead times read beside them every
internal user reads, and the module grants nothing for those.

At the end of the update, as the earlier ones: Inventory loads after this base and mail module, and until then its
models are not in the registry and the sync would skip them."""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["datlay.connector"]._sync_reader_access()
