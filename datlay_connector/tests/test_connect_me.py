"""DT-618 618a3 (spec 329 D13, D14) on Odoo 20.0: "Connect me to Datlay". Any internal user links their own sign-in:
the code they started in Datlay first, the Datlay person shown (a warning when it is not them), a key of their own made
as the user behind Odoo's identity check and posted with the code once the transaction commits; Datlay's answer kept
or the key deleted; the company's connection and a person's keys never delete each other's; Datlay revokes a person's
key with that key alone. Datlay is a mock: nothing calls connect.datlay.io."""

from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged

from odoo.addons.datlay_connector.models import datlay_connector as dc

POST = "odoo.addons.datlay_connector.models.datlay_connector._post"


@tagged("post_install", "-at_install")
class TestConnectMe(TransactionCase):
    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_str("web.base.url", "https://odoo.example.com")
        # 20: an employee of the regular tier keeps a key they make 90 days; a light user (Role / User alone) 1 day
        self.clerk = new_test_user(self.env, login="olena@acme.example", email="olena@acme.example", groups="base.group_user,base.group_user_regular")
        self.posts = []
        self.lookup = {"for": "person", "tenant": "Acme", "owner": "olena@acme.example", "person": "olena@acme.example", "system": "Acme Odoo"}
        self.register = (201, {"state": "live"})

        def fake_post(path, payload, timeout=None):
            self.posts.append((path, payload))
            if path.endswith("/lookup"):
                return 200, dict(self.lookup)
            if path.endswith("/register") and payload.get("person"):
                return self.register
            if path.endswith("/register"):
                return 202, {"state": "registered"}
            return 200, {"connectionId": 1}

        patcher = patch(POST, side_effect=fake_post)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.pending = []
        pending = self.pending

        def later(conn, path, payload, what, extra):
            pending.append((conn, path, payload, what, extra))

        hold = patch.object(type(self.env["datlay.connector"]), "_send_after_commit", autospec=True, side_effect=later)
        hold.start()
        self.addCleanup(hold.stop)
        self.keys = self.env["res.users.apikeys"].sudo()
        self.issued = self.env["datlay.connector.key"].sudo()

    def _deliver(self):
        while self.pending:
            conn, path, payload, what, extra = self.pending.pop(0)
            conn._deliver(path, payload, what, extra)

    def _wizard(self, user=None):
        wizard = self.env["datlay.connect.me.wizard"].with_user(user or self.clerk).create({"code": "ABCD-EFGH"})
        wizard.action_lookup()
        return wizard

    def _mine(self, user=None):
        return self.keys.search([("user_id", "=", (user or self.clerk).id), ("name", "=", dc.KEY_NAME)])

    def test_01_the_code_shows_the_datlay_person_before_anything_is_made(self):
        wizard = self._wizard()
        self.assertEqual((wizard.step, wizard.tenant, wizard.person, wizard.not_me), ("confirm", "Acme", "olena@acme.example", False))
        self.assertFalse(self._mine())
        self.assertEqual([p for p, _ in self.posts], ["/datlay/odoo/connect/lookup"])

    def test_02_a_code_another_person_started_is_said_before_the_key(self):
        self.lookup.update(person="taras@acme.example", owner="taras@acme.example")
        self.assertTrue(self._wizard().not_me)

    def test_03_a_companys_code_is_the_administrators_and_a_persons_code_is_never_the_companys(self):
        self.lookup = {"for": "company", "tenant": "Acme", "owner": "admin@acme.example"}
        with self.assertRaises(UserError):
            self._wizard()
        self.lookup = {"for": "person", "tenant": "Acme", "owner": "olena@acme.example", "person": "olena@acme.example"}
        admin_wizard = self.env["datlay.connect.wizard"].create({"code": "ABCD-EFGH"})
        with self.assertRaises(UserError):
            admin_wizard.action_lookup()
        # a stand before 618a3 names no kind: its codes are the company's, refused here
        self.lookup = {"tenant": "Acme", "owner": "admin@acme.example"}
        with self.assertRaises(UserError):
            self._wizard()

    def test_04_the_key_is_made_only_behind_odoos_identity_check(self):
        wizard = self._wizard()
        # outside a request (no password asked), Odoo's own check_identity refuses: nothing is made
        with self.assertRaises(UserError):
            wizard.action_connect()
        self.assertFalse(self._mine())

    def test_05_a_key_of_the_persons_own_posted_after_the_commit_with_the_code(self):
        wizard = self._wizard()
        wizard._connect()
        (key,) = self._mine()
        self.assertEqual(key.user_id, self.clerk)
        self.assertEqual(self.issued.search([("apikey_id", "=", key.id)]).mapped("kind"), ["person"])
        # nothing has left before the commit
        self.assertEqual([p for p, _ in self.posts], ["/datlay/odoo/connect/lookup"])
        self._deliver()
        path, payload = self.posts[-1]
        self.assertEqual(path, "/datlay/odoo/connect/register")
        self.assertEqual((payload["code"], payload["person"], payload["login"]), ("ABCD-EFGH", True, "olena@acme.example"))
        self.assertRegex(payload["key"], r"^[0-9a-f]{40}")
        self.assertEqual(payload["url"], "https://odoo.example.com")
        self.assertNotIn("renewSecret", payload)
        self.assertEqual((wizard.step, wizard.outcome), ("done", "linked"))
        # from 18: as long as an internal user may keep a key they make, 90 days
        expiry = key.expiration_date
        self.assertTrue(fields.Datetime.now() + timedelta(days=89) < expiry <= fields.Datetime.now() + timedelta(days=90))
        self.assertTrue(payload["expires"].startswith(fields.Datetime.to_string(expiry).replace(" ", "T")))

    def test_05b_a_light_users_key_lives_as_long_as_odoo_lets_them_keep_one(self):
        """20: Odoo lets a light user (Role / User alone, no regular tier) keep a key they make one day; the person's key
        follows Odoo's rule, never longer, and Datlay is told when it ends"""
        light = new_test_user(self.env, login="lev@acme.example", email="lev@acme.example", groups="base.group_user")
        self.lookup = dict(self.lookup, owner="lev@acme.example", person="lev@acme.example")
        self._wizard(light)._connect()
        (key,) = self._mine(light)
        self.assertTrue(fields.Datetime.now() < key.expiration_date <= fields.Datetime.now() + timedelta(days=1))
        self._deliver()
        path, payload = self.posts[-1]
        self.assertEqual((path, payload["login"]), ("/datlay/odoo/connect/register", "lev@acme.example"))
        self.assertTrue(payload["expires"].startswith(fields.Datetime.to_string(key.expiration_date).replace(" ", "T")))

    def test_06_a_refused_key_is_deleted_and_the_words_shown(self):
        self.register = (409, {"error": "Another person already signed in with that account.", "refusal": "held"})
        wizard = self._wizard()
        wizard._connect()
        self._deliver()
        self.assertFalse(self._mine())
        self.assertEqual((wizard.outcome, wizard.answer), ("refused", "Another person already signed in with that account."))

    def test_07_no_answer_keeps_the_key_and_connecting_again_replaces_it(self):
        self.register = (0, {"error": "timed out"})
        self._wizard()._connect()
        self._deliver()
        first = self._mine()
        self.assertEqual(len(first), 1)
        self.register = (201, {"state": "awaiting_approval"})
        wizard = self._wizard()
        wizard._connect()
        self._deliver()
        now = self._mine()
        self.assertEqual(len(now), 1)
        self.assertNotEqual(now, first)
        self.assertEqual(wizard.outcome, "waiting")

    def test_08_the_companys_connection_and_a_persons_keys_never_delete_each_others(self):
        self._wizard()._connect()
        self._deliver()
        mine = self._mine()
        admin = self.env["datlay.connect.wizard"]
        self.lookup = {"for": "company", "tenant": "Acme", "owner": "admin@acme.example"}
        for _ in range(2):
            wizard = admin.create({"code": "WXYZ-1234"})
            wizard.action_lookup()
            wizard.action_connect()
            self._deliver()
        self.assertTrue(mine.exists(), "an administrator connecting again never deletes a person's key")
        self.assertEqual(len(self._mine(self.env.user)), 1)

    def test_09_datlay_revokes_a_persons_key_with_that_key_alone(self):
        self._wizard()._connect()
        self._deliver()
        path, payload = self.posts[-1]
        key = payload["key"]
        connector = self.env["datlay.connector"]
        # another user's call, a key the module did not issue, a wrong key: nothing deleted
        other = new_test_user(self.env, login="taras@acme.example", groups="base.group_user")
        self.assertEqual(connector.with_user(other).datlay_revoke_key(key), 0)
        typed = self.env["res.users.apikeys"].with_user(self.clerk)._generate("rpc", "my script", fields.Datetime.now() + timedelta(days=30))
        self.assertEqual(connector.with_user(self.clerk).datlay_revoke_key(typed), 0)
        self.assertEqual(connector.with_user(self.clerk).datlay_revoke_key(key[:-1] + ("0" if key[-1] != "0" else "1")), 0)
        self.assertEqual(len(self._mine()), 1)
        self.assertEqual(connector.with_user(self.clerk).datlay_revoke_key(key), 1)
        self.assertFalse(self._mine())
        self.assertTrue(self.keys.search([("user_id", "=", self.clerk.id), ("name", "=", "my script")]))

    def test_10_only_an_internal_user_connects_themselves(self):
        portal = new_test_user(self.env, login="portal@acme.example", groups="base.group_portal")
        with self.assertRaises(AccessError):
            self.env["datlay.connector"].with_user(portal)._connect_me("ABCD-EFGH", "Acme")

    def test_11_the_button_stands_beside_odoos_own_in_preferences(self):
        view_id = self.env.ref("base.view_users_form_simple_modif").id
        arch = self.env["res.users"].with_user(self.clerk).get_views([(view_id, "form")])["views"]["form"]["arch"]
        self.assertIn("Connect me to Datlay", arch)
