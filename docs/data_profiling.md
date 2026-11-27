# Data Profiling: Olist raw layer

## 1. Scope

- Source: Kaggle "Brazilian E-Commerce Public Dataset by Olist", 9 CSV files.
- Loaded to: BigQuery dataset `raw` via `scripts/load_raw.py` (all columns STRING).
- Profiled on: 10/11/2026, using BigQuery console.

## 2. Summary of findings

**Verdict:** the raw layer is complete (all 9 tables reconcile with the source CSVs, see [3. Ingestion and row-count reconciliation](#3-ingestion-and-row-count-reconciliation)) and usable for the seven business questions. Five findings change the design; the full list of issues and decisions is in [5. Data quality issues and handling](#5-data-quality-issues-and-handling).

| #   | Finding                                                                                                     | Impact                                                                 | Handled in                                                                            |
| --- | ----------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| 1   | 775 orders (0.78%) have no items; none is `delivered` (mostly `unavailable` and `canceled`)                 | An `INNER JOIN` would drop 164 canceled orders and understate Q6       | `fct_orders`: `LEFT JOIN` to items, `COALESCE(..., 0)`                                |
| 2   | Reviews and orders are many-to-many: 789 reviews cover several orders, 547 orders have more than one review | Joining reviews directly duplicates order rows and inflates GMV and Q7 | `int_order_reviews`: one row per order (avg + latest score)                           |
| 3   | `payment_value` differs from item value in 576 orders; the gap grows with installments (2% → 14%)           | GMV cannot be payment-based without mixing in credit-card interest     | GMV = `price + freight_value`; warn-level reconciliation test with 0.05 BRL tolerance |
| 4   | 22 delivered orders miss a date needed for lead time (8 without delivery date, 14 without approval date)    | `delivery_days` would be NULL or wrong                                 | `delivery_days` NULL for these orders; excluded from Q4 (22) and Q5 (8) only          |
| 5   | 39 customers appear with more than one state                                                                | `dim_customers` would have duplicate keys                              | SCD Type 1 in `dim_customers`: location from the latest order                         |
## 3. Ingestion and row-count reconciliation

### 3.1 Row counts

**Goal:** confirm that every record in the source CSV files landed in BigQuery, with nothing lost or duplicated.

**Method**
- **CSV side:** records counted with Python's `csv` module (header excluded), the same parser logic as `scripts/load_raw.py`.
- **BigQuery side:** `load_job.output_rows` reported by `scripts/load_raw.py`, cross-checked with `SELECT COUNT(*)` on each table and can be reproduced with `python scripts/reconcile_row_counts.py`.
- Terminal CLI `wc -l` is shown for reference only. It counts newline characters `\n`, not records, so it should not be used as the source of truth (see notes below).

| Table                               |   `wc -l` | CSV records | BigQuery rows | Match? |
| ----------------------------------- | --------: | ----------: | ------------: | :----: |
| `olist_customers_dataset`           |    99,442 |      99,441 |        99,441 |   ✅    |
| `olist_geolocation_dataset`         | 1,000,164 |   1,000,163 |     1,000,163 |   ✅    |
| `olist_order_items_dataset`         |   112,651 |     112,650 |       112,650 |   ✅    |
| `olist_order_payments_dataset`      |   103,887 |     103,886 |       103,886 |   ✅    |
| `olist_order_reviews_dataset`       |   104,720 |      99,224 |        99,224 |   ✅    |
| `olist_orders_dataset`              |    99,442 |      99,441 |        99,441 |   ✅    |
| `olist_products_dataset`            |    32,952 |      32,951 |        32,951 |   ✅    |
| `olist_sellers_dataset`             |     3,096 |       3,095 |         3,095 |   ✅    |
| `product_category_name_translation` |        71 |          71 |            71 |   ✅    |

**Result:** All 9 tables match: CSV records = BigQuery rows.

**Why `wc -l` differs from the record count?**
1. **Header line:** `wc -l` includes the header, so most files show *number of records + 1*.
2. **No trailing newline:** `product_category_name_translation.csv` does not end with `\n` (verified with `tail -c 1 <file> | od -c`), so `wc -l` misses the last row. Together with the header, the two offsets cancel out and the number only *appear* to match.
3. **Quoted line breaks:** some `review_comment_message` values contain line breaks inside quotes, so `wc -l` over-counts `olist_order_reviews_dataset` by `\n`. The `load_job` handles this with `allow_quoted_newlines=True`.

**Idempotency check:** running `scripts/load_raw.py` a second time produced identical row counts for all 9 tables.

### 3.2 Ingestion notes

| Issue                                              | Handling in`scripts/load_raw.py` |
| -------------------------------------------------- | -------------------------------- |
| UTF-8 BOM in the header of <file>                  | Read with `encoding="utf-8-sig"` |
| Line breaks inside quoted `review_comment_message` | `allow_quoted_newlines=True`     |

## 4. Profiling questions

### 4.1. Is `order_id` unique in `olist_orders_dataset`?

**Query**
```sql
SELECT COUNT(DISTINCT order_id) as num_order_id
FROM raw.olist_orders_dataset
```

**Result:** 99441 distinct `order_id` in `olist_orders_dataset`.

**Impact on design:** `order_id` is unique → safe as primary key of `fct_orders`; add `unique` + `not_null` tests on the source.

<a id="4-2"></a>
### 4.2. How many orders have no items, and what is their status?

**Query**
```sql
SELECT orders.order_status, COUNT(orders.order_id) as orders_without_items
FROM raw.olist_orders_dataset as orders
LEFT JOIN raw.olist_order_items_dataset as item
	ON orders.order_id = item.order_id
WHERE order_item_id IS NULL
GROUP BY orders.order_status
ORDER BY COUNT(orders.order_id) DESC
```

**Result:** 775 orders (0.78% of 99,441) have no rows in `olist_order_items_dataset`.

| order_status | orders_without_items |
| ------------ | -------------------: |
| unavailable  |                  603 |
| canceled     |                  164 |
| created      |                    5 |
| invoiced     |                    2 |
| shipped      |                    1 |
| **Total**    |              **775** |
None of them is `delivered`, so these are orders that never completed (mostly out of stock or canceled), not missing data.

Additional investigation: What is the total number of `unavailable` orders in the `olist_orders_dataset`?

```sql
SELECT order_status, COUNT(order_id) as total_orders
FROM raw.olist_orders_dataset
WHERE order_status = 'unavailable'
GROUP BY order_status
```

There are 603 of 609`unavailable`orders (99%) have no items; 6 do.

**Impact on design:**
1. **`fct_orders` must keep these orders**. Build it from `olist_orders_dataset` with a `LEFT JOIN` to the aggregated items, never an `INNER JOIN`. Otherwise, 164 `canceled` orders disappear and the cancellation rate (Q6) is understated.
2. Set the derived columns **`item_count` and `order_value` default to 0, not NULL** using (`COALESCE(..., 0)`), so sums and averages stay correct.
3. **`unavailable` is a distinct outcome, not a cancellation.** In most cases, these orders contained no items, so they are kept out of the cancellation rate (Q6) and reported separately.
4. **Tests:**
	- `relationships` test from `order_items.order_id` → `orders.order_id` (every item belongs to an order). The reverse is *not* tested, because an order without items is valid.
	- `singular` test: no order without items may have status `delivered`. This guards the assumption above on future data.

### 4.3. Can an order have multiple reviews?

**Query**
```sql
WITH many_reviews_orders as (
	SELECT order_id, COUNT(review_id) as num_reviews
	FROM `raw.olist_order_reviews_dataset`
	GROUP BY order_id
	HAVING COUNT(review_id) > 1
)

SELECT COUNT(*) as orders_with_many_reviews
FROM many_reviews_orders
```

**Result:** 547 orders (0.55% of 99,441) have more than 1 review in `olist_order_reviews_dataset`. Therefore, an order can have multiple reviews.

Additional investigation: Is `review_id` unique in `olist_order_reviews_dataset`?

```sql
SELECT COUNT(*) as total_records, COUNT(DISTINCT review_id) as total_review_id
FROM `raw.olist_order_reviews_dataset`
```

| total_records | total_review_id |
| ------------: | --------------: |
|        99,224 |          98,410 |
There are 99,224 - 98,410 = **814 records with the same `review_id`**.

Further investigation:

1. Is the pair (`review_id`, `order_id`) unique?
```sql
WITH distinct_review_order AS (
	SELECT review_id, order_id
	FROM raw.olist_order_reviews_dataset
	GROUP BY review_id, order_id
)

SELECT COUNT (*) as total_pair
FROM distinct_review_order
```

There are 99,224 distinct pairs = 99,224 records → the pair (`review_id`, `order_id`) is unique.

2. How many `review_id` appear in more than one `order_id`?

```sql
WITH many_orders_reviews as (
	SELECT review_id
	FROM raw.olist_order_reviews_dataset
	GROUP BY review_id
	HAVING COUNT(order_id) > 1
)

SELECT COUNT(DISTINCT order_id) as total_reviews
FROM many_orders_reviews
```

There are total 789 reviews associated with multiple orders, generated 814 extra lines. This means there are reviews associated with 3 or more orders.

**Why does one review cover several orders?** All the shared reviews belong to a the same `customer_unique_id`. In 748 cases (95%) the orders were placed within 44 minutes of each other and mostly from different sellers, i.e. one shopping session split into several orders. The remaining 41 cases are days apart (4–127 days) and are treated as an anomaly: one survey answer applied to several pending orders.

**Impact on design:**
1. **Grain of `olist_order_reviews_dataset` = one row per (`review_id`, `order_id`).** Neither column is unique alone.
2. **Reviews must be aggregated to order grain before joining to `fct_orders`.** A direct join would duplicate 547 orders and inflate GMV and order counts. Build `int_order_reviews` (one row per order) first.
3. **`review_score` in `fct_orders` = AVG of the order's reviews**, as defined in Derived columns.
4. Tests:
	- `source` tests: `unique` on `review_id` with `severity: warn` (known issue), and `dbt_utils.unique_combination_of_columns` on (`review_id`, `order_id`) as error.

### 4.4. Does the total`payment_value`of each order match`SUM(price + freight_value)`?

**Query**
```sql
WITH agg_payment_value AS (
	SELECT order_id, SUM(CAST(payment_value AS numeric)) AS total_payment_value
	FROM raw.olist_order_payments_dataset
	GROUP BY order_id
),

agg_order_value AS (
	SELECT ord.order_id, SUM(CAST(price AS numeric) + CAST(freight_value AS numeric)) AS total_order_value
	FROM raw.olist_orders_dataset AS ord
	LEFT JOIN raw.olist_order_items_dataset AS items
		ON ord.order_id = items.order_id
	GROUP BY ord.order_id
)

SELECT ord_val.order_id, total_order_value, total_payment_value
	, CASE
		WHEN ABS(total_payment_value - total_order_value) <= 0.05
			THEN 'due to rounding'
		WHEN total_payment_value - total_order_value > 0.05
			THEN 'higher payment'
		ELSE 'lower payment'
	END AS diff
FROM agg_order_value AS ord_val
LEFT JOIN agg_payment_value as pay_val
	ON ord_val.order_id = pay_val.order_id
WHERE total_order_value IS DISTINCT FROM total_payment_value
ORDER BY total_payment_value ASC
```

**Result:** There are 1,352 orders with distinct between total `payment_value` and total `SUM(price + freight_value)`. Specifically, this consists of 776 cases: 775 orders with no item + 1 order with no payment.

Among orders with both items and payments, there are 1,352 - 776 = 576 do not match exactly:

| Group                           | Orders |
| ------------------------------- | -----: |
| Rounding ( \|diff\| ≤ 0.05 BRL) |    316 |
| Payment higher than order value |    241 |
| Payment lower than order value  |     19 |

Excluding discrepancy due to rounding, 260 orders (0.26%) differ materially, so `payment_value`matches `SUM(price + freight_value)` for 99.74% of orders.

**Deep dive: 241 orders with higher payments**
- 224 orders were paid in a single payment; 17 orders were split into two payments (10 `credit_card` + `credit_card`, 7 `credit_card` + `voucher`).
- *Voucher double-count hypothesis rejected:* in the 7 voucher orders, the gap between the total payment value and total order value (1–3 BRL) is far below the voucher amounts (> 10 BRL).
- By installment group:

| payment_installments | number of orders |   avg gap per order (BRL) | avg gap (% of order value) |
| :------------------- | ---------------: | ------------------------: | -------------------------: |
| 1                    |                5 |                  0.94 BRL |                      2.25% |
| 2-3                  |               42 |                  2.59 BRL |                      5.82% |
| 4-6                  |               94 |                  6.69 BRL |                      9.15% |
| > 6                  |              100 |                 23.27 BRL |                     14.18% |
| **Total**            |          **241** | 12.74 (3,069.65 in total) |                          - |

- Total gap: 3,069.65 BRL, about 0.02% of GMV (15,843,553.24 BRL)

**Conclusion:** the gap is small and consistent with installment interest or fees, but the dataset does not document how they are charged, so it cannot be fully confirmed.

_19 orders with payment lower than order value (total order value 2,550 BRL) not investigated further given their size._

**Impact on design**
1. **GMV stays item-based** (`SUM(price + freight_value)` from `fct_order_items`). `payment_value` is a separate measure (cash collected) in `fct_order_payments`; the two are not interchangeable.
2. **Reconciliation uses a 0.05 BRL tolerance**, because exact `NUMERIC` comparison flags rounding cents.
3. **Singular test (`severity: warn`)**: orders where `ABS(diff) > 0.05`, so new discrepancies are visible without failing the build.

### 4.5. How many orders does each`order_status`account for?

**Query**
```sql
SELECT order_status, COUNT(order_id) AS number_of_orders
FROM raw.olist_orders_dataset
GROUP BY order_status
```

**Result:**

| order_status | number_of_orders |
| ------------ | ---------------: |
| approved     |                2 |
| canceled     |              625 |
| created      |                5 |
| delivered    |           96,478 |
| invoiced     |              314 |
| processing   |              301 |
| shipped      |            1,107 |
| unavailable  |              609 |

**Impact on design:**
1. **`accepted_values` test on `order_status`** with the 8 observed values. A new status from the source fails the build, so no KPI silently miscounts it.
2. **Delivery KPIs (Q4, Q5, Q7) use delivered orders only** (96,478 = 97.0%); the other { n } orders have no delivery date or final review and are excluded by design.
3. **In-progress statuses** (`created`, `approved`, `processing`, `invoiced`, `shipped`: { n } orders) are a snapshot of orders still open when the dataset was extracted. They are not counted as delivered or canceled.
4. **Add `order_status_group` to `fct_orders`**: `completed` / `in_progress` / `canceled` / `unavailable`, so dashboards filter one consistent column instead of repeating the status lists.

### 4.6. Which columns contain NULLs?

**Query**
```sql
DECLARE check_query STRING;

SET check_query = (
	SELECT STRING_AGG(
		CONCAT(
			'(SELECT \'', table_name, '\' AS table_name, \'', column_name
			, '\' AS column_name, ', 'COUNTIF(', column_name
			, ' IS NULL) AS null_count, ', 'COUNT(*) AS total_rows, '
			, 'SAFE_DIVIDE(COUNTIF(`', column_name
			, '` IS NULL), COUNT(*)) * 100 AS null_pct '
			, 'FROM `', table_catalog, '.', table_schema, '.'
			, table_name, '` ', 'HAVING null_count > 0)'
		)
		, ' UNION ALL '
	)
	FROM `raw.INFORMATION_SCHEMA.COLUMNS`
);

IF check_query IS NOT NULL THEN
	EXECUTE IMMEDIATE check_query;
	--SELECT check_query;
ELSE
	SELECT 'Dataset does not have any suitable table or column' AS message;
END IF;
```

**Result:** 13 columns in 3 tables contain NULLs; the other 6 tables have none.

| Table           | Column                                                                                             |    NULLs | Records |  %NULL |
| :-------------- | :------------------------------------------------------------------------------------------------- | -------: | ------: | -----: |
| `orders`        | `order_approved_at`                                                                                |      160 |  99,441 |  0.16% |
| `orders`        | `order_delivered_carrier_date`                                                                     |    1,783 |  99,441 |  1.79% |
| `orders`        | `order_delivered_customer_date`                                                                    |    2,965 |  99,441 |  2.98% |
| `order_reviews` | `review_comment_title`                                                                             |   87,656 |  99,224 | 88.34% |
| `order_reviews` | `review_comment_message`                                                                           |   58,247 |  99,224 | 58.70% |
| `products`      | `product_category_name`, `product_name_lenght`, `product_description_lenght`, `product_photos_qty` | 610 each |  32,951 |  1.85% |
| `products`      | `product_weight_g`, `product_length_cm`, `product_height_cm`, `product_width_cm`                   |   2 each |  32,951 |  0.01% |

The NULLs fall into three groups:
1. **Order lifecycle dates:** an order that has not reached a step has no date for it. 2,963 orders are not `delivered`, close to the 2,965 NULL delivery dates.
2. **Optional review text:** customers may leave a score without a comment. `review_score` itself has no NULLs.
3. **Incomplete product metadata:** 609 products miss all descriptive attributes at once { confirm they are the same rows }; 1 product miss dimensions; 1 product miss all of the info including descriptive attributes and dimensions.

**Follow-up checks**
- 8 `delivered` orders have no customer delivery date (1 of them also has no carrier date), and 14 `delivered` orders have no approval date.
- 6 orders have a delivery date but are `canceled`, possibly canceled after delivery. Status is treated as the source of truth.
- All 146 orders with no lifecycle dates at all are `canceled` (141) or `created` (5), consistent with orders that never progressed.
- The 610 products with missing metadata are the same rows; 1 of them also has no dimensions, and 1 other product has dimensions only missing.

**Impact on design:**
1. **Delivery KPIs (Q4, Q5) use `delivered` orders with non-NULL `order_approved_at` and `order_delivered_customer_date`.** This excludes 22 orders at most (0.02% of delivered), documented in [Data Model 4. Assumptions & decisions](docs/data_model.md).
2. **`not_null` tests only where NULL is impossible by design**: keys and `review_score`, not lifecycle dates or comment text.
3. **`dim_products`: `COALESCE(product_category_name, 'unknown')`**, so Q3 and Q6b show the 610 products as an explicit "unknown" category instead of dropping them.
4. **Staging renames the source typos** `product_name_lenght` and `product_description_lenght` to `..._length`.

### 4.7. How many different`customer_states`can a`customer_unique_id`have?

**Query**
```sql
SELECT customer_unique_id, COUNT(DISTINCT customer_state) AS number_of_states
FROM raw.olist_customers_dataset
GROUP BY customer_unique_id
HAVING COUNT(DISTINCT customer_state) > 1
ORDER BY COUNT(DISTINCT customer_state) DESC
```

**Result:** 39 of 96,096 unique customers (0.04%) appear with more than one `customer_state`: 38 with two states and 1 with three. All other customers have a single state.

**Impact on design:**
1. **The dedupe rule for `dim_customers` holds:** one row per `customer_unique_id`, attributes taken from the customer's latest order. It affects only 39 customers.
2. **Trade-off accepted:** for these 39 customers, older orders are reported under their latest state in state-level KPIs (Q4b, delivery by region). At 0.04%, this does not change any result.
3. **Tests on `dim_customers`:** `unique` and `not_null` on `customer_unique_id`.

### 4.8. Additional checks

Checks outside the seven initial questions, found while profiling.
#### Product categories without an English translation

**Query**
```sql
SELECT p.product_category_name, COUNT(product_id) AS num_no_english_products
FROM raw.olist_products_dataset AS p
LEFT JOIN raw.product_category_name_translation AS c
	ON p.product_category_name = c.product_category_name
WHERE product_category_name_english IS NULL
	AND p.product_category_name IS NOT NULL
GROUP BY p.product_category_name
```

**Result:** 2 categories (13 products, 0.04% of 32,951) have no row in `product_category_name_translation`.

| product_category_name | products |
|---|---:|
| portateis_cozinha_e_preparadores_de_alimentos | 10 |
| pc_gamer | 3 |
| **Total** | **13** |

The 610 products with a NULL category are excluded here; they are covered in [4.6](#46-which-columns-contain-nulls).

**Impact on design**
1. **Seed `category_translation_patch.csv`** with the 2 missing translations, unioned into `stg_product_category_translation`, so Q3 shows English names for every category.
2. **`relationships` test** from `stg_products.product_category_name` to the translation model, so a new untranslated category fails the build instead of silently showing a Portuguese name.

## 5. Data quality issues and handling

| Issue                                                                                        | Table.column                                                                                                                                                                                            |              Rows affected | Decision                                                                                                                                                                                                          | dbt implementation                                                                                                                                                                                                                                                                                                                                                                     | Ref                                                                                                                            |
| -------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------: | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| 1. UTF-8 BOM in header                                                                       | `product_category_name_translation.csv` (file)                                                                                                                                                          |                     1 file | Strip BOM at ingestion                                                                                                                                                                                            | `read_header()` uses`encoding="utf-8-sig"` in `load_raw.py`                                                                                                                                                                                                                                                                                                                            | [3.2](#32-ingestion-notes)                                                                                                     |
| 2. Line breaks inside quoted review comments                                                 | `olist_order_reviews_dataset.csv`(file)                                                                                                                                                                 |                     1 file | Accept newline characters (\n or \r\n) within string values ​at ingestion                                                                                                                                         | Set`allow_quoted_newlines=True` in `bigquery.LoadJobConfig()`                                                                                                                                                                                                                                                                                                                          | [3.2](#32-ingestion-notes)                                                                                                     |
| 3. Orders without items                                                                      | `olist_orders_dataset.order_id`                                                                                                                                                                         |                        775 | Keep; `item_count` = 0; `order_value` = 0                                                                                                                                                                         | `LEFT JOIN` + `COALESCE` in `fct_orders`; singular test: none is `delivered`                                                                                                                                                                                                                                                                                                           | [4.2](#42-how-many-orders-have-no-items-and-what-is-their-status)                                                              |
| 4. `unavailable` is a distinct outcome, not a cancellation (603 of 609 never had items)      | `olist_orders_dataset.order_status`                                                                                                                                                                     |                        609 | Excluded from the cancellation rate (Q6); reported as a separate unavailability rate                                                                                                                              | `order_status_group = 'unavailable'` in `fct_orders`; Q6 numerator counts `canceled` only                                                                                                                                                                                                                                                                                              | [4.2](#42-how-many-orders-have-no-items-and-what-is-their-status)                                                              |
| 5. A few `unavailable` orders have items and therefore carry item value                      | `olist_orders_dataset.order_status`, `olist_order_items_dataset`                                                                                                                                        |                          6 | No action: GMV (Q1–Q2) and category revenue (Q3) count `delivered` orders only, so these items never enter revenue KPIs                                                                                           | Rows kept in `fct_order_items` (no filter in the model); the `delivered` filter is applied in the KPI definitions in [Data Model](docs/data_model.md)                                                                                                                                                                                                                                  | [4.2](#42-how-many-orders-have-no-items-and-what-is-their-status), [4.5](#45-how-many-orders-does-eachorder_statusaccount-for) |
| 6. Orders not yet finished when the dataset was extracted (no final outcome)                 | `olist_orders_dataset.order_status`                                                                                                                                                                     |                      1,729 | Grouped into an `'in_progress'` category within the `order_status_group`column in the `fct_orders` table                                                                                                          | `accepted_values`test on `order_status_group`with 4 values [`completed`,`in_progress`,`canceled`,`unavailable`]                                                                                                                                                                                                                                                                        | [4.5](#45-how-many-orders-does-eachorder_statusaccount-for)                                                                    |
| 7. Canceled orders have a customer delivery date                                             | `olist_orders_dataset.order_status`, `olist_orders_dataset.order_delivered_customer_date`                                                                                                               |                          6 | `order_status` is the source of truth: they stay canceled (counted in Q6) and are not treated as delivered                                                                                                        | Delivery KPIs filter on `order_status = 'delivered'`; no extra test                                                                                                                                                                                                                                                                                                                    | [4.6](#46-which-columns-contain-nulls)                                                                                         |
| 8. Some orders have several reviews; joining reviews directly to orders would duplicate them | `olist_order_reviews_dataset.review_id`,<br>`olist_order_reviews_dataset.order_id`                                                                                                                      |                        547 | Reviews must be aggregated to order grain before joining to `fct_orders`; Q7a (average score) uses the average of all reviews of an order; Q7b (% per rating tier) uses only the most recent review of each order | -`int_order_reviews`: one row per `order_id`, with `review_score` = AVG of all reviews <br>-`latest_review_score` = most recent review (`ROW_NUMBER()` by `review_creation_date`, then `review_answer_timestamp`)<br>- `fct_orders` joins this model, never the raw reviews.<br>- Tests: `unique` + `not_null` on `int_order_reviews.order_id`, and `unique` on `fct_orders.order_id`. | [4.3](#43-can-an-order-have-multiple-reviews)                                                                                  |
| 9. `review_id` is not unique                                                                 | `olist_order_reviews_dataset.review_id`                                                                                                                                                                 |                        814 | Grain = (`review_id`, `order_id`); aggregate to order before joining                                                                                                                                              | `unique`(warn) on `review_id`; `unique_combination_of_columns` (error) on the pair; `int_order_reviews`                                                                                                                                                                                                                                                                                | [4.3](#43-can-an-order-have-multiple-reviews)                                                                                  |
| 10. An order has items but no row in the payments table                                      | `olist_order_payments_dataset.order_id`                                                                                                                                                                 |                          1 | Keep the order: it stays in `fct_orders` and in GMV (item-based); it has no rows in `fct_order_payments` and is excluded from payment reconciliation                                                              | -`relationships` test from `order_payments.order_id` to `orders.order_id` (error)<br>- `singular` test listing orders with items but no payment (`severity: warn`)                                                                                                                                                                                                                     | [4.4](#44-does-the-totalpayment_valueof-each-order-matchsumprice--freight_value)                                               |
| 11. Payment differs from item value by rounding cents                                        | `olist_order_payments_dataset.payment_value`, `olist_order_items_dataset.price`, `olist_order_items_dataset.freight_value`                                                                              |                        316 | Treated as matching: reconciliation uses a 0.05 BRL tolerance                                                                                                                                                     | Reconciliation test compares `ABS(diff) > 0.05`, not exact equality                                                                                                                                                                                                                                                                                                                    | [4.4](#44-does-the-totalpayment_valueof-each-order-matchsumprice--freight_value)                                               |
| 12. Payment higher than item value                                                           | `olist_order_payments_dataset.payment_value`, `olist_order_items_dataset.price`, `olist_order_items_dataset.freight_value`                                                                              |                        241 | Accepted: the gap grows with installments (2% → 19% of order value), consistent with credit-card interest. GMV stays item-based; `payment_value` is reported separately as cash collected                         | Singular test (`severity: warn`) listing orders with `ABS(diff) > 0.05`; `payment_value` only in `fct_order_payments`                                                                                                                                                                                                                                                                  | [4.4](#44-does-the-totalpayment_valueof-each-order-matchsumprice--freight_value)                                               |
| 13. Payment lower than item value                                                            | `olist_order_payments_dataset.payment_value`, `olist_order_items_dataset.price`, `olist_order_items_dataset.freight_value`                                                                              |                         19 | Accepted without further investigation given the small size                                                                                                                                                       | Covered by the same `warn` reconciliation test                                                                                                                                                                                                                                                                                                                                         | [4.4](#44-does-the-totalpayment_valueof-each-order-matchsumprice--freight_value)                                               |
| 14. Delivered orders without a customer delivery date                                        | `olist_orders_dataset.order_delivered_customer_date`, `olist_orders_dataset.order_status`                                                                                                               |                          8 | Kept as orders; excluded from Q4 and Q5 only                                                                                                                                                                      | `delivery_days` (and on-time flag) is NULL for these orders; KPIs aggregate non-NULL values                                                                                                                                                                                                                                                                                            | [4.6](#46-which-columns-contain-nulls)                                                                                         |
| 15. Delivered orders without an approval date                                                | `olist_orders_dataset.order_approved_at`, `olist_orders_dataset.order_status`                                                                                                                           |                         14 | Kept as orders; excluded from Q4 only (no substitution with purchase date)                                                                                                                                        | `delivery_days` is NULL for these orders                                                                                                                                                                                                                                                                                                                                               | [4.6](#46-which-columns-contain-nulls)                                                                                         |
| 16. Review title and message mostly NULL                                                     | `olist_order_reviews_dataset.review_comment_title`, `olist_order_reviews_dataset.review_comment_message`                                                                                                |            87,656 / 58,247 | As expected: comments are optional; no action                                                                                                                                                                     | No `not_null` test on comment columns; `not_null` on `review_score`                                                                                                                                                                                                                                                                                                                    | [4.6](#46-which-columns-contain-nulls)                                                                                         |
| 17. Products missing all descriptive attributes, including category                          | `olist_products_dataset.product_category_name`,<br>`olist_products_dataset.product_name_lenght`,<br>`olist_products_dataset.product_description_lenght`,<br>`olist_products_dataset.product_photos_qty` |                        610 | Label as `'unknown'`                                                                                                                                                                                              | `COALESCE` in `dim_products`                                                                                                                                                                                                                                                                                                                                                           | [4.6](#46-which-columns-contain-nulls)                                                                                         |
| 18. Products missing physical dimensions                                                     | `olist_products_dataset.product_weight_g`, `olist_products_dataset.product_length_cm`, `olist_products_dataset.product_height_cm`, `olist_products_dataset.product_width_cm`                            |                          2 | Kept as NULL: dimensions are not used by any KPI                                                                                                                                                                  | No `not_null` test on dimension columns                                                                                                                                                                                                                                                                                                                                                | [4.6](#46-which-columns-contain-nulls)                                                                                         |
| 19. Misspelled source column names                                                           | `olist_products_dataset.product_name_lenght`, `olist_products_dataset.product_description_lenght`                                                                                                       |                  2 columns | Corrected in staging; raw keeps the source names                                                                                                                                                                  | `stg_products` renames to `product_name_length`, `product_description_length`                                                                                                                                                                                                                                                                                                          | [4.6](#46-which-columns-contain-nulls)                                                                                         |
| 20. Customers with more than one state                                                       | `olist_customers_dataset.customer_state`                                                                                                                                                                |                         39 | SCD Type 1: location taken from the customer's latest order                                                                                                                                                       | `dim_customers` dedupes with `ROW_NUMBER()` over `customer_unique_id` by `order_purchase_timestamp`; `unique` + `not_null` on `customer_unique_id`                                                                                                                                                                                                                                     | [4.7](#47-how-many-differentcustomer_statescan-acustomer_unique_idhave)                                                        |
| 21. Product categories without English translation                                           | `olist_products_dataset.product_category_name`                                                                                                                                                          | 2 categories (13 products) | Add the missing translations                                                                                                                                                                                      | Seed `category_translation_patch` unioned into `stg_product_category_translation`; `relationships` test from product category to translation                                                                                                                                                                                                                                           | [4.8](#48-additional-checks)                                                                                                   |

## 6. Changes to the data model

The findings above led to the following updates in [`data_model.md`](docs/data_model.md). The grain and keys of every fact and dimension table are unchanged.

### 6.1 Models and columns

| Model                                  | Change                                                                                                             | Reason                                                                                                                                  |
| -------------------------------------- | ------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------- |
| `fct_orders`                           | Built from orders with a `LEFT JOIN` to aggregated items; `item_count` and `order_value` default to 0              | 775 orders have no items ([4.2](#42-how-many-orders-have-no-items-and-what-is-their-status))                                            |
| `fct_orders`                           | `review_score` split into `avg_review_score` (FLOAT) and `latest_review_score` (INT64)                             | Orders can have several reviews ([4.3](#43-can-an-order-have-multiple-reviews))                                                         |
| `int_order_reviews` *(new, ephemeral)* | One row per order: average score and latest score (by `review_creation_date`, tie-break `review_answer_timestamp`) | Reviews and orders are many-to-many ([4.3](#43-can-an-order-have-multiple-reviews))                                                     |
| `fct_orders`                           | New column `order_status_group` (`completed` / `in_progress` / `canceled` / `unavailable`)                         | 8 statuses, 4 of them are in-progress steps ([4.5](#45-how-many-orders-does-eachorder_statusaccount-for))                               |
| `fct_orders`                           | `delivery_days` is NULL when `order_approved_at` or `order_delivered_customer_date` is missing                     | 22 delivered orders miss one of these dates ([4.6](#46-which-columns-contain-nulls))                                                    |
| `dim_customers`                        | SCD Type 1: location from the latest order (`order_purchase_timestamp`, tie-break `order_id`)                      | 39 customers have more than one state ([4.7](#47-how-many-differentcustomer_statescan-acustomer_unique_idhave))                         |
| `dim_products`                         | `product_category_name` defaults to `'unknown'`; English names patched by the seed `category_translation_patch`    | 610 products without category ([4.6](#46-which-columns-contain-nulls)); 2 categories without translation ([4.8](#48-additional-checks)) |

### 6.2 KPI definitions

| KPI                           | Change                                                                               | Reason                                        |
| ----------------------------- | ------------------------------------------------------------------------------------ | --------------------------------------------- |
| Q4 Average delivery lead time | Excludes delivered orders with a NULL `delivery_days` (22 orders)                    | [4.6](#46-which-columns-contain-nulls)        |
| Q5 On-time delivery rate      | Excludes delivered orders without a customer delivery date (8 orders)                | [4.6](#46-which-columns-contain-nulls)        |
| Q7a Average review score      | Uses `avg_review_score`                                                              | [4.3](#43-can-an-order-have-multiple-reviews) |
| Q7b % per rating tier         | Uses `latest_review_score`; denominator is delivered orders with at least one review | [4.3](#43-can-an-order-have-multiple-reviews) |

### 6.3 Assumptions added or updated

- **GMV and payments:** voucher double-counting was ruled out; the remaining gap follows the number of installments. GMV stays item-based ([4.4](#44-does-the-totalpayment_valueof-each-order-matchsumprice--freight_value)).
- **Unavailable orders:** an `unavailable` order is an order that was never fulfilled; it is not counted as canceled in Q6 ([4.2](#42-how-many-orders-have-no-items-and-what-is-their-status), [4.5](#45-how-many-orders-does-eachorder_statusaccount-for)).
- **Missing lifecycle dates:** no substitution with the purchase date ([4.6](#46-which-columns-contain-nulls)).
- **Customer location:** SCD Type 1 ([4.7](#47-how-many-differentcustomer_statescan-acustomer_unique_idhave)).

### Not changed

- **GMV definition** (`price + freight_value`), despite the payment mismatches: payments include installment interest, which is not merchandise value.
- **Q6 cancellation rate:** still `canceled` orders over all orders; the 6 canceled orders with a delivery date stay canceled.