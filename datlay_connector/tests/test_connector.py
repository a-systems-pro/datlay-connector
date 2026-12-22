"""Spec 329 T-8 on Odoo 14.0: TC-329-01 (the reader made, the tenant seen before anything is made, uninstall cleans
up), TC-329-02 (another tenant's code shows that tenant; no address but Datlay's), TC-329-08 (the reader's group
cannot create, write or unlink a document, and reads the history of D5's documents only, never of a document it cannot
read: 329 §9 item 20). Spec 453 T-5: tasks of every
project and no private one, no person's own stage, no timesheet line, an MO and its history. Spec 465b: the names of
reasons, sources and teams, helpdesk stages' external ids and no other, the deadlines on the documents, and the purchase
behind a waiting MO (D14), ids and numbers only. Spec 484a: what the margin of a month counts, a sale line's quantities,
money, own cost and stored margin, a move to or from a customer, the value on its layers, a transfer's carrier price.
Spec 481 P4: a transfer's lines and its batch, the history of the batch's state, and the other fields the warehouse is
read by (a transfer's deadline, a purchase line's price, a location's parent and place, a warehouse's stock)."""

import importlib.util
import json
import os
from datetime import timedelta
from unittest.mock import MagicMock, patch

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged

from odoo.addons.datlay_connector.models import datlay_connector as dc

POST = "odoo.addons.datlay_connector.models.datlay_connector._post"
#: the real ones, kept before any test replaces them
REAL_POST = dc._post
REAL_SEND = dc.DatlayConnector._send_after_commit
DOCUMENTS = ("sale.order", "purchase.order", "stock.picking", "account.move", "account.payment", "crm.lead", "project.task", "mrp.production", "helpdesk.ticket")
#: spec 453: the tables a task's, an MO's and a ticket's statuses and links are read from
TABLES = ("project.project", "project.task.type", "procurement.group", "stock.reference", "helpdesk.stage", "stock.move")
#: models every internal user may write by Odoo's own rights: none to 16 (project_todo comes with 17)
EVERY_USER_WRITES = ()
LINES = ("sale.order.line", "purchase.order.line", "account.move.line")
#: spec 465 D3: the tables whose names are read (helpdesk is Enterprise)
NAMES = ("crm.lost.reason", "utm.source", "crm.team", "helpdesk.team")
#: spec 465 D3: the deadlines and the facts beside them, on documents the reader already reads
DEADLINE_FIELDS = {
    "crm.lead": ("date_deadline", "probability", "source_id", "team_id", "lost_reason"),
    "sale.order": ("validity_date", "commitment_date", "invoice_status", "source_id", "team_id"),
    "purchase.order": ("date_planned", "invoice_status"),
    "account.move": ("invoice_date_due",),
    "helpdesk.ticket": ("priority", "team_id", "sla_reached_late", "sla_reached", "sla_fail", "first_response_hours"),
    "res.company": ("currency_id",),
}
#: an order's delivery and a purchase's receipt status are Inventory's (from 16)
WITH_INVENTORY = ("delivery_status", "receipt_status")
#: spec 465 D14: a component move and the purchase line it waits on (17: and 453c's links), ids and numbers only
MOVE_FIELDS = (
    "raw_material_production_id", "product_id", "product_uom_qty", "quantity_done", "state", "created_purchase_line_id",
    "created_production_id", "group_id",
)
PURCHASE_LINE_FIELDS = ("product_id", "product_qty", "qty_received", "date_planned", "state")
#: spec 484 D2: what the margin of a month reads: a sale line's ids, quantities and money (its own cost and the margin
#: stored on it are sale_margin's), a move to or from a customer, the value on its layers, a transfer's carrier price
MARGIN_FIELDS = {
    "sale.order.line": (
        "order_id", "product_id", "product_type", "product_uom_qty", "qty_delivered", "price_subtotal", "purchase_price",
        "margin", "is_delivery", "is_downpayment", "state", "currency_id", "company_id", "create_date", "write_date",
    ),
    "stock.move": (
        "sale_line_id", "date", "location_id", "location_dest_id", "origin_returned_move_id", "to_refund", "picking_id",
        "product_id", "quantity_done", "state", "write_date",
    ),
    "stock.valuation.layer": ("stock_move_id", "value", "quantity", "company_id", "create_date"),
    "stock.picking": ("carrier_price", "sale_id", "picking_type_code", "date_done"),
}
#: the version whose end migration gives an installed database the reader's new rights at its update
MIGRATION = "14.0.1.4.0"

#: spec 481 D40 (P4, the reader takes the warehouse): a transfer's lines as ids and quantities, a batch and its making,
#: a transfer's batch and deadline, a purchase line's price and how it is received, a location's parent and place (to 18),
#: a warehouse's stock; a field a version lacks is left out by name (a purchase line's discount, a location's place)
WAREHOUSE_FIELDS = {
    "stock.move.line": (
        "picking_id", "move_id", "product_id", "qty_done", "location_id", "location_dest_id", "package_id", "result_package_id",
        "date", "state", "write_date",
    ),
    "stock.picking.batch": ("state", "picking_type_id", "company_id", "picking_ids", "create_date", "create_uid", "write_date"),
    "stock.picking": ("batch_id", "date_deadline"),
    "purchase.order.line": ("price_unit", "discount", "qty_received_method"),
    "stock.location": ("location_id", "posx", "posy", "posz", "write_date"),
    "stock.warehouse": ("lot_stock_id",),
}
#: what a version may lack of WAREHOUSE_FIELDS: a purchase line's discount (before 17), a location's place (from 19)
MAY_LACK = ("discount", "posx", "posy", "posz")
#: the version whose end migration gives an installed database the warehouse (spec 481 P4)
MIGRATION_P4 = "14.0.1.5.0"
#: the version whose end migration keeps the reader's history to messages it may read (329 §9 item 20)
MIGRATION_HISTORY = "14.0.1.6.0"
#: the version whose end migration keeps the daily sync running (329 D3)
MIGRATION_CRON = "14.0.1.8.0"
#: DT-620c: a reorder rule as the stock pass reads it (``domains.ts``): ids and quantities, and whether the company keeps it
ORDERPOINT_FIELDS = ("product_id", "location_id", "product_min_qty", "product_max_qty", "active", "trigger")
#: the version whose end migration gives an installed database the reorder rules (DT-620c)
MIGRATION_ORDERPOINT = "14.0.1.9.0"
#: status changes enough to pass Odoo 20's 10,000 messages (``MAX_SEARCH_LIMIT``, which 14 to 19 do not have)
MANY = 10_100


@tagged("post_install", "-at_install")
class TestDatlayConnector(TransactionCase):
    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("web.base.url", "https://odoo.example.com")
        self.posts = []

        def fake_post(path, payload, timeout=None):
            self.posts.append((path, payload))
            if path.endswith("/lookup"):
                return 200, {"tenant": "Acme", "owner": "owner@acme.example", "expiresAt": "2026-11-05T10:00:00Z"}
            if path.endswith("/register"):
                return 202, {"state": "registered"}
            return 200, {"connectionId": 1}

        patcher = patch(POST, side_effect=fake_post)
        self.post = patcher.start()
        self.addCleanup(patcher.stop)
        # what the module leaves for after the commit is kept here and delivered by _sent(), in this test's cursor
        # (a TransactionCase never commits, and a cursor of its own would not see the test's rows)
        self.pending = []
        pending = self.pending

        def later(conn, path, payload, what, extra):
            pending.append((conn, path, payload, what, extra))

        hold = patch.object(type(self.env["datlay.connector"]), "_send_after_commit", autospec=True, side_effect=later)
        hold.start()
        self.addCleanup(hold.stop)
        self.connector = self.env["datlay.connector"]
        self.keys = self.env["res.users.apikeys"].sudo()

    def _wizard(self, kind="administrator"):
        wizard = self.env["datlay.connect.wizard"].create({"code": "ABCD-EFGH", "reader_kind": kind})
        wizard.action_lookup()
        return wizard

    def _deliver(self):
        """the posts the module left for after the commit, sent now as the commit would"""
        while self.pending:
            conn, path, payload, what, extra = self.pending.pop(0)
            conn._deliver(path, payload, what, extra)

    def _sent(self, path):
        self._deliver()
        return [p for (pp, p) in self.posts if pp == path]

    # -------------------------------------------------------------- TC-329-01, 02

    def test_01_the_code_shows_the_tenant_before_anything_is_made(self):
        keys_before = self.keys.search_count([])
        wizard = self._wizard()
        self.assertEqual(wizard.step, "confirm")
        self.assertEqual((wizard.tenant, wizard.owner), ("Acme", "owner@acme.example"))
        self.assertEqual(self.keys.search_count([]), keys_before)
        self.assertFalse(self.env["res.users"].with_context(active_test=False).search([("login", "=", dc.READER_LOGIN)]))
        self.assertEqual([p for p, _ in self.posts], ["/datlay/odoo/connect/lookup"])

    def test_02_no_address_but_datlays(self):
        response = MagicMock()
        response.status = 200
        response.read.return_value = json.dumps({"tenant": "Acme"}).encode()
        response.__enter__.return_value = response
        # the real _post (taken before the patch): the address is the constant and nothing else
        with patch("odoo.addons.datlay_connector.models.datlay_connector.urlrequest.urlopen", return_value=response) as urlopen:
            status, answer = REAL_POST("/datlay/odoo/connect/lookup", {"code": "X"})
        self.assertEqual((status, answer), (200, {"tenant": "Acme"}))
        req = urlopen.call_args[0][0]
        self.assertEqual(req.full_url, "https://connect.datlay.io/datlay/odoo/connect/lookup")
        self.assertNotIn("datlay_connector.endpoint", self.env["ir.config_parameter"].sudo().search([]).mapped("key"))

    def test_03_an_unknown_code_makes_nothing(self):
        self.post.side_effect = lambda path, payload, *timeout: (404, {"error": "This code is not open"})
        wizard = self.env["datlay.connect.wizard"].create({"code": "WRONG"})
        with self.assertRaises(UserError):
            wizard.action_lookup()
        with self.assertRaises(UserError):
            wizard.action_connect()

    def test_04_an_administrators_key_named_datlay_is_posted_after_the_commit(self):
        wizard = self._wizard()
        wizard.action_connect()
        mine = self.keys.search([("user_id", "=", self.env.uid), ("name", "=", dc.KEY_NAME)])
        self.assertEqual(len(mine), 1)
        # nothing has left before the commit
        self.assertEqual([p for p, _ in self.posts], ["/datlay/odoo/connect/lookup"])
        (payload,) = self._sent("/datlay/odoo/connect/register")
        self.assertEqual(payload["code"], "ABCD-EFGH")
        self.assertEqual(payload["url"], "https://odoo.example.com")
        self.assertEqual(payload["database"], self.env.cr.dbname)
        self.assertEqual(payload["login"], self.env.user.login)
        self.assertEqual(payload["reader"], "administrator")
        self.assertRegex(payload["key"], r"^[0-9a-f]{40}$")
        self.assertRegex(payload["renewSecret"], r"^[0-9a-f]{64}$")
        self.assertEqual(payload["uuid"], self.env["ir.config_parameter"].sudo().get_param("database.uuid"))
        conn = self.connector._get()
        self.assertEqual(conn.state, "sent")
        self.assertEqual(conn.renew_secret, payload["renewSecret"])

    def test_05_connecting_again_deletes_the_key_it_issued_before(self):
        self._wizard().action_connect()
        first = self.keys.search([("user_id", "=", self.env.uid), ("name", "=", dc.KEY_NAME)])
        self._wizard().action_connect()
        now = self.keys.search([("user_id", "=", self.env.uid), ("name", "=", dc.KEY_NAME)])
        self.assertEqual(len(now), 1)
        self.assertNotEqual(now, first)
        self.assertEqual(self.env["datlay.connector.key"].search([]).mapped("apikey_id"), now)

    def test_06_a_plain_address_is_refused_before_a_key_is_made(self):
        self.env["ir.config_parameter"].sudo().set_param("web.base.url", "http://odoo.example.com")
        wizard = self._wizard()
        keys_before = self.keys.search_count([])
        with self.assertRaises(UserError):
            wizard.action_connect()
        self.assertEqual(self.keys.search_count([]), keys_before)

    def test_07_only_an_administrator_connects(self):
        clerk = new_test_user(self.env, login="datlay_clerk", groups="base.group_user")
        with self.assertRaises(AccessError):
            self.connector.with_user(clerk)._connect("X", "administrator", "Acme", "o@a.example")

    def test_08_the_post_waits_for_the_commit(self):
        conn = self.connector._get()
        before = len(self.env.cr.postcommit._funcs)
        REAL_SEND(conn, "/datlay/odoo/connect/register", {"code": "X"}, "register", {})
        self.assertEqual(len(self.env.cr.postcommit._funcs), before + 1)
        self.assertEqual(self.posts, [])
        self.env.cr.postcommit.clear()

    # -------------------------------------------------------------- the Datlay reader (TC-329-08)

    def _reader(self):
        self._wizard("dedicated").action_connect()
        return self.env["res.users"].search([("login", "=", dc.READER_LOGIN)])

    def test_10_the_reader_is_made_internal_in_its_group_alone_with_its_key(self):
        reader = self._reader()
        self.assertTrue(reader)
        self.assertFalse(reader.share)
        # to 18 groups_id holds the implied groups too: an internal user's own, and the reader's group, nothing more
        user = self.env.ref("base.group_user")
        reader_group = self.env.ref("datlay_connector.group_reader")
        # Odoo puts a user of several companies in "multi-company" by itself; it gives no right on a document
        multi = self.env.ref("base.group_multi_company")
        expected = user | user.trans_implied_ids | reader_group | reader_group.trans_implied_ids | multi
        extra = reader.groups_id - expected
        self.assertFalse(extra, "groups beyond an internal user's and the reader's: %s" % list(extra.get_external_id().values()))
        self.assertEqual(reader.company_ids, self.env["res.company"].search([]))
        key = self.keys.search([("user_id", "=", reader.id), ("name", "=", dc.KEY_NAME)])
        self.assertEqual(len(key), 1)
        (payload,) = self._sent("/datlay/odoo/connect/register")
        self.assertEqual((payload["login"], payload["reader"]), (dc.READER_LOGIN, "dedicated"))
        self.assertEqual(self.connector._get().reader_user_id, reader)

    def test_11_the_reader_reads_the_documents_and_cannot_change_them(self):
        reader = self._reader()
        present = [m for m in DOCUMENTS + LINES if m in self.env]
        for model in present:
            records = self.env[model].with_user(reader)
            self.assertTrue(records.check_access_rights("read", raise_exception=False), model)
            # project_todo (installed with project from 17) gives every internal user its own to-dos: a task's write
            # right is every internal user's, the reader's group adds none (test_15)
            if model in EVERY_USER_WRITES:
                continue
            for operation in ("write", "create", "unlink"):
                self.assertFalse(records.check_access_rights(operation, raise_exception=False), "%s %s" % (model, operation))
        for model in ("mail.tracking.value", "res.users.apikeys", "ir.model.fields") + tuple(m for m in TABLES if m in self.env):
            self.assertTrue(self.env[model].with_user(reader).check_access_rights("read", raise_exception=False), model)

    def test_12_the_reader_reads_the_history_of_d5s_documents_only(self):
        reader = self._reader()
        partner = self.env["res.partner"].create({"name": "Somebody"})
        message = self.env["mail.message"].sudo().create({"model": "res.partner", "res_id": partner.id, "message_type": "notification"})
        name_field = self.env["ir.model.fields"]._get("res.partner", "name")
        hidden = self.env["mail.tracking.value"].sudo().create({
            "field_desc": "Datlay test", "field": name_field.id, "mail_message_id": message.id, "old_value_char": "a", "new_value_char": "b",
        })
        seen = self.env["mail.tracking.value"].with_user(reader).search([("id", "=", hidden.id)])
        self.assertFalse(seen)
        self.assertFalse(self.env["mail.message"].with_user(reader).search([("id", "=", message.id)]))
        if "sale.order" in self.env:
            order = self.env["sale.order"].create({"partner_id": partner.id})
            msg = self.env["mail.message"].sudo().create({"model": "sale.order", "res_id": order.id, "message_type": "notification"})
            state = self.env["ir.model.fields"]._get("sale.order", "state")
            shown = self.env["mail.tracking.value"].sudo().create({
                "field_desc": "Datlay test", "field": state.id, "mail_message_id": msg.id, "old_value_char": "draft", "new_value_char": "sale",
            })
            self.assertEqual(self.env["mail.tracking.value"].with_user(reader).search([("id", "=", shown.id)]), shown)

    def test_13_the_rules_keep_payroll_and_miscellaneous_journals_out(self):
        self._reader()
        if "account.move" not in self.env:
            self.skipTest("accounting is not installed")
        rules = self.env["ir.rule"].search([("name", "=like", dc.RULE_PREFIX + "%")])
        by_model = {r.model_id.model: r for r in rules}
        for model in ("account.move", "account.move.line", "account.payment", "account.partial.reconcile"):
            self.assertIn(model, by_model)
            self.assertNotIn("general", by_model[model].domain_force)
            self.assertIn("journal_id.type", by_model[model].domain_force)
            self.assertEqual(by_model[model].groups, self.env.ref("datlay_connector.group_reader"))

    def _tracked(self, record, name, old="New", new="Done"):
        """one status change of ``record``: a message of its own with one tracked value, made by the administrator"""
        message = self.env["mail.message"].sudo().create({"model": record._name, "res_id": record.id, "message_type": "notification"})
        return self.env["mail.tracking.value"].sudo().create({
            "field_desc": "Datlay test", "field": self.env["ir.model.fields"]._get(record._name, name).id,
            "mail_message_id": message.id,
            "old_value_char": old,
            "new_value_char": new,
        })

    def test_19_the_reader_reads_no_history_of_a_document_it_cannot_read(self):
        """329b review, 329 §9 item 20 on 14.0: a tracked value is read through its message, and a message through its
        document (the reader's rule names ``datlay_message_readable``, as 20.0's names ``("mail_message_id", "access",
        "read")``): a private task's stage stays hidden, however it is asked"""
        if "project.task" not in self.env:
            self.skipTest("projects are not installed")
        reader = self._reader()
        project = self.env["project.project"].create({"name": "Datlay Seen"})
        seen = self.env["project.task"].create({"name": "In a project", "project_id": project.id})
        hidden = self.env["project.task"].create({"name": "A person's own", "project_id": False})
        self.assertFalse(self.env["project.task"].with_user(reader).search([("id", "=", hidden.id)]))
        values = {task: self._tracked(task, "stage_id") for task in (seen, hidden)}
        Tracking = self.env["mail.tracking.value"].with_user(reader)
        self.assertEqual(Tracking.search([("id", "=", values[seen].id)]), values[seen])
        self.assertFalse(Tracking.search([("id", "=", values[hidden].id)]))
        self.assertFalse(self.env["mail.message"].with_user(reader).search([("model", "=", "project.task"), ("res_id", "=", hidden.id)]))
        # a group rule holds on every way in, not only a search: by id, counted and grouped
        both = values[seen] | values[hidden]
        self.assertEqual(Tracking.search_count([("id", "in", both.ids)]), 1)
        self.assertEqual(Tracking.browse(values[seen].id).read(["new_value_char"])[0]["new_value_char"], "Done")
        with self.assertRaises(AccessError):
            Tracking.browse(values[hidden].id).read(["new_value_char"])
        self.assertEqual(Tracking.read_group([("id", "in", both.ids)], ["field"], ["field"])[0]["field_count"], 1)
        # the rule's field read as a value, as an export of every field asks it
        self.assertTrue(Tracking.browse(values[seen].id).datlay_message_readable)
        # the platform's two scopes of the history, by the message's model and by the tracked field's
        for scope in ("mail_message_id.model", "field.model"):
            rows = Tracking.search_read([(scope, "in", list(dc.HISTORY_OF)), ("id", "in", both.ids)], ["new_value_char"])
            self.assertEqual([row["id"] for row in rows], values[seen].ids, scope)
        # nobody else is bound: the administrator reads both
        self.assertEqual(self.env["mail.tracking.value"].search([("id", "in", both.ids)]), both)

    def test_19b_a_value_computed_for_another_user_is_never_the_readers(self):
        """/code-review 2026-11-22: ``datlay_message_readable`` is the current user's (``depends_context("uid")``). A
        value computed for the administrator earlier in the same transaction is never served to the reader's access
        check, whichever way that check reads the rule's field"""
        if "project.task" not in self.env:
            self.skipTest("projects are not installed")
        reader = self._reader()
        admin = self.env.ref("base.user_admin")
        hidden = self.env["project.task"].create({"name": "The administrator's own", "project_id": False, "user_id": admin.id})
        value = self._tracked(hidden, "stage_id")
        # the administrator reads its own private task's history first: True, now in the transaction's cache
        self.assertTrue(value.with_user(admin).datlay_message_readable)
        Tracking = self.env["mail.tracking.value"].with_user(reader)
        self.assertFalse(self.env["project.task"].with_user(reader).search([("id", "=", hidden.id)]))
        self.assertFalse(Tracking.search([("id", "=", value.id)]))
        with self.assertRaises(AccessError):
            Tracking.browse(value.id).read(["new_value_char"])
        # and the other way: the reader's False is never the administrator's
        self.assertTrue(value.with_user(admin).datlay_message_readable)

    def test_21_the_history_follows_each_documents_own_rules(self):
        """329 §9 item 20: whether a tracked value is read is its document's question, as Odoo asks it of a message: a
        payroll or miscellaneous entry's posting stays hidden (the reader's journal rule), a lost deal's stays read
        (an archived document is still the reader's, as its message is)"""
        reader = self._reader()
        Tracking = self.env["mail.tracking.value"].with_user(reader)
        if "account.move" in self.env:
            payroll = self.env["account.journal"].create({"name": "Datlay Payroll", "type": "general", "code": "DLPY"})
            sales = self.env["account.journal"].create({"name": "Datlay Sales", "type": "sale", "code": "DLSL"})
            entry = self.env["account.move"].create({"move_type": "entry", "journal_id": payroll.id})
            invoice = self.env["account.move"].create({"move_type": "entry", "journal_id": sales.id})
            self.assertFalse(self.env["account.move"].with_user(reader).search([("id", "=", entry.id)]))
            self.assertEqual(self.env["account.move"].with_user(reader).search([("id", "=", invoice.id)]), invoice)
            self.assertFalse(Tracking.search([("id", "=", self._tracked(entry, "state", "draft", "posted").id)]))
            shown = self._tracked(invoice, "state", "draft", "posted")
            self.assertEqual(Tracking.search([("id", "=", shown.id)]), shown)
        if "crm.lead" in self.env:
            lead = self.env["crm.lead"].create({"name": "Datlay Lost"})
            lead.active = False
            self.assertEqual(self.env["crm.lead"].with_user(reader).with_context(active_test=False).search([("id", "=", lead.id)]), lead)
            lost = self._tracked(lead, "active", "True", "False")
            self.assertEqual(Tracking.search([("id", "=", lost.id)]), lost)

    def test_14_a_company_made_later_joins_the_reader(self):
        reader = self._reader()
        company = self.env["res.company"].create({"name": "Later Ltd"})
        self.assertIn(company, reader.company_ids)

    def test_15_the_group_never_gets_a_write_right(self):
        self._reader()
        group = self.env.ref("datlay_connector.group_reader")
        access = self.env["ir.model.access"].search([("group_id", "=", group.id)])
        self.assertTrue(access)
        self.assertFalse(access.filtered(lambda a: a.perm_write or a.perm_create or a.perm_unlink))
        # a write right given by hand is taken back by the next sync
        access[:1].perm_write = True
        self.connector._sync_reader_access()
        self.assertFalse(access.filtered(lambda a: a.perm_write))

    # -------------------------------------------------------------- D9

    def test_20_who_holds_a_key_the_module_did_not_issue(self):
        reader = self._reader()
        clerk = new_test_user(self.env, login="datlay_clerk2", groups="base.group_user")
        self.connector._generate_key(clerk, False)
        out = self.connector.with_user(reader).datlay_users_with_keys([clerk.id, reader.id, self.env.uid])
        self.assertEqual(out, [clerk.id])
        with self.assertRaises(AccessError):
            self.connector.with_user(clerk).datlay_users_with_keys([clerk.id])

    # -------------------------------------------------------------- renewal

    def test_30_renewal_replaces_the_key_only_once_datlay_took_it(self):
        self._wizard().action_connect()
        self._sent("/datlay/odoo/connect/register")
        conn = self.connector._get()
        old_secret = conn.renew_secret
        old = self.keys.search([("user_id", "=", self.env.uid), ("name", "=", dc.KEY_NAME)])
        conn.action_renew()
        (payload,) = self._sent("/datlay/odoo/connect/renew")
        self.assertEqual(payload["renewSecret"], old_secret)
        self.assertNotEqual(payload["nextRenewSecret"], old_secret)
        now = self.keys.search([("user_id", "=", self.env.uid), ("name", "=", dc.KEY_NAME)])
        self.assertEqual(len(now), 1)
        self.assertNotEqual(now, old)
        self.assertEqual(conn.renew_secret, payload["nextRenewSecret"])
        self.assertEqual(conn.state, "connected")

    def test_31_a_refused_renewal_keeps_the_working_key(self):
        self._wizard().action_connect()
        self._sent("/datlay/odoo/connect/register")
        conn = self.connector._get()
        old_secret = conn.renew_secret
        old = self.keys.search([("user_id", "=", self.env.uid), ("name", "=", dc.KEY_NAME)])
        self.post.side_effect = lambda path, payload, *timeout: (403, {"error": "the renewal secret does not match"})
        conn.action_renew()
        self._deliver()
        self.assertEqual(self.keys.search([("user_id", "=", self.env.uid), ("name", "=", dc.KEY_NAME)]), old)
        self.assertEqual(conn.renew_secret, old_secret)
        self.assertIn("does not match", conn.last_answer)

    def test_32_a_renewal_whose_answer_was_lost_is_settled_by_the_next(self):
        self._wizard().action_connect()
        self._sent("/datlay/odoo/connect/register")
        conn = self.connector._get()
        first_secret = conn.renew_secret
        self.post.side_effect = lambda path, payload, *timeout: (0, {"error": "timed out"})
        conn.action_renew()
        self._deliver()
        lost_next = conn.renew_secret_pending
        self.assertTrue(lost_next)
        self.assertEqual(conn.renew_secret, first_secret)
        self.assertEqual(len(self.keys.search([("user_id", "=", self.env.uid), ("name", "=", dc.KEY_NAME)])), 2)
        # Datlay had taken the lost one: the current secret is refused, the pending one is Datlay's
        tried = []

        def datlay(path, payload, timeout=None):
            tried.append(payload["renewSecret"])
            if payload["renewSecret"] == lost_next:
                return 200, {"connectionId": 1}
            return 422, {"refusal": "renew", "error": "the renewal secret does not match"}

        self.post.side_effect = datlay
        conn.action_renew()
        self._deliver()
        self.assertEqual(tried, [first_secret, lost_next])
        self.assertEqual(len(self.keys.search([("user_id", "=", self.env.uid), ("name", "=", dc.KEY_NAME)])), 1)
        self.assertFalse(conn.renew_secret_pending)
        self.assertEqual(conn.state, "connected")

    def test_33_renewal_is_offered_only_to_a_connection_datlay_took(self):
        self.post.side_effect = lambda path, payload, *timeout: (
            (200, {"tenant": "Acme", "owner": "o@a.example"}) if path.endswith("/lookup") else (503, {"error": "not queued"})
        )
        self._wizard().action_connect()
        self._deliver()
        conn = self.connector._get()
        self.assertEqual(conn.state, "failed")
        # the key it issued for the refused post is gone
        self.assertFalse(self.keys.search([("user_id", "=", self.env.uid), ("name", "=", dc.KEY_NAME)]))
        with self.assertRaises(UserError):
            conn.action_renew()

    def test_34_an_answer_that_is_not_a_json_object_is_text(self):
        self.assertEqual(dc._answer("<html>maintenance</html>"), {"error": "<html>maintenance</html>"})
        self.assertEqual(dc._answer("[1, 2]"), {"error": "[1, 2]"})
        self.assertEqual(dc._answer('{"tenant": "Acme"}'), {"tenant": "Acme"})

    def test_16_the_reader_sees_no_message_body_and_no_attachment(self):
        reader = self._reader()
        partner = self.env["res.partner"].create({"name": "Customer"})
        target = partner
        if "sale.order" in self.env:
            target = self.env["sale.order"].create({"partner_id": partner.id})
        chatter = self.env["mail.message"].sudo().create({
            "model": target._name, "res_id": target.id, "message_type": "comment", "body": "<p>the price we agreed</p>",
        })
        attachment = self.env["ir.attachment"].sudo().create({
            "name": "invoice.pdf", "res_model": target._name, "res_id": target.id, "raw": b"%PDF-1.4",
        })
        self.assertFalse(self.env["mail.message"].with_user(reader).search([("id", "=", chatter.id)]))
        self.assertFalse(self.env["ir.attachment"].with_user(reader).search([("id", "=", attachment.id)]))

    def test_18_the_reader_reads_no_employee_contract_or_payslip(self):
        reader = self._reader()
        present = [m for m in dc.NEVER_READ if m in self.env]
        if not present:
            self.skipTest("no HR app installed")
        for model in present:
            # no access at all, or nothing found: either way nothing is read
            try:
                found = self.env[model].with_user(reader).search([])
            except AccessError:
                found = self.env[model]
            self.assertFalse(found, model)

    def test_17_a_reader_brought_back_is_archived_again_on_uninstall(self):
        reader = self._reader()
        reader.active = False
        self.connector._get().reader_user_id = False
        self._wizard("dedicated").action_connect()
        self.assertTrue(reader.active)
        self.assertEqual(self.connector._get().reader_user_id, reader)

    # -------------------------------------------------------------- spec 453: making and services

    def test_50_the_reader_reads_every_projects_tasks_and_no_private_one(self):
        if "project.task" not in self.env:
            self.skipTest("projects are not installed")
        reader = self._reader()
        clerk = new_test_user(self.env, login="datlay_clerk4", groups="base.group_user")
        hidden = self.env["project.project"].create({"name": "Followers only", "privacy_visibility": "followers"})
        task = self.env["project.task"].create({"name": "Work", "project_id": hidden.id})
        # a private task has no project: a person's own note
        private = self.env["project.task"].create({"name": "Mine", "user_id": clerk.id})
        self.assertFalse(private.project_id)
        tasks = self.env["project.task"].with_user(reader)
        self.assertEqual(tasks.search([("id", "=", task.id)]), task)
        self.assertFalse(tasks.search([("id", "=", private.id)]))
        self.assertEqual(self.env["project.project"].with_user(reader).search([("id", "=", hidden.id)]), hidden)

    def test_51_the_reader_sees_no_persons_own_stage(self):
        if "project.task.type" not in self.env or "user_id" not in self.env["project.task.type"]._fields:
            self.skipTest("no personal stages")
        reader = self._reader()
        clerk = new_test_user(self.env, login="datlay_clerk5", groups="base.group_user")
        personal = self.env["project.task.type"].create({"name": "My own", "user_id": clerk.id})
        # a stage made outside a project is its maker's own (Odoo's default): a project's stage is shared
        project = self.env["project.project"].create({"name": "Shared stages"})
        shared = self.env["project.task.type"].create({"name": "Shared", "project_ids": [(6, 0, [project.id])]})
        self.assertFalse(shared.user_id)
        stages = self.env["project.task.type"].with_user(reader)
        self.assertFalse(stages.search([("id", "=", personal.id)]))
        self.assertEqual(stages.search([("id", "=", shared.id)]), shared)

    def test_52_the_reader_reads_no_timesheet_line(self):
        if "account.analytic.line" not in self.env:
            self.skipTest("analytic accounting is not installed")
        reader = self._reader()
        # to 15 an analytic account has no plan
        account = self.env["account.analytic.account"].create({"name": "Datlay test"})
        line = self.env["account.analytic.line"].create({"name": "Two hours", "account_id": account.id, "unit_amount": 2})
        try:
            found = self.env["account.analytic.line"].with_user(reader).search([("id", "=", line.id)])
        except AccessError:
            found = self.env["account.analytic.line"]
        self.assertFalse(found)

    def test_53_the_reader_reads_an_mo_and_its_history(self):
        if "mrp.production" not in self.env:
            self.skipTest("manufacturing is not installed")
        reader = self._reader()
        product = self.env["product.product"].create({"name": "Table", "type": "consu"})
        mo = self.env["mrp.production"].create({"product_id": product.id, "product_qty": 1, "product_uom_id": product.uom_id.id})
        self.assertEqual(self.env["mrp.production"].with_user(reader).search([("id", "=", mo.id)]), mo)
        message = self.env["mail.message"].sudo().create({"model": "mrp.production", "res_id": mo.id, "message_type": "notification"})
        for name, old, new in (("state", "draft", "confirmed"), ("reservation_state", "confirmed", "assigned")):
            field = self.env["ir.model.fields"]._get("mrp.production", name)
            value = self.env["mail.tracking.value"].sudo().create({
                "field_desc": "Datlay test", "field": field.id, "mail_message_id": message.id, "old_value_char": old, "new_value_char": new,
            })
            self.assertEqual(self.env["mail.tracking.value"].with_user(reader).search([("id", "=", value.id)]), value, name)

    def test_54_the_reader_finds_an_mos_order_through_the_move_it_was_made_for(self):
        """Spec 453c: to 18 an MO's own procurement group names no order; the move it was made for does, by its group
        (an order's delivery here), and the reader reads that link, the group's order and a group's MOs, ids only."""
        if "mrp.production" not in self.env or "sale_id" not in self.env["procurement.group"]._fields:
            self.skipTest("manufacturing or sales with inventory is not installed")
        reader = self._reader()
        product = self.env["product.product"].create({"name": "Table", "type": "consu"})
        order = self.env["sale.order"].create({"partner_id": self.env["res.partner"].create({"name": "Buyer"}).id})
        group = self.env["procurement.group"].create({"name": order.name, "sale_id": order.id})
        own = self.env["procurement.group"].create({"name": "Its own group"})
        mo = self.env["mrp.production"].create({
            "product_id": product.id, "product_qty": 1, "product_uom_id": product.uom_id.id, "procurement_group_id": own.id,
        })
        move = self.env["stock.move"].create({
            "name": "Table",
            "product_id": product.id,
            "product_uom_qty": 1,
            "product_uom": product.uom_id.id,
            "location_id": self.env.ref("stock.stock_location_stock").id,
            "location_dest_id": self.env.ref("stock.stock_location_customers").id,
            "group_id": group.id,
            "created_production_id": mo.id,
        })
        moves = self.env["stock.move"].with_user(reader)
        self.assertFalse(moves.check_access_rights("write", raise_exception=False))
        found = self._ids_read(moves, [("created_production_id", "=", mo.id)], ["created_production_id", "group_id"])
        self.assertEqual(found, [{"id": move.id, "created_production_id": mo.id, "group_id": group.id}])
        # a group's MOs, as Datlay finds an MO's backorders and a component's parent
        self.assertEqual(self.env["mrp.production"].with_user(reader).search([("procurement_group_id", "=", own.id)]), mo)
        groups = self._ids_read(self.env["procurement.group"].with_user(reader), [("id", "=", group.id)], ["sale_id"])
        self.assertEqual(groups, [{"id": group.id, "sale_id": order.id}])

    # -------------------------------------------------------------- 329 §9 items 20, 21: a database of many messages

    def _bulk_history(self, record, field, count):
        """``count`` status changes of ``record``, each a message of its own with one tracked value, written in one
        statement (the ORM takes minutes for that many), by the administrator: never the reader's own messages"""
        self.env["base"].flush()
        self.env.cr.execute(
            """
            WITH message AS (
                INSERT INTO mail_message (model, res_id, message_type, author_id, date,
                                          create_uid, create_date, write_uid, write_date)
                SELECT %(model)s, %(res_id)s, 'notification', %(author)s, %(now)s, %(uid)s, %(now)s, %(uid)s, %(now)s
                  FROM generate_series(1, %(count)s)
                RETURNING id
            )
            INSERT INTO mail_tracking_value (field, field_desc, mail_message_id, old_value_char, new_value_char,
                                             create_uid, create_date, write_uid, write_date)
            SELECT %(field)s, 'Datlay test', id, 'old', 'new', %(uid)s, %(now)s, %(uid)s, %(now)s FROM message
            RETURNING id
            """,
            dict(model=record._name, res_id=record.id, author=self.env.user.partner_id.id, uid=self.env.uid,
                 now=fields.Datetime.now(), count=count, field=field.id),
        )
        ids = sorted(row[0] for row in self.env.cr.fetchall())
        self.env["base"].invalidate_cache()
        return self.env["mail.tracking.value"].browse(ids)

    def test_60_the_history_is_read_on_a_database_of_many_messages(self):
        """20.0's test of a database past 10,000 messages, on 14: the reader's history rule asks each document model in
        SQL, so every search the platform sends reads the same rows on both of its scopes, all of them, and none of a
        document the reader cannot read (14 has no limit of its own on a message search)"""
        if "sale.order" not in self.env or "project.task" not in self.env:
            self.skipTest("sales or projects are not installed")
        reader = self._reader()
        since = fields.Datetime.now() - timedelta(minutes=1)
        order = self.env["sale.order"].create({"partner_id": self.env["res.partner"].create({"name": "Many"}).id})
        state = self.env["ir.model.fields"]._get("sale.order", "state")
        # the pages start where a run before them stopped: demo data (14 installs it) is history of its own
        before = max(self.env["mail.tracking.value"].search([], order="id desc", limit=1).ids or [0])
        shown = self._bulk_history(order, state, MANY)
        # a person's own task: its history never reaches the reader, however many messages are around it
        private = self.env["project.task"].create({"name": "Mine", "project_id": False})
        stage = self.env["ir.model.fields"]._get("project.task", "stage_id")
        hidden = self._bulk_history(private, stage, 3)
        Tracking = self.env["mail.tracking.value"].with_user(reader)
        asked = ["field", "old_value_char", "new_value_char", "mail_message_id", "create_date"]
        for scope in ("mail_message_id.model", "field.model"):
            with self.subTest(scope=scope):
                kept = [(scope, "in", list(dc.HISTORY_OF))]
                # the platform's first question: where the history starts
                self.assertTrue(Tracking.search_read(kept, ["create_date"], limit=1, order="id asc"))
                domain = kept + [("field", "in", [state.id, stage.id]), ("create_date", ">=", since)]
                # its pages, 500 rows each, by the tracking row's id
                read, cursor = [], before
                while True:
                    rows = Tracking.search_read(domain + [("id", ">", cursor)], asked, limit=500, order="id asc")
                    read += [row["id"] for row in rows]
                    if len(rows) < 500:
                        break
                    cursor = rows[-1]["id"]
                self.assertEqual(read, shown.ids)
                self.assertFalse(set(read) & set(hidden.ids))
                self.assertEqual(Tracking.search_count(domain + [("id", ">", before)]), MANY)
        # the messages of a page, by id, kept to D5's documents as the platform keeps them
        messages = shown[:200].mapped("mail_message_id") | hidden.mapped("mail_message_id")
        got = self.env["mail.message"].with_user(reader).search_read(
            [("model", "in", list(dc.HISTORY_OF)), ("id", "in", messages.ids)], ["model", "res_id", "author_id", "date"],
        )
        self.assertEqual(sorted(m["id"] for m in got), shown[:200].mapped("mail_message_id").ids)

    # -------------------------------------------------------------- spec 465b: the deadlines are read

    def _ids_read(self, records, domain, names, limit=None):
        """14's ``search_read`` takes no ``load``: a search, then a read with ``load=None``, as the platform reads 14"""
        return records.browse(records.search(domain, limit=limit).ids).read(list(names), load=None)

    def _reads_as_the_administrator(self, reader, records, names):
        """the reader reads these fields of these records, ids only (``load=None``), as the administrator does, by id.
        A search, then a read: to 16 a journal item's ``search_read`` takes no ``load``"""
        domain = [("id", "in", records.ids)]
        Model = self.env[records._name].with_user(reader)
        mine = sorted(Model.browse(Model.search(domain).ids).read(list(names), load=None), key=lambda row: row["id"])
        theirs = sorted(records.browse(records.search(domain).ids).read(list(names), load=None), key=lambda row: row["id"])
        self.assertEqual(mine, theirs, records._name)
        self.assertEqual([row["id"] for row in mine], sorted(records.ids), records._name)
        return mine

    def test_70_the_reader_reads_the_names_of_reasons_sources_and_teams(self):
        """Spec 465 D3: a deal's lost reason, a deal's or an order's source, a sales or a helpdesk team, by name"""
        reader = self._reader()
        clerk = new_test_user(self.env, login="datlay_clerk6", groups="base.group_user")
        present = [m for m in NAMES if m in self.env]
        if not present:
            self.skipTest("neither CRM nor Sales is installed")
        for model in present:
            record = self.env[model].create({"name": "Datlay %s" % model})
            self._reads_as_the_administrator(reader, record, ["name"])
            # the module gives no write right: the reader's are an internal user's (Odoo lets every one add a source)
            for operation in ("write", "create", "unlink"):
                self.assertEqual(
                    self.env[model].with_user(reader).check_access_rights(operation, raise_exception=False),
                    self.env[model].with_user(clerk).check_access_rights(operation, raise_exception=False),
                    "%s %s" % (model, operation),
                )
            if model != "utm.source":
                self.assertFalse(self.env[model].with_user(reader).check_access_rights("write", raise_exception=False), model)

    def test_71_the_reader_reads_the_external_ids_of_helpdesk_stages_only(self):
        """Spec 465 D8.2: Odoo's own Cancelled stage of helpdesk is known by its external id: the reader reads the
        external ids of helpdesk stages and of no other model; Odoo's own lookups and every other user are untouched"""
        reader = self._reader()
        Data = self.env["ir.model.data"]
        # a helpdesk stage's row, made here where helpdesk is not installed (a row names its model by name)
        stage = Data.create({"module": "datlay_test", "name": "a_stage", "model": "helpdesk.stage", "res_id": 1})
        theirs = Data.search([("module", "=", "base"), ("name", "in", ("main_partner", "main_company", "group_user"))])
        self.assertEqual(len(theirs), 3)
        mine = Data.with_user(reader)
        self.assertTrue(mine.check_access_rights("read", raise_exception=False))
        rows = mine.search_read([("id", "in", (stage | theirs).ids)], ["module", "name", "model", "res_id"])
        self.assertEqual(rows, [{"id": stage.id, "module": "datlay_test", "name": "a_stage", "model": "helpdesk.stage", "res_id": 1}])
        self.assertEqual(set(mine.search([]).mapped("model")), {"helpdesk.stage"})
        self.assertFalse(mine.search_count([("model", "=", "res.partner")]))
        with self.assertRaises(AccessError):
            theirs.with_user(reader).read(["name"])
        # 14 lets every internal user create an external id: the module gives the reader no right beyond an internal user's
        plain = new_test_user(self.env, login="datlay_plain7", groups="base.group_user")
        for operation in ("write", "create", "unlink"):
            self.assertEqual(
                mine.check_access_rights(operation, raise_exception=False),
                Data.with_user(plain).check_access_rights(operation, raise_exception=False),
                operation,
            )
        rule = self.env["ir.rule"].search([("name", "=", dc.RULE_PREFIX + "ir.model.data")])
        self.assertEqual(rule.groups, self.env.ref("datlay_connector.group_reader"))
        # Odoo's own lookup by external id reads the table itself, for the reader as before
        self.assertEqual(self.env(user=reader).ref("base.main_partner").id, self.env.ref("base.main_partner").id)
        if "helpdesk.stage" in self.env:
            # the row the platform asks for
            (row,) = mine.search_read([("module", "=", "helpdesk"), ("name", "=", "stage_cancelled")], ["model", "res_id"])
            self.assertEqual((row["model"], row["res_id"]), ("helpdesk.stage", self.env.ref("helpdesk.stage_cancelled").id))
        # the rule binds the reader alone: an administrator of access rights reads every row, an internal user none
        rights = new_test_user(self.env, login="datlay_rights", groups="base.group_user,base.group_erp_manager")
        self.assertEqual(Data.with_user(rights).search([("id", "in", theirs.ids)]), theirs)
        # 14 lets every internal user read the table: they are untouched, the rule binds the reader alone
        clerk = new_test_user(self.env, login="datlay_clerk7", groups="base.group_user")
        self.assertEqual(Data.with_user(clerk).search([("id", "in", theirs.ids)]), theirs)

    def test_72_the_reader_reads_the_deadlines_and_the_facts_beside_them(self):
        """Spec 465 D3: a document's deadline, its delivery, receipt and invoice status, its source and team, a deal's
        probability and lost reason, a ticket's priority and SLA verdict, a company's currency: each on this version"""
        reader = self._reader()
        for model, names in DEADLINE_FIELDS.items():
            if model not in self.env:
                continue
            fields = self.env[model]._fields
            missing = [n for n in names if n not in fields and not (n in WITH_INVENTORY and "stock.picking" not in self.env)]
            self.assertFalse(missing, "%s has no %s on this version" % (model, missing))
            # a field closed by its groups refuses the read itself, whatever the records
            self._ids_read(self.env[model].with_user(reader), [], [n for n in names if n in fields], limit=1)
        partner = self.env["res.partner"].create({"name": "Deadlines"})
        self._reads_as_the_administrator(reader, self.env.company, DEADLINE_FIELDS["res.company"])
        if "crm.lead" in self.env:
            lead = self.env["crm.lead"].create({
                "name": "Deal",
                "type": "opportunity",
                "partner_id": partner.id,
                "date_deadline": "2026-12-01",
                "probability": 40,
                "source_id": self.env["utm.source"].create({"name": "Datlay fair"}).id,
                "team_id": self.env["crm.team"].create({"name": "Datlay north"}).id,
                "lost_reason": self.env["crm.lost.reason"].create({"name": "Datlay too dear"}).id,
            })
            (row,) = self._reads_as_the_administrator(reader, lead, DEADLINE_FIELDS["crm.lead"])
            self.assertEqual(str(row["date_deadline"]), "2026-12-01")
            self.assertEqual((row["source_id"], row["team_id"], row["lost_reason"]), (lead.source_id.id, lead.team_id.id, lead.lost_reason.id))
        if "sale.order" in self.env:
            order = self.env["sale.order"].create({
                "partner_id": partner.id,
                "validity_date": "2026-12-01",
                "commitment_date": "2026-12-10 09:00:00",
                "source_id": self.env["utm.source"].create({"name": "Datlay web"}).id,
                "team_id": self.env["crm.team"].create({"name": "Datlay south"}).id,
            })
            names = [n for n in DEADLINE_FIELDS["sale.order"] if n in order._fields]
            (row,) = self._reads_as_the_administrator(reader, order, names)
            self.assertEqual((str(row["validity_date"]), row["source_id"], row["team_id"]), ("2026-12-01", order.source_id.id, order.team_id.id))
            self.assertTrue(row["commitment_date"])
        if "purchase.order" in self.env:
            purchase = self.env["purchase.order"].create({"partner_id": partner.id, "date_planned": "2026-12-05 09:00:00"})
            names = [n for n in DEADLINE_FIELDS["purchase.order"] if n in purchase._fields]
            self._reads_as_the_administrator(reader, purchase, names)
        journal = self.env["account.journal"].search([("type", "=", "sale"), ("company_id", "=", self.env.company.id)], limit=1) if "account.move" in self.env else None
        if journal:
            invoice = self.env["account.move"].create({
                "move_type": "out_invoice", "partner_id": partner.id, "journal_id": journal.id,
                "invoice_date": "2026-11-01", "invoice_date_due": "2026-12-01",
            })
            (row,) = self._reads_as_the_administrator(reader, invoice, DEADLINE_FIELDS["account.move"])
            self.assertTrue(row["invoice_date_due"])
        if "helpdesk.ticket" in self.env:
            team = self.env["helpdesk.team"].create({"name": "Support"})
            ticket = self.env["helpdesk.ticket"].create({"name": "Broken", "team_id": team.id, "priority": "2", "partner_id": partner.id})
            (row,) = self._reads_as_the_administrator(reader, ticket, DEADLINE_FIELDS["helpdesk.ticket"])
            self.assertEqual((row["team_id"], row["priority"]), (team.id, "2"))

    def test_73_the_reader_reads_the_purchase_behind_a_waiting_mo(self):
        """Spec 465 D14 (Alex 11-11): an MO's component move, its product as an id, its quantities and state, and the
        purchase line it was bought by, with that line's product id, quantities, expected arrival and state"""
        if "mrp.production" not in self.env or "created_purchase_line_id" not in self.env["stock.move"]._fields:
            self.skipTest("manufacturing or purchases with inventory is not installed")
        reader = self._reader()
        table = self.env["product.product"].create({"name": "Table", "type": "consu"})
        leg = self.env["product.product"].create({"name": "Leg", "type": "consu"})
        mo = self.env["mrp.production"].create({"product_id": table.id, "product_qty": 1, "product_uom_id": table.uom_id.id})
        purchase = self.env["purchase.order"].create({
            "partner_id": self.env["res.partner"].create({"name": "Vendor"}).id,
            "order_line": [(0, 0, {
                "product_id": leg.id, "product_qty": 4, "product_uom": leg.uom_id.id, "date_planned": "2026-12-01 09:00:00",
            })],
        })
        line = purchase.order_line
        move = self.env["stock.move"].create({
            "name": "Leg",
            "product_id": leg.id,
            "product_uom_qty": 4,
            "product_uom": leg.uom_id.id,
            "location_id": mo.location_src_id.id,
            "location_dest_id": mo.production_location_id.id,
            "raw_material_production_id": mo.id,
            "created_purchase_line_id": line.id,
        })
        moves = self.env["stock.move"].with_user(reader)
        self.assertFalse(moves.check_access_rights("write", raise_exception=False))
        (row,) = self._ids_read(moves, [("raw_material_production_id", "=", mo.id)], list(MOVE_FIELDS))
        self.assertEqual(row["id"], move.id)
        # the product as an id, never its name
        self.assertEqual(row["product_id"], leg.id)
        self.assertEqual((row["raw_material_production_id"], row["created_purchase_line_id"]), (mo.id, line.id))
        self.assertEqual((row["product_uom_qty"], row["quantity_done"], row["state"]), (4, 0, move.state))
        lines = self.env["purchase.order.line"].with_user(reader)
        self.assertFalse(lines.check_access_rights("write", raise_exception=False))
        (row,) = self._ids_read(lines, [("id", "=", line.id)], list(PURCHASE_LINE_FIELDS))
        self.assertEqual((row["product_id"], row["product_qty"], row["qty_received"], row["state"]), (leg.id, 4, 0, "draft"))
        self.assertEqual(row["date_planned"], line.date_planned)

    def test_74_an_update_gives_the_reader_the_new_rights_at_once(self):
        """the end migration of this version syncs the reader's rights: a database updated to it reads the new tables
        without waiting for the daily job (a base and mail module cannot see CRM or Helpdesk after its own update)"""
        reader = self._reader()
        group = self.env.ref("datlay_connector.group_reader")
        ir_model_data = self.env["ir.model"]._get_id("ir.model.data")
        self.env["ir.model.access"].search([("group_id", "=", group.id), ("model_id", "=", ir_model_data)]).unlink()
        self.env["ir.rule"].search([("name", "=", dc.RULE_PREFIX + "ir.model.data")]).unlink()
        # 14 lets every internal user read the table: without its rule the reader reads every external id
        self.assertTrue(self.env["ir.model.data"].with_user(reader).search_count([("model", "=", "res.partner")]))
        root = os.path.dirname(os.path.dirname(os.path.abspath(dc.__file__)))
        spec = importlib.util.spec_from_file_location("datlay_end_migrate", os.path.join(root, "migrations", MIGRATION, "end-migrate.py"))
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        script.migrate(self.env.cr, "14.0.1.2.0")
        self.env["base"].invalidate_cache()
        self.assertTrue(self.env["ir.model.data"].with_user(reader).check_access_rights("read", raise_exception=False))
        self.assertTrue(self.env["ir.rule"].search([("name", "=", dc.RULE_PREFIX + "ir.model.data")]))
        self.assertFalse(self.env["ir.model.data"].with_user(reader).search_count([("model", "=", "res.partner")]))

    def _delivered_order(self):
        """an order of two storable goods valued at 40 each, delivered to its customer: its line, its move, its layer"""
        product = self.env["product.product"].create({"name": "Margin goods", "type": "product", "standard_price": 40.0, "list_price": 100.0})
        stock = self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1).lot_stock_id
        self.env["stock.quant"]._update_available_quantity(product, stock, 5)
        order = self.env["sale.order"].create({
            "partner_id": self.env["res.partner"].create({"name": "Margin customer"}).id,
            "order_line": [(0, 0, {"product_id": product.id, "product_uom_qty": 2, "price_unit": 100.0})],
        })
        order.action_confirm()
        picking = order.picking_ids
        for move in picking.move_lines:
            move.quantity_done = move.product_uom_qty
        picking._action_done()
        return order, picking

    def test_80_the_reader_reads_what_the_margin_of_a_month_counts(self):
        """Spec 484 D2: a sale line's quantities, money, own cost and stored margin; a move to its customer, its sale line,
        day, locations, return and refund, transfer; the value the stock put on it, on its layer; a transfer's carrier
        price: each as the administrator reads it, ids and numbers only"""
        if "stock.valuation.layer" not in self.env or "purchase_price" not in self.env["sale.order.line"]._fields:
            self.skipTest("sales with inventory valuation and margins are not installed")
        reader = self._reader()
        for model, names in MARGIN_FIELDS.items():
            fields = self.env[model]._fields
            missing = [n for n in names if n not in fields and not (n == "carrier_price" and "delivery.carrier" not in self.env)]
            self.assertFalse(missing, "%s has no %s on this version" % (model, missing))
            # a field closed by its groups refuses the read itself, whatever the records
            self._ids_read(self.env[model].with_user(reader), [], [n for n in names if n in fields], limit=1)
        order, picking = self._delivered_order()
        (line,) = self._reads_as_the_administrator(reader, order.order_line, MARGIN_FIELDS["sale.order.line"])
        # to 15 the line's cost after the delivery is sale_stock_margin's own, from the delivery's valuation: read as the
        # administrator reads it (above), its value not asserted
        self.assertEqual((line["product_uom_qty"], line["qty_delivered"], line["price_subtotal"]), (2.0, 2.0, 200.0))
        (move,) = self._reads_as_the_administrator(reader, picking.move_lines, MARGIN_FIELDS["stock.move"])
        self.assertEqual((move["sale_line_id"], move["quantity_done"]), (order.order_line.id, 2.0))
        layers = self.env["stock.valuation.layer"].search([("stock_move_id", "in", picking.move_lines.ids)])
        self.assertTrue(layers)
        rows = self._reads_as_the_administrator(reader, layers, MARGIN_FIELDS["stock.valuation.layer"])
        self.assertEqual(sum(r["value"] for r in rows), -80.0)
        names = [n for n in MARGIN_FIELDS["stock.picking"] if n in picking._fields]
        (row,) = self._reads_as_the_administrator(reader, picking, names)
        self.assertEqual(row["sale_id"], order.id)

    def test_81_an_update_gives_the_reader_the_layers_at_once(self):
        """Spec 484a: the end migration of 14.0.1.4.0 gives a database updated to it the valuation layers at once"""
        if "stock.valuation.layer" not in self.env:
            self.skipTest("inventory valuation is not installed")
        reader = self._reader()
        group = self.env.ref("datlay_connector.group_reader")
        layers = self.env["ir.model"]._get_id("stock.valuation.layer")
        self.env["ir.model.access"].search([("group_id", "=", group.id), ("model_id", "=", layers)]).unlink()
        self.assertFalse(self.env["stock.valuation.layer"].with_user(reader).check_access_rights("read", raise_exception=False))
        root = os.path.dirname(os.path.dirname(os.path.abspath(dc.__file__)))
        spec = importlib.util.spec_from_file_location("datlay_end_migrate_484a", os.path.join(root, "migrations", MIGRATION, "end-migrate.py"))
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        script.migrate(self.env.cr, "14.0.1.3.0")
        self.env["base"].invalidate_cache()
        self.assertTrue(self.env["stock.valuation.layer"].with_user(reader).check_access_rights("read", raise_exception=False))
        self.assertFalse(self.env["stock.valuation.layer"].with_user(reader).check_access_rights("write", raise_exception=False))

    # -------------------------------------------------------------- uninstall (TC-329-01)

    def test_40_uninstall_deletes_its_keys_archives_its_reader_and_takes_its_rules(self):
        reader = self._reader()
        clerk = new_test_user(self.env, login="datlay_clerk3", groups="base.group_user")
        self.connector._generate_key(clerk, False)
        theirs = self.keys.search([("user_id", "=", clerk.id)])
        self.connector._uninstall_cleanup()
        self.assertFalse(self.keys.search([("user_id", "=", reader.id)]))
        self.assertTrue(theirs.exists(), "a key the module did not issue stays")
        self.assertFalse(reader.active)
        self.assertFalse(self.env["ir.rule"].with_context(active_test=False).search([("name", "=like", dc.RULE_PREFIX + "%")]))
        group = self.env.ref("datlay_connector.group_reader")
        self.assertFalse(self.env["ir.model.access"].search([("group_id", "=", group.id)]))


    def test_82_the_reader_reads_what_the_margins_cuts_and_ledger_read(self):
        """Spec 484b D7 and 484c D5: a product's category with its name, an order's customer's commercial partner, an
        account's code, name and kind, a posted journal item's account, balance, day and state: each as the administrator
        reads it. The module grants none of the product, the partner or the account (Odoo lets every internal user read
        them), and the journal items through its list, kept to the journals it reads"""
        if not self.env["account.journal"].search([("type", "=", "sale"), ("company_id", "=", self.env.company.id)], limit=1):
            self.skipTest("no sale journal: no chart of accounts on this database")
        reader = self._reader()
        category = self.env["product.category"].create({"name": "Cuts category"})
        product = self.env["product.product"].create({"name": "Cuts goods", "categ_id": category.id, "list_price": 100.0})
        # a category comes with its name, as the administrator reads it (a many2one's name is read by Odoo itself)
        domain = [("id", "=", product.id)]
        mine = self.env["product.product"].with_user(reader).search_read(domain, ["categ_id"])
        self.assertEqual(mine, product.search_read(domain, ["categ_id"]))
        self.assertEqual(mine[0]["categ_id"][0], category.id)
        company = self.env["res.partner"].create({"name": "Cuts company", "is_company": True})
        contact = self.env["res.partner"].create({"name": "Cuts contact", "parent_id": company.id})
        (row,) = self._reads_as_the_administrator(reader, contact, ["commercial_partner_id"])
        self.assertEqual(row["commercial_partner_id"], company.id)
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": contact.id,
            "invoice_line_ids": [(0, 0, {"product_id": product.id, "quantity": 1, "price_unit": 100.0})],
        })
        invoice.action_post()
        rows = self._reads_as_the_administrator(reader, invoice.line_ids, ["account_id", "balance", "date", "parent_state", "write_date"])
        self.assertTrue(all(r["parent_state"] == "posted" for r in rows))
        self.assertAlmostEqual(sum(r["balance"] for r in rows), 0.0, places=2)
        # to 15 an account's kind is its type's internal group (account_type from 16)
        accounts = self._reads_as_the_administrator(reader, invoice.line_ids.account_id, ["code", "name", "user_type_id", "internal_group"])
        self.assertIn("income", {a["internal_group"] for a in accounts})

    # -------------------------------------------------------------- spec 481 P4: the warehouse is read

    def _delivered_in_a_batch(self):
        """an order of two storable goods delivered from the stock, its transfer in a batch started then done (no batch
        where the database has none), each step's tracked values written as its own commit would write them (Odoo
        tracks no change of a record made in the same transaction)"""
        product = self.env["product.product"].create({"name": "Warehouse goods", "type": "product", "list_price": 10.0})
        stock = self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1).lot_stock_id
        self.env["stock.quant"]._update_available_quantity(product, stock, 5)
        order = self.env["sale.order"].create({
            "partner_id": self.env["res.partner"].create({"name": "Warehouse customer"}).id,
            "order_line": [(0, 0, {"product_id": product.id, "product_uom_qty": 2, "price_unit": 10.0})],
        })
        order.action_confirm()
        picking = order.picking_ids
        batch = None
        if "stock.picking.batch" in self.env:
            batch = self.env["stock.picking.batch"].create({"picking_ids": [(6, 0, picking.ids)]})
            self._as_committed()
            batch.action_confirm()
            self._as_committed()
        for move in picking.move_lines:
            move.quantity_done = move.product_uom_qty
        picking._action_done()
        self._as_committed()
        return product, picking, batch

    def _as_committed(self):
        """what a commit writes before it commits (the tracked values), written now in the test's transaction"""
        self.env["base"].flush()
        self.env.cr.precommit.run()

    def _present(self, model, names):
        """the fields of WAREHOUSE_FIELDS this version has; one it should have and lacks fails the test"""
        fields = self.env[model]._fields
        missing = [n for n in names if n not in fields and n not in MAY_LACK]
        self.assertFalse(missing, "%s has no %s on this version" % (model, missing))
        return [n for n in names if n in fields]

    def test_83_the_reader_reads_a_transfers_lines_and_its_batch(self):
        """Spec 481 D40: a transfer's lines (ids and quantities), its batch and the history of the batch's state, a
        transfer's deadline, a purchase line's price and how it is received, a location's parent and place, a warehouse's
        stock: each as the administrator reads it, never a lot's or a line's name"""
        if "sale.order" not in self.env or "purchase.order" not in self.env:
            self.skipTest("sales, purchases and inventory are not installed")
        reader = self._reader()
        product, picking, batch = self._delivered_in_a_batch()
        lines = self._reads_as_the_administrator(reader, picking.move_line_ids, self._present("stock.move.line", WAREHOUSE_FIELDS["stock.move.line"]))
        self.assertEqual(sum(row["qty_done"] for row in lines), 2.0)
        self.assertEqual({row["picking_id"] for row in lines}, {picking.id})
        (row,) = self._reads_as_the_administrator(reader, picking, self._present("stock.picking", WAREHOUSE_FIELDS["stock.picking"]))
        self.assertTrue(row["date_deadline"])
        warehouse = self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1)
        (row,) = self._reads_as_the_administrator(reader, warehouse, WAREHOUSE_FIELDS["stock.warehouse"])
        self.assertEqual(row["lot_stock_id"], warehouse.lot_stock_id.id)
        (row,) = self._reads_as_the_administrator(reader, warehouse.lot_stock_id, self._present("stock.location", WAREHOUSE_FIELDS["stock.location"]))
        self.assertEqual(row["location_id"], warehouse.view_location_id.id)
        purchase = self.env["purchase.order"].create({
            "partner_id": self.env["res.partner"].create({"name": "Warehouse vendor"}).id,
            "order_line": [(0, 0, {"product_id": product.id, "product_qty": 3, "price_unit": 7.0})],
        })
        (row,) = self._reads_as_the_administrator(reader, purchase.order_line, self._present("purchase.order.line", WAREHOUSE_FIELDS["purchase.order.line"]))
        self.assertEqual((row["price_unit"], row["qty_received_method"]), (7.0, "stock_moves"))
        if batch is None:
            return
        self.assertEqual(batch.state, "done")
        (row,) = self._reads_as_the_administrator(reader, batch, WAREHOUSE_FIELDS["stock.picking.batch"])
        self.assertEqual(row["picking_ids"], picking.ids)
        (row,) = self._reads_as_the_administrator(reader, picking, ["batch_id"])
        self.assertEqual(row["batch_id"], batch.id)
        # the batch's state is tracked: started (draft to in progress) and done, each read by the reader
        tracked = self.env["mail.tracking.value"].sudo().search([
            ("mail_message_id.model", "=", "stock.picking.batch"), ("mail_message_id.res_id", "=", batch.id), ("field.name", "=", "state"),
        ])
        self.assertEqual(len(tracked), 2)
        self.assertEqual(self.env["mail.tracking.value"].with_user(reader).search([("id", "in", tracked.ids)]), tracked)
        messages = tracked.mail_message_id
        self.assertEqual(self.env["mail.message"].with_user(reader).search([("id", "in", messages.ids)]), messages)

    def test_84_an_update_gives_the_reader_the_warehouse_at_once(self):
        """Spec 481 P4: the end migration of MIGRATION_P4 gives a database updated to it a transfer's lines, the batches
        and a batch's history at once (Inventory and its batches load after this base and mail module)"""
        reader = self._reader()
        group = self.env.ref("datlay_connector.group_reader")
        models = [m for m in ("stock.move.line", "stock.picking.batch") if m in self.env]
        if not models:
            self.skipTest("inventory is not installed")
        for model in models:
            self.env["ir.model.access"].search([("group_id", "=", group.id), ("model_id", "=", self.env["ir.model"]._get_id(model))]).unlink()
        history = self.env["ir.rule"].search([("name", "in", [dc.RULE_PREFIX + "mail.tracking.value", dc.RULE_PREFIX + "mail.message"])])
        self.assertEqual(len(history), 2)
        for rule in history:
            rule.domain_force = rule.domain_force.replace(", 'stock.picking.batch'", "")
        if "stock.picking.batch" in self.env:
            self.assertFalse(self.env["stock.picking.batch"].with_user(reader).check_access_rights("read", raise_exception=False))
        root = os.path.dirname(os.path.dirname(os.path.abspath(dc.__file__)))
        spec = importlib.util.spec_from_file_location("datlay_end_migrate_481p4", os.path.join(root, "migrations", MIGRATION_P4, "end-migrate.py"))
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        script.migrate(self.env.cr, "14.0.1.4.0")
        self.env["base"].invalidate_cache()
        for model in models:
            self.assertTrue(self.env[model].with_user(reader).check_access_rights("read", raise_exception=False), model)
        for rule in history:
            self.assertIn("'stock.picking.batch'", rule.domain_force)

    def test_85_an_update_keeps_the_readers_history_to_what_it_may_read_at_once(self):
        """329 §9 item 20: the end migration of MIGRATION_HISTORY gives a database updated to it the history rule that
        reads a tracked value only through a message the reader may read, without waiting for the daily job"""
        if "project.task" not in self.env:
            self.skipTest("projects are not installed")
        reader = self._reader()
        rule = self.env["ir.rule"].search([("name", "=", dc.RULE_PREFIX + "mail.tracking.value")])
        self.assertIn("datlay_message_readable", rule.domain_force)
        # the rule as 14.0.1.5.0 left it
        rule.domain_force = repr([("mail_message_id.model", "in", list(dc.HISTORY_OF)), ("field.name", "in", list(dc.STATUS_FIELDS))])
        value = self._tracked(self.env["project.task"].create({"name": "A person's own", "project_id": False}), "stage_id")
        Tracking = self.env["mail.tracking.value"].with_user(reader)
        self.assertEqual(Tracking.search([("id", "=", value.id)]), value)
        root = os.path.dirname(os.path.dirname(os.path.abspath(dc.__file__)))
        spec = importlib.util.spec_from_file_location("datlay_end_migrate_history", os.path.join(root, "migrations", MIGRATION_HISTORY, "end-migrate.py"))
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        script.migrate(self.env.cr, "14.0.1.5.0")
        self.env["base"].invalidate_cache()
        self.assertIn("datlay_message_readable", rule.domain_force)
        self.assertFalse(Tracking.search([("id", "=", value.id)]))

    def test_86_the_daily_sync_runs_every_day_and_an_update_wakes_a_spent_one(self):
        """329 D3: the reader's rights follow an app installed later every day, not once: to 17 a job without a number of
        calls runs once, so the module's job has no limit, and the end migration of MIGRATION_CRON wakes a job that
        spent its one call (the record is noupdate)"""
        cron = self.env.ref("datlay_connector.cron_sync_reader")
        self.assertEqual((cron.numbercall, cron.active), (-1, True))
        cron.write({"numbercall": 0, "active": False})
        root = os.path.dirname(os.path.dirname(os.path.abspath(dc.__file__)))
        spec = importlib.util.spec_from_file_location("datlay_end_migrate_cron", os.path.join(root, "migrations", MIGRATION_CRON, "end-migrate.py"))
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        script.migrate(self.env.cr, "14.0.1.7.0")
        self.env["base"].invalidate_cache()
        self.assertEqual((cron.numbercall, cron.active), (-1, True))

    def test_90_the_reader_reads_the_reorder_rules_the_stock_and_the_vendors_lead_times(self):
        """DT-620c: a reorder rule's product, place, limits and trigger, the stock on hand by product and place, a
        vendor's lead time: each as the administrator reads it. The module grants the reorder rules alone: Odoo opens them
        to Inventory's, Purchase's and Sales' users only, the quants and the vendors' lines to every internal user"""
        if "stock.warehouse.orderpoint" not in self.env or "product.supplierinfo" not in self.env:
            self.skipTest("inventory is not installed")
        reader = self._reader()
        warehouse = self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1)
        stock = warehouse.lot_stock_id
        product = self.env["product.product"].create({"name": "Reorder goods", "type": "product"})
        self.env["stock.quant"]._update_available_quantity(product, stock, 4)
        rule = self.env["stock.warehouse.orderpoint"].create({
            "product_id": product.id, "warehouse_id": warehouse.id, "location_id": stock.id, "product_min_qty": 5, "product_max_qty": 20,
        })
        (row,) = self._reads_as_the_administrator(reader, rule, ORDERPOINT_FIELDS)
        self.assertEqual(
            (row["product_id"], row["location_id"], row["product_min_qty"], row["product_max_qty"], row["trigger"]),
            (product.id, stock.id, 5.0, 20.0, "auto"),
        )
        quants = self.env["stock.quant"].search([("product_id", "=", product.id), ("location_id", "=", stock.id)])
        rows = self._reads_as_the_administrator(reader, quants, ("product_id", "location_id", "quantity", "reserved_quantity"))
        self.assertEqual(sum(r["quantity"] for r in rows), 4.0)
        # the vendor is ``name`` to 15 and ``partner_id`` from 16
        vendor = "partner_id" if "partner_id" in self.env["product.supplierinfo"]._fields else "name"
        info = self.env["product.supplierinfo"].create({
            vendor: self.env["res.partner"].create({"name": "Reorder vendor"}).id, "product_tmpl_id": product.product_tmpl_id.id, "delay": 9,
        })
        (row,) = self._reads_as_the_administrator(reader, info, ("product_tmpl_id", "product_id", vendor, "delay", "sequence", "date_start", "date_end"))
        self.assertEqual(row["delay"], 9)
        group = self.env.ref("datlay_connector.group_reader")
        granted = self.env["ir.model.access"].search([("group_id", "=", group.id)]).mapped("model_id.model")
        self.assertIn("stock.warehouse.orderpoint", granted)
        self.assertNotIn("stock.quant", granted)
        self.assertNotIn("product.supplierinfo", granted)

    def test_91_an_update_gives_the_reader_the_reorder_rules_at_once(self):
        """DT-620c: the end migration of MIGRATION_ORDERPOINT gives a database updated to it the reorder rules at once
        (Inventory loads after this base and mail module)"""
        if "stock.warehouse.orderpoint" not in self.env:
            self.skipTest("inventory is not installed")
        reader = self._reader()
        group = self.env.ref("datlay_connector.group_reader")
        model_id = self.env["ir.model"]._get_id("stock.warehouse.orderpoint")
        self.env["ir.model.access"].search([("group_id", "=", group.id), ("model_id", "=", model_id)]).unlink()
        self.assertFalse(self.env["stock.warehouse.orderpoint"].with_user(reader).check_access_rights("read", raise_exception=False))
        root = os.path.dirname(os.path.dirname(os.path.abspath(dc.__file__)))
        spec = importlib.util.spec_from_file_location("datlay_end_migrate_620c", os.path.join(root, "migrations", MIGRATION_ORDERPOINT, "end-migrate.py"))
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        script.migrate(self.env.cr, "14.0.1.8.0")
        self.env["base"].invalidate_cache()
        self.assertTrue(self.env["stock.warehouse.orderpoint"].with_user(reader).check_access_rights("read", raise_exception=False))
