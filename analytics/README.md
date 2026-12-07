# Analytics and Power BI dashboard

A Power BI layer on top of the inventory service. `export_bi.py` runs six months of warehouse activity (June to
November 2026, 24 SKUs, 4 suppliers) through the real `InventoryService` and `TelemetryGateway`, then exports a star
schema as CSV. The `powerbi/` folder has everything needed to build the report from those files.

```bash
python analytics/export_bi.py      # rewrites analytics/data/*.csv and prints the KPI totals, in under a second
```

The run is seeded, so the same command always produces the same data. Pass `--days`, `--seed` or `--out` to change it.

## What the simulation does

Each simulated day:

1. **Deliveries arrive.** Purchase orders due today are booked in as `Receipt` movements. Suppliers have different
   lead times and late-delivery rates (SafeGuard Industrial runs late about 30% of the time).
2. **Demand ships.** Daily demand per SKU is Poisson, with a weekday pattern (quiet weekends) and a gentle quarterly
   cycle. A sale can't ship more than is on the shelf, so stockouts show up as days at zero.
3. **Shrinkage gets caught.** Now and then units go missing from a bin. The bin's weight reading goes to the
   gateway, which raises a `shrinkage` alert (and an `edge_anomaly` for big drops), and a cycle count writes the units
   off.
4. **Reorders get raised.** The service's own `reorder_suggestions()` decides what to order and how much, using
   30-day demand and supplier lead time.

Because every change goes through the service, the CHECK constraint and the audit hash chain apply throughout, and
the script confirms the chain is intact at the end. Purchase orders are tracked by the script itself, since the core
schema has no PO table.

## Data model

| Table (query name) | File | Grain | Rows |
|---|---|---|---|
| Products | `dim_product.csv` | one per SKU | 24 |
| Suppliers | `dim_supplier.csv` | one per supplier | 4 |
| Dates | `dim_date.csv` | one per day | 183 |
| Movements | `fact_movements.csv` | one per stock movement (Sale, Receipt, Write-off) | 3,099 |
| DailyStock | `fact_daily_stock.csv` | one per SKU per day: opening, in, out, closing | 4,392 |
| Alerts | `fact_alerts.csv` | one per sensor alert | 29 |
| PurchaseOrders | `fact_purchase_orders.csv` | one per PO, with expected vs actual delivery | 179 |
| ReorderSuggestions | `reorder_suggestions.csv` | what the service would order on the last day | 10 |

Relationships (all one-to-many, single direction):

```
Suppliers[SupplierID] ─▶ Products[SupplierID]
Products[SKU]  ─▶ Movements, DailyStock, Alerts, PurchaseOrders, ReorderSuggestions
Dates[Date]    ─▶ Movements[Date], DailyStock[Date], Alerts[Date], PurchaseOrders[OrderDate]
```

Supplier filters reach the facts through Products, so PurchaseOrders[SupplierID] stays unrelated to avoid an
ambiguous path.

## Build the report (Power BI Desktop, about 45 minutes)

1. **Load the data.** Paste the queries from `powerbi/load_queries.pq` (DataFolder first, set to your path), or use
   Get data > Text/CSV for each file and rename the tables to the query names above. The `.pq` file sets every
   column type and turns blank cells into nulls.
2. **Model.** Create the relationships above in Model view. Select Dates and choose Mark as date table on `Date`.
   Sort `Dates[Month]` by `Dates[MonthNo]`.
3. **Measures.** Add each measure from `powerbi/measures.dax` with New measure. Format the `%` ones as percentages.
   With no filters, the cards should match the totals the export script prints (also noted in the file).
4. **Theme.** View > Themes > Browse for themes > `powerbi/theme.json`.
5. **Pages.**

   **Stock health**
   - Cards: Closing Stock Value, Days of Cover, Stockout Rate, Items At or Below Reorder Point, Inventory Turnover
   - Line chart: Closing Stock Value by Dates[Date]
   - Clustered bar: Units Sold by Products[Category]
   - Table: ReorderSuggestions (SKU, ProductName, Qty, DaysOfCover, OrderQty), with conditional formatting on DaysOfCover
   - Slicers: Products[Category], Suppliers[SupplierName], Dates[YearMonth]

   **Shrinkage and suppliers**
   - Cards: Shrinkage %, Shrinkage Value, Shrinkage Alerts, PO On-Time %, Avg Lead Time Days
   - Stacked column: count of Alerts by Dates[YearMonth] and Alerts[AlertKind]
   - Bar: PO On-Time % by Suppliers[SupplierName]
   - Table: Products[SKU], Products[ProductName], Units Written Off, Shrinkage Value, sorted by value
   - Matrix: Units Sold by Products[Category] and Dates[Month], with Units Sold MoM %

6. **Save** the report as `analytics/powerbi/inventory_dashboard.pbix` and export a screenshot of each page to
   `analytics/powerbi/screenshots/`.

## Headline numbers (seed 42, full period)

| KPI | Value |
|---|---|
| Units sold | 9,483 |
| Sales value at cost | 77,367.55 |
| Closing stock value | 8,056.40 |
| Days of cover | 14.7 |
| Inventory turnover (6 months) | 8.55 |
| Stockout rate (SKU-days at zero) | 0.77% |
| Shrinkage (units written off / units out) | 0.94% |
| PO on-time rate | 87.0% |
| Average actual lead time | 6.3 days |
| SKUs at or below reorder point on the last day | 10 |

## Limits

- The data is simulated. Demand, delays and shrinkage come from simple random models, not a real warehouse.
- Values are at unit cost, since the schema has no selling price, so the turnover is cost-based.
