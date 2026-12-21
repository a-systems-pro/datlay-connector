{
    "name": "Datlay Connector",
    "summary": (
        "Connects this Odoo to Datlay: an administrator's key, or a Datlay reader that "
        "reads the documents and their history and cannot change them; and lets each "
        "user connect their own sign-in (Connect me to Datlay)."
    ),
    "version": "20.0.1.4.0",
    "category": "Productivity",
    "author": "Rteam",
    "maintainer": "Rteam",
    "website": "https://datlay.com",
    "support": "support@datlay.com",
    "license": "LGPL-3",
    "depends": [
        "base",
        "mail",
        # spec 329 §6 item 8: on 20 the status history is Discuss Tracking's; the day it is installed is where the
        # history starts
        "mail_tracking",
    ],
    "data": [
        "security/datlay_security.xml",
        "security/ir.access.csv",
        "data/ir_cron.xml",
        "wizard/datlay_connect_wizard_views.xml",
        "wizard/datlay_connect_me_wizard_views.xml",
        "views/datlay_connector_views.xml",
        "views/res_users_views.xml",
    ],
    "post_init_hook": "post_init_hook",
    "uninstall_hook": "uninstall_hook",
    "installable": True,
    "application": False,
    "auto_install": False,
}
