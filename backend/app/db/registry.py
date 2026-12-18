# ruff: noqa: F401  (every import here is for its side effect)
"""
Every ORM model module, imported for its side effect (V54).

Importing a models module registers its tables on Base.metadata, which is what
create_all() creates. main.py and the one-off jobs (app/jobs.py: migrate, the
scheduled jobs as Kubernetes CronJobs) both import this, so the list lives once.
"""

import app.db.models
import app.db.finance_models  # V32: household finance tables
import app.db.forgotten_models  # V40: yearly unclaimed-money checks
import app.db.child_models  # child savings table
import app.db.tax_models  # V40: credit points, December checklist, reserve centre
import app.db.insurance_check_models  # V40: health-fund facts for the overlap check
import app.db.push_models  # V51: Web Push subscriptions
import app.db.deposit_models  # V43: monthly pension deposit rows
import app.db.fund_snapshot_models  # V44: fund fees + trailing returns
import app.db.job_refund_models  # V45: refunds after a job change / two employers
import app.db.cash_models  # V46: idle money in the current account
import app.db.reserve_benefit_models  # V47: arnona / mortgage / housing for reservists
import app.db.bank_fee_models  # V48: bank fee reform check
