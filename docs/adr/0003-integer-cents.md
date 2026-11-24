# 0003 Integer cents in every model

Status: accepted

## Problem
Floating point money drifts, and an accounting test that compares sums needs exact equality.

## Options
1. Floating point amounts. Simple, but sums can differ in the last digits.
2. Decimal columns. Exact, but the scale has to be repeated in every model.
3. Integer cents everywhere, with dollars only in display columns.

## Decision
Use option 3. Display columns are planned to divide by 100 with one explicit rounding rule. The first report models (ADR 0008) keep integer cents and have no display columns yet, so the rule is planned to be written in this record with the first display column.
