# Data Model

**A galaxy schema**: three fact tables at different grains (`fct_orders`, `fct_order_items`, `fct_order_payments`) share conformed dimensions (`dim_customers`, `dim_products`, `dim_sellers`, `dim_date`).

## 1. Overview

| Table                | Type (fact/dim) | Grain                                               | Primary Key                       | Source                                                                             |
| -------------------- | --------------- | --------------------------------------------------- | --------------------------------- | ---------------------------------------------------------------------------------- |
| `fct_orders`         | fact            | one unique order                                    | `order_id`                        | `olist_orders_dataset`, `olist_order_reviews_dataset`, `olist_order_items_dataset` |
| `fct_order_items`    | fact            | one unique item in one unique order                 | `order_id` + `order_item_id`      | `olist_orders_dataset`, `olist_order_items_dataset`                                |
| `fct_order_payments` | fact            | one payment installment for one order               | `order_id` + `payment_sequential` | `olist_order_payments_dataset`                                                     |
| `dim_customers`      | dim             | one unique customer                                 | `customer_unique_id`              | `olist_customers_dataset`                                                          |
| `dim_sellers`        | dim             | one unique seller                                   | `seller_id`                       | `olist_sellers_dataset`                                                            |
| `dim_products`       | dim             | one unique product                                  | `product_id`                      | `olist_products_dataset`, `product_category_name_translation`                      |
| `dim_date`           | dim             | one calendar day, from `2016-01-01` to `2018-12-31` | `date`                            | *add externally*                                                                   |

## 2. Entity Relationship Diagram (ERD)

```mermaid
erDiagram
    dim_customers ||--o{ fct_orders : "customer_unique_id"
    dim_customers ||--o{ fct_order_items : "customer_unique_id"
    dim_customers ||--o{ fct_order_payments : "customer_unique_id"
    dim_date      ||--o{ fct_orders : "order_date"
    dim_date      ||--o{ fct_order_items : "order_date"
    dim_date      ||--o{ fct_order_payments : "order_date"
	dim_sellers   ||--o{ fct_order_items : "seller_id"
	dim_products  ||--o{ fct_order_items : "product_id"

    fct_orders {
        string    order_id PK
        string    customer_unique_id FK
        date      order_date FK
        string    order_status
        string    order_status_group
        int       delivery_days
        numeric   order_value
        int       item_count
        bool      is_delivered
        bool      is_canceled
        float     review_score
        int       latest_review_score
        timestamp order_purchase_timestamp
        timestamp order_approved_at
        timestamp order_delivered_carrier_date
        timestamp order_delivered_customer_date
        timestamp order_estimated_delivery_date
    }
    fct_order_items {
        string    order_id PK
        int       order_item_id PK
        string    customer_unique_id FK
        date      order_date FK
        string    order_status
        string    product_id FK
        string    seller_id FK
        numeric   price
        numeric   freight_value
    }
    fct_order_payments {
        string    order_id PK
        integer   payment_sequential PK
        string    customer_unique_id FK
        date      order_date FK
        string    payment_type
        integer   payment_installments
        numeric   payment_value
    }
    dim_customers {
        string customer_unique_id PK
        string customer_zip_code_prefix 
        string customer_city
        string customer_state
    }
    dim_sellers {
        string seller_id PK
        string seller_zip_code_prefix 
        string seller_city
        string seller_state
    }
    dim_products {
        string product_id PK
        string product_category_name 
        string product_category_name_eng
        int    product_name_length
        int    product_description_length
        int    product_photo_qty
        float  product_weight_g
        float  product_length_cm
        float  product_height_cm
        float  product_width_cm
    }
    dim_date {
        date   date PK
        string day_name
        int    month
        string month_name
        int    year
        date   year_month
        string quarter
        bool is_weekend
    }
```

### **Fact Tables**

#### `fct_orders`: record sales history.
	
- Grain: Each line represents **1 unique order**.
- Primary key: `order_id`.
- Measures: `delivery_days`, `review_score`, `item_count`, `order_value`.
- Foreign key: `customer_unique_id`, `order_date`.
- Source: `olist_orders_dataset`, `olist_order_items_dataset`, `int_order_reviews` (one row per order, built from `olist_order_reviews_dataset`).

	*Derived Columns:*

| Column                | Type      | Logic                                                                                                                                                                                                                                         | Source columns                                                                        |
| --------------------- | --------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| `delivery_days`       | `integer` | `DATE_DIFF(order_delivered_customer_date, order_approved_at, DAY)`, `NULL` if not delivered                                                                                                                                                   | `olist_orders_dataset`                                                                |
| `item_count`          | `integer` | - `FROM olist_orders_dataset LEFT JOIN olist_order_items_dataset`<br>- `COUNT(order_item_id)` within the same `order_id`.<br>- Default to 0, using `COALESCE(..., 0)`                                                                         | `olist_order_items_dataset`                                                           |
| `order_value`         | `numeric` | - `FROM olist_orders_dataset LEFT JOIN olist_order_items_dataset`<br>- `SUM(price + freight_value)`of all the items with the same `order_id`.<br>- Default to 0, using `COALESCE(..., 0)                                                      | `olist_order_items_dataset`                                                           |
| `review_score`        | `float`   | `AVG(review_score)`                                                                                                                                                                                                                           | `olist_order_reviews_dataset`, aggregated to one row per order in `int_order_re       |
| `latest_review_score` | `integer` | `review_score` of the most recent review (by `review_creation_date`, ties by `review_answer_timestamp`)                                                                                                                                       | `olist_order_reviews_dataset`, aggregated to one row per order in `int_order_reviews` |
| `is_delivered`        | `boolean` | TRUE if `order_status` is 'delivered' else FALSE                                                                                                                                                                                              | `olist_orders_dataset`                                                                |
| `is_canceled`         | `boolean` | TRUE if `order_status` is 'canceled' else FALSE                                                                                                                                                                                               | `olist_orders_dataset`                                                                |
| `order_status_group`  | `string`  | Divided into 4 groups:<br>- `'in_progress'`if `order_status` is in (`created`, `approved`, `processing`, `invoiced`, `shipped`)<br>- `'completed'`if `order_status` is `delivered`<br>- `'canceled'` and `'unavailable'` is remained as it is | `olist_orders_dataset`                                                                |

#### `fct_order_items`: record order details.
	
- Grain: Each line represents **1 unique item in one unique order**.
- Primary key: (`order_id` + `order_item_id`).
- Measures: `price`, `freight_value`.
- Foreign key: `customer_unique_id`, `seller_id`, `product_id`, `order_date`.
- Source: `olist_orders_dataset`, `olist_order_items_dataset`.

#### `fct_order_payments`: record payment transactions.
	
- Grain: Each line represents **1 payment installment for one unique order**.
- Primary key: (`order_id` + `payment_sequential`).
- Measures: `payment_installments`, `payment_value`.
- Foreign key: `customer_unique_id`, `order_date`.
- Source: `olist_order_payments_dataset`.

### **Dimension Tables**

#### `dim_customers`: customer list and customer information.

- Grain: Each line represents **1 unique customer**.
- Primary key: `customer_unique_id`.
- History: **SCD Type 1**. Location (`customer_zip_code_prefix`, `customer_city`, `customer_state`) is taken from the customer's latest order by `order_purchase_timestamp` (tie-break: `order_id`); earlier locations are not kept. See [Assumptions](#4-assumptions--decisions).
- Source: `olist_customers_dataset`, `olist_orders_dataset` (to find the latest order).

#### `dim_products`: product list and product information.
	
- Grain: Each line represents **1 unique product**.
- Primary key: `product_id`.
- Defaults: NULL`product_category_name`→`'unknown'`; 2 missing English names added by the seed` category_translation_patch
- Source: `olist_products_dataset`, `product_category_name_translation`, `category_translation_patch` (seed).

#### `dim_sellers`: seller list and seller information.
	
- Grain: Each line represents **1 unique seller**.
- Primary key: `seller_id`.
- Source: `olist_sellers_dataset`.

#### `dim_date`: contains information about the date.
	
- Grain: Each line represents **1 calendar date from `2016-01-01` to `2018-12-31`**.
- Primary key: `date`.
- Source: *add externally*.

## 3. Business Questions & KPIs

### KPI definitions

- **Monthly GMV (Q1):** The total value of goods (`order_value` in the `fct_orders` table) for orders with a "delivered" status, calculated by the order month (`order_date`).

- **Completed Orders Volume (Q1):** The total number of unique `order_id` with the status "delivered", grouped by order month/year (`order_date`).

- **AOV - Average Order Value (Q2):** Total GMV divided by the total number of completed orders within the same time period, calculated by order month/year (`order_date`).

- **Top 10 Product Categories by Revenue (Q3):** Total revenue contributed by each product category name, sorted in descending order, with the top 10.

- **Average Delivery Lead Time (Q4):** The average number of days from payment confirmation (`order_approved_at`) to successful delivery to the customer (`order_delivered_customer_date`), calculated only for orders with a "delivered" status.

 - **On-time Delivery Rate (Q5):** Percentage of orders delivered on and before the estimated delivery date (`order_estimated_delivery_date`).

- **Order Cancellation Rate (Q6):** The percentage of orders with a "canceled" status divided by the total number of all orders in the system.

- **Average review score (Q7):** The average review score of all orders in the system, grouped by order month/year (`order_date`).

### Mapping table

| #   | Business question                                                         | Fact table      | Dimension(s)  | Columns used                                                                         | KPI formula                                                                                                                                                                                                                    |
| --- | ------------------------------------------------------------------------- | --------------- | ------------- | ------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Q1a | How do total Monthly GMV change over time?                                | fct_orders      | dim_date      | order_value, order_status, order_date                                                | `SUM(order_value)`<br><br>*(only 'delivered' orders are counted, grouped by month)*                                                                                                                                            |
| Q1b | How do Completed Orders Volume change over time?                          | fct_orders      | dim_date      | order_id, order_status                                                               | `COUNT(order_id)`<br><br>*(only 'delivered' orders are counted)*                                                                                                                                                               |
| Q2a | What is the AOV?                                                          | fct_orders      | dim_date      | order_value, order_id, order_status                                                  | Total GMV divided by the total number of completed `order_id` within the same time period                                                                                                                                      |
| Q2b | How does order value vary across different price tiers?                   | fct_orders      | dim_date      | order_value, order_id, order_status                                                  | Tiers classification by percentile<br>- Low-Tier (Budget): below the 25th percentile<br>- Mid-Tier (Standard): from the 25th to the 75th percentile<br>- High-Tier (Premium): above the 75th percentile                        |
| Q3a | What are the top 10 highest-revenue categories?                           | fct_order_items | dim_products  | price, product_category_name_eng                                                     | `SUM(price)`<br><br>*(grouped by product category, sort in descending order and select the top 10, only 'delivered' orders are counted)*                                                                                       |
| Q3b | % contribution of each category                                           | fct_order_items | dim_products  | price, product_category_name_eng                                                     | `SUM(price) category / SUM(price) total`<br><br>*(only 'delivered' orders are counted)*                                                                                                                                        |
| Q4  | What is the average delivery time?                                        | fct_orders      | dim_customers | delivery_days, order_status, customer_state                                          | `AVG(delivery_days)`<br><br>*(only 'delivered' orders are counted)*                                                                                                                                                            |
| Q5a | What is the monthly On-time Delivery Rate?                                | fct_orders      | dim_date      | order_id, order_status, order_estimated_delivery_date, order_delivered_customer_date | `(COUNT(order_id where DATE(order_delivered_customer_date) <= DATE(order_estimated_delivery_date)) / COUNT(*)) * 100`<br><br>*(only 'delivered' orders are counted, grouped by month)*                                         |
| Q5b | Average days late                                                         | fct_orders      | dim_date      | order_id, order_status, order_estimated_delivery_date, order_delivered_customer_date | `AVG(number of days late)`<br><br>*(calculated only on delayed orders)*                                                                                                                                                        |
| Q6a | What is the monthly order cancellation rate?                              | fct_orders      | dim_date      | order_id, order_status, order_date                                                   | `(COUNT(order_id) where order_status = 'canceled' / COUNT(order_id)) * 100`<br><br>*(grouped by month; 'unavailable' orders are not counted as canceled, see Assumptions)*                                                     |
| Q6b | Categories have the highest cancellation rate, with at least min N orders | fct_order_items | dim_products  | order_id, order_status, order_date, product_category_name_eng                        | Use the median value (`50th percentile` of the total number of orders) in each category as the benchmark `N`.<br><br>*(164 `canceled` orders without items have no category and are excluded)*                                 |
| Q7a | What is the average review score per month?                               | fct_orders      | dim_date      | order_status, review_score, order_date                                               | `AVG(review_score)`<br><br>*(only 'delivered' orders are counted, grouped by month)*                                                                                                                                           |
| Q7b | % per rating tier                                                         | fct_orders      | dim_date      | order_status, review_score, order_date                                               | `COUNT by latest_review_score / total number of orders`<br><br>*(only 'delivered' orders with at least one review are counted, grouped by month, use the most recent review for each order, sorted by `review_creation_date`)* |

## 4. Assumptions & decisions

> [!NOTE]
> **`dim_customers` is a Type 1 slowly changing dimension (latest values only)**
>
> - **Decision:** `dim_customers` has one row per `customer_unique_id`. Location attributes (`customer_zip_code_prefix`, `customer_city`, `customer_state`) are taken from the customer's most recent order by `order_purchase_timestamp` (ties broken by `order_id`). Earlier values are overwritten, not kept as history.
> - **Rationale:** only 39 of 96,096 customers (0.04%) ever changed state, so keeping history adds complexity without changing any KPI.
> - **Trade-off:** for these 39 customers, all orders, including older ones, are reported under their latest state in state-level analysis (Q4b, delivery by region).
> - **Alternative considered:** Type 2 (one row per version, with `valid_from` / `valid_to`, built with dbt snapshots). Revisit if the share of customers who move grows, or if an analysis needs the state *at the time of the order*.
> - **Evidence:** see [Data profiling 4.7](docs/data_profiling.md#47-how-many-differentcustomer_statescan-acustomer_unique_idhave).

> [!NOTE]
> Why is **GMV** (Gross Merchandise Value) **included in freight** charges?
> 
> - **Decision:** GMV is defined as `SUM(price + freight_value)`: the total amount buyers pay for an order through the platform.
> - **Rationale:** This makes GMV reconcilable with `fct_order_payments.payment_value`, so the two fact tables can be cross-checked for data quality. Small differences (e.g. vouchers) are expected and investigated in the process.
> -  Profiling found 576 orders where payments differ from item value: 316 by rounding (≤ 0.05 BRL), 241 overpaid by 3,069.65 BRL in total (about 0.02% of GMV), and 19 underpaid. Voucher double-counting was ruled out; the overpaid gap grows with the number of installments (2% → 14%), consistent with credit-card interest. GMV therefore stays item-based, and `payment_value` is reported separately as cash collected. See [Data profiling 4.4](docs/data_profiling.md#44-does-the-totalpayment_valueof-each-order-matchsumprice--freight_value).
> - **Note that:** category-level revenue (Q3) uses `price` only, since `freight` is not attributable to a product category.

> [!NOTE]
> **Why`unavailable` orders are not counted as cancellations**?
>
> - **Decision:** orders with `order_status = 'unavailable'` are excluded from the numerator of the cancellation rate (Q6) and reported as a separate unavailability rate.
> - **Rationale:** in most cases, these orders contained no items (maybe out of stock on the seller side), while `canceled` orders are stopped by the customer or platform. The two have different causes and different owners.
> - **Evidence:** 603 of 609 `unavailable` orders have no rows in `olist_order_items_dataset`, see [Data profiling 4.2](docs/data_profiling.md#42-how-many-orders-have-no-items-and-what-is-their-status).
> - **Impact on KPIs:**
>   - Cancellation rate = `COUNTIF(order_status = 'canceled') / COUNT(*)`, where `COUNT(*)` counts all orders in the month
>   - Unavailability rate = `COUNTIF(order_status = 'unavailable') / COUNT(*)`

> [!NOTE]
> **Orders with several reviews: Why use AVG for Q7a but latest review for Q7b?**
>
> - **Decision:** Q7a (average score) uses the average of all reviews of an order. Q7b (% per rating tier) uses only the most recent review of each order, ordered by `review_creation_date` (ties broken by `review_answer_timestamp`).
> - **Rationale:** an average can be fractional (e.g. 3.5) and does not fit a 1–5 tier, while the latest review reflects the customer's final opinion and keeps Q7b at one row per order.
> - **Evidence:** 547 orders have more than one review, see [Data profiling 4.3](docs/data_profiling.md#43-can-an-order-have-multiple-reviews).
> - **Impact:** `fct_orders` exposes two columns: `review_score` (AVG) and `latest_review_score`.

> [!NOTE]
> **Delivered orders with missing lifecycle dates are excluded from delivery KPIs only**
>
> - **Decision:** each delivery KPI excludes delivered orders missing a date it needs: Q4 (delivery days) excludes 22 orders (8 without `order_delivered_customer_date`, 14 without `order_approved_at`); Q5 (on-time rate) excludes the 8 without a delivery date. The orders stay in all other KPIs (GMV, Q6, Q7).
> - **Rationale:** the dates cannot be reliably inferred, and 22 orders are 0.02% of delivered orders, so excluding them does not change the KPIs. Substituting `order_purchase_timestamp` was rejected because it would change the meaning of delivery days.
> - **Evidence:** see [Data profiling 4.6](docs/data_profiling.md#46-which-columns-contain-nulls).
> - **Impact:** `delivery_days` is NULL for these orders in `fct_orders`; Q4 and Q5 aggregate only non-NULL values.


