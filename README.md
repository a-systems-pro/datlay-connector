# Datlay Connector

Connects an Odoo database to [Datlay](https://datlay.com), by a-systems. Odoo 14.0 to 20.0 (one branch each).

What it does in your Odoo, and nothing else:

- **Connects with a code.** In Datlay an administrator starts "Connect Odoo" and gets a code, good once for 30
  minutes. In Odoo, Settings > Datlay > Connect with a code: the module first shows whose Datlay account the code
  belongs to, and makes nothing before you say yes.
- **Reads with one of two keys.** Your own administrator's API key named "Datlay" (it can do everything you can; Datlay
  reads only the documents and their history with it), or the **Datlay reader**: a user the module makes in a group of
  its own that reads sales, purchases, transfers, reorder rules, invoices, payments, deals, tasks, manufacturing orders and helpdesk
  tickets and their history, and cannot create, change or delete them. It never reads a timesheet line, a private task
  or a person's own stage, nor the history of a document it cannot read. On Odoo Enterprise the reader takes one paid
  user.
- **Connects each person who wants it, as themselves** ("Connect me to Datlay"). In Datlay, Profile > Connections,
  a person connects this system with the Datlay button and gets a code, good once for 30 minutes. In Odoo, their own
  Preferences > Account Security > Connect me to Datlay: the module shows which Datlay person the code links to (and
  warns when it is not them), asks Odoo's identity check (the password, as for Odoo's own "New API Key"), then makes an
  API key of theirs named "Datlay" and sends it to Datlay. Their AI then acts in Odoo as them, with their own rights,
  only on what they confirm in Datlay. From Odoo 18 the key lives as long as Odoo lets them keep one they make (90 days
  for an internal user). When Datlay revokes the link, it asks the module, with that key, to delete it; the module
  deletes no other key.
- **Calls one address only:** `https://connect.datlay.io`, certificates checked. There is no setting to change it.
- **Renews the key in one click** (Settings > Datlay > Renew the key). The old key is deleted only once Datlay took
  the new one.
- **Cleans up on uninstall:** the keys it issued (the company's and each person's) are deleted and the reader it made
  is archived.

It holds none of your data. The Datlay reader can still post a message, plan an activity or keep a to-do, as every
internal Odoo user can; Datlay never does.

Derived from Rteam's AI Analytic Assistant module (its API key issuing and its CI). LGPL-3.

## The reader's history

Odoo lets only an administrator read tracked values (`mail.tracking.value`) as such; any other user sees them inside a
message, and a message only of a document they can read. The reader is given tracked values to read, so its rule keeps
them to the same: a value is read only through a message the reader may read. Odoo 20 can say that in a rule (the
`access` condition). To 19 a rule is evaluated as superuser and cannot ask the document, so the rule names
`datlay_message_readable`, a field that is never stored and is only searched with the reader's own rights, one SQL
subquery per document model (`models/mail_tracking_value.py`): a private task's stage or a payroll entry's posting stays
hidden, a lost deal's history is read, and nobody else's reads change.

## Tests

`.github/workflows/tests.yml` installs the module beside Sales, Purchase, Inventory, CRM, Accounting, Manufacturing,
Project and Timesheets on a fresh
database and runs its tests; Datlay is a mock there. Locally: `odoo-skills/scripts/stand.sh test 19.0
datlay_connector,sale_management,purchase,stock,crm,account . --tags /datlay_connector`.

## Releases

Each release is a tag named by the manifest's version (`17.0.1.6.0`), signed with Datlay's release key, whose public
half is `.github/allowed_signers`. On a signed tag CI builds the module's zip from the tag and puts it on the release
with its SHA-256; a tag that is not signed by that key gets no release. Odoo checks no signature when it installs a
module, so check the zip before you install it: `sha256sum datlay_connector-17.0.1.6.0.zip` gives the same value as
the release. From a clone, `git -c gpg.format=ssh -c gpg.ssh.allowedSignersFile=.github/allowed_signers tag -v
17.0.1.6.0` checks the tag.

The series branches take changes only through a pull request with CI green, and are never deleted or force-pushed.
CI holds no secret and scans every push for one (`.github/workflows/secrets.yml`), and the module has no third-party
Python dependency. `scripts/release.sh <series>` signs and pushes a release.
