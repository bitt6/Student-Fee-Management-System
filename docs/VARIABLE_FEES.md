# Variable monthly fees and partial payments

The fee manager uses an editable default monthly fee on each student profile. There is no fixed ₹500 assumption.

## How amounts work

Each student-month record stores two separate amounts:

- **Fee due (`amount`)**: what the student owes for that month.
- **Received (`paid_amount`)**: what the student has actually paid toward that month's fee.

The remaining balance is `max(amount - paid_amount, 0)`.

A month is displayed as:
- **Not started** when no status or payment has been recorded.
- **Unpaid** when a balance remains and no payment was received.
- **Partial** when some money was received but the balance is still above zero.
- **Paid** when the amount received covers the fee due.

The database continues storing the existing status values for compatibility; `Partial` is derived from the two amounts.

## Changing the default fee

When an admin changes the monthly fee on a student profile, that new default applies to future months only. Past months and the current month remain unchanged. Future months with a payment already recorded are also preserved.

An admin can still edit the fee due for an individual month on that month's fee page.

## Existing records and migration

Run:

```bash
flask --app run.py db upgrade
```

Migration `0002_variable_fee_payments` adds `paid_amount`. Existing records marked **Paid** are migrated as fully paid by setting `paid_amount = amount`; all other existing records start with zero received. This preserves the old full-payment records but cannot reconstruct instalment history that the older schema did not store.

## Important operating note

This feature tracks the total amount received for each month and the date of the latest recorded payment. It is not yet a transaction ledger with multiple dated instalment entries or downloadable receipts.