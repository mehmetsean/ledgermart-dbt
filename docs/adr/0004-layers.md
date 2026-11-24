# 0004 Staging, intermediate and mart layers

Status: accepted

## Problem
Logic such as signed amounts and open items is needed in several reports. Writing it once keeps it testable once.

## Options
1. One large query per report. Few files, but shared logic is repeated.
2. Layers: staging is planned as views, intermediate as ephemeral models or tables, marts as tables.

## Decision
Use option 2. Staging is built as views. Marts are planned to never read raw tables directly, and a check is planned. The cost is more files.
