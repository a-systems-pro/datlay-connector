"""329 D3: the daily sync of the reader's rights runs every day. To 17 a scheduled action left without a number of calls
runs once (``numbercall`` is 1 by default) and then stops: the module's job did, so an app installed after the first
day was not read until someone connected again. The record is ``noupdate``, so the update sets it here, and wakes a
job that ran its one call."""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    cron = env.ref("datlay_connector.cron_sync_reader", raise_if_not_found=False)
    if not cron:
        return
    values = {"numbercall": -1}
    if cron.numbercall == 0:
        values["active"] = True
    cron.with_context(active_test=False).write(values)
