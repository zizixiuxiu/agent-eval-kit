---
name: enterprise-ontology-template
description: Reusable template skill for mapping siloed enterprise ERP, MES, CRM, and Finance databases into a governed read-only semantic ontology with explicit primary keys, enum decode rules, and join invariants.
---

# Enterprise Multi-System Ontology Template

Use this reusable blueprint when onboarding any multi-system enterprise data warehouse into a Text-to-SQL or Analytics Agent.

## 1. Canonical Business Objects (Replace Per Organization)
| Canonical Object | Authoritative Source System | Primary Key | Governance Domain |
| --- | --- | --- | --- |
| `Account / Dealer` | CRM / ERP | `account_id` | `orders` |
| `ContractOrder` | ERP | `order_id` | `orders` |
| `WorkshopRun` | MES | `scan_id` / `order_id` | `workshop` |
| `MaterialSKU` | PLM / Catalog | `sku_code` | `catalog` |
| `SettlementLedger` | Finance ERP | `payment_id` | `finance` (restricted) |

## 2. Mandatory Decode & Join Invariants
1. **Never Guess Integer/String Status Codes**: Document every enum mapping explicitly in `manifest.yaml`.
2. **Prevent Fan-Out Aggregations**: Never join two 1-to-N child tables directly before aggregating; use a CTE to aggregate each child grain first.
3. **Strict Read-Only & Domain Isolation**: Always query through a least-privilege read-only role and verify caller domain switches before exposing restricted tables.
