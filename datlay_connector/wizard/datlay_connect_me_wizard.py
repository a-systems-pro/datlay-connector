from odoo import _, api, fields, models
from odoo.addons.base.models.res_users import check_identity
from odoo.exceptions import UserError


class DatlayConnectMeWizard(models.TransientModel):
    """DT-618 618a3 (329 D13, D14): "Connect me to Datlay", for any internal user, for themselves.

    The code the person started in Datlay first; the Datlay account and the Datlay person it links to shown, with a
    warning when that person's e-mail is not this user's; then, after Odoo's identity check, a key of their own made and
    posted. What Datlay answered is shown here.
    """

    _name = "datlay.connect.me.wizard"
    _description = "Connect me to Datlay"

    step = fields.Selection([("code", "Code"), ("confirm", "Confirm"), ("done", "Done")], default="code", required=True)
    code = fields.Char("Code from Datlay")
    tenant = fields.Char("Datlay account", readonly=True)
    person = fields.Char("Datlay person", readonly=True)
    system = fields.Char("Connected in Datlay as", readonly=True)
    not_me = fields.Boolean(compute="_compute_not_me")
    outcome = fields.Selection(
        [("sending", "Sending"), ("linked", "Connected"), ("waiting", "Waiting for approval"), ("refused", "Not accepted"), ("unknown", "No answer")],
        readonly=True,
    )
    answer = fields.Char(readonly=True)

    @api.depends("person")
    def _compute_not_me(self):
        user = self.env.user
        mine = {(v or "").strip().lower() for v in (user.login, user.email) if v}
        for wizard in self:
            wizard.not_me = bool(wizard.person) and wizard.person.strip().lower() not in mine

    def _reopen(self):
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_lookup(self):
        self.ensure_one()
        code = (self.code or "").strip()
        if not code:
            raise UserError(_("Paste the code Datlay showed you on Profile, Connections."))
        answer = self.env["datlay.connector"]._lookup(code, kind="person")
        self.write({"step": "confirm", "tenant": answer.get("tenant"), "person": answer.get("person") or answer.get("owner"), "system": answer.get("system")})
        return self._reopen()

    @check_identity
    def action_connect(self):
        """Odoo's identity check first (the password, as for Odoo's own "New API Key"), then the key."""
        return self._connect()

    def _connect(self):
        self.ensure_one()
        if self.step != "confirm" or not self.tenant:
            raise UserError(_("Check the code first: you are connected only to the Datlay account it names."))
        self.write({"outcome": "sending", "answer": False})
        self.env["datlay.connector"]._connect_me(self.code.strip(), self.tenant, self.id)
        self.write({"step": "done"})
        return self._reopen()

    def action_back(self):
        self.ensure_one()
        self.write({"step": "code", "tenant": False, "person": False, "system": False, "outcome": False, "answer": False})
        return self._reopen()
