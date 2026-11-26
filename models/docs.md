{% docs integer_cents %}
Money is a whole number of cents. No model stores a fraction of a cent.
{% enddocs %}

{% docs normal_balance %}
The side that makes an account grow, DEBIT or CREDIT. It comes from the chart of accounts.
{% enddocs %}

{% docs signed_amount %}
The line amount in cents, positive when the line moves the account in its normal direction. Debit minus credit for a debit-normal account, credit minus debit for a credit-normal account.
{% enddocs %}

{% docs net_debit %}
Debits minus credits in cents. A debit balance is positive and a credit balance is negative.
{% enddocs %}

{% docs net_income_to_date %}
The balance sheet row NET_INCOME_TO_DATE in equity. It is the cumulative net income of all revenue and expense accounts, shown because there is no year end close.
{% enddocs %}

{% docs aging_bucket %}
The age of an open invoice at a month end, by days past the due date: CURRENT (0 or less), DAYS_1_30, DAYS_31_60, DAYS_61_90, OVER_90, or NO_DUE_DATE when the invoice has no due date.
{% enddocs %}

{% docs cash_tie %}
GL cash ties to the bank when GL cash equals the bank balance plus the reconciling items of the month end.
{% enddocs %}
