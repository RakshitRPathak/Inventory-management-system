// Power Query (M) for loading analytics/data/*.csv with the right column types.
// In Power BI Desktop: Home > Transform data > New Source > Blank Query > Advanced Editor, paste one block,
// then rename the query to the name in its header comment. Start with DataFolder.

// ===== DataFolder (parameter) =====  set to your own path, ending with a backslash
"C:\Users\you\Inventory-management-system\analytics\data\" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]

// ===== Products =====
let
    Source = Csv.Document(File.Contents(DataFolder & "dim_product.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Headers, {
        {"SKU", type text}, {"ProductName", type text}, {"Category", type text}, {"SupplierID", Int64.Type},
        {"UnitCost", Currency.Type}, {"UnitWeightKg", type number}, {"ReorderPoint", Int64.Type}, {"BinID", type text}}, "en-US")
in
    Typed

// ===== Suppliers =====
let
    Source = Csv.Document(File.Contents(DataFolder & "dim_supplier.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Headers, {
        {"SupplierID", Int64.Type}, {"SupplierName", type text}, {"LeadDays", Int64.Type}}, "en-US")
in
    Typed

// ===== Dates =====
let
    Source = Csv.Document(File.Contents(DataFolder & "dim_date.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Headers, {
        {"Date", type date}, {"Year", Int64.Type}, {"MonthNo", Int64.Type}, {"Month", type text},
        {"YearMonth", type text}, {"WeekNo", Int64.Type}, {"Weekday", type text}, {"WeekdayNo", Int64.Type},
        {"IsWeekend", type logical}}, "en-US")
in
    Typed

// ===== Movements =====
let
    Source = Csv.Document(File.Contents(DataFolder & "fact_movements.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Headers, {
        {"MovementID", Int64.Type}, {"Date", type date}, {"SKU", type text}, {"MovementType", type text},
        {"Delta", Int64.Type}, {"Units", Int64.Type}, {"ValueAtCost", Currency.Type}, {"User", type text}}, "en-US")
in
    Typed

// ===== DailyStock =====
let
    Source = Csv.Document(File.Contents(DataFolder & "fact_daily_stock.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Headers, {
        {"Date", type date}, {"SKU", type text}, {"OpeningQty", Int64.Type}, {"UnitsIn", Int64.Type},
        {"UnitsOut", Int64.Type}, {"ClosingQty", Int64.Type}, {"ClosingValue", Currency.Type}, {"IsStockout", type logical}}, "en-US")
in
    Typed

// ===== Alerts =====
let
    Source = Csv.Document(File.Contents(DataFolder & "fact_alerts.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Blanks = Table.ReplaceValue(Headers, "", null, Replacer.ReplaceValue, {"SKU", "UnitDiff"}),
    Typed = Table.TransformColumnTypes(Blanks, {
        {"AlertID", Int64.Type}, {"Date", type date}, {"SKU", type text}, {"BinID", type text},
        {"AlertKind", type text}, {"UnitDiff", Int64.Type}}, "en-US")
in
    Typed

// ===== PurchaseOrders =====
let
    Source = Csv.Document(File.Contents(DataFolder & "fact_purchase_orders.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Blanks = Table.ReplaceValue(Headers, "", null, Replacer.ReplaceValue, {"ReceivedDate", "ActualLeadDays", "OnTime"}),
    Typed = Table.TransformColumnTypes(Blanks, {
        {"POID", type text}, {"SKU", type text}, {"SupplierID", Int64.Type}, {"OrderDate", type date},
        {"ExpectedDate", type date}, {"ReceivedDate", type date}, {"Qty", Int64.Type}, {"ValueAtCost", Currency.Type},
        {"ActualLeadDays", Int64.Type}, {"OnTime", type logical}, {"Status", type text}}, "en-US")
in
    Typed

// ===== ReorderSuggestions =====
let
    Source = Csv.Document(File.Contents(DataFolder & "reorder_suggestions.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Blanks = Table.ReplaceValue(Headers, "", null, Replacer.ReplaceValue, {"DaysOfCover"}),
    Typed = Table.TransformColumnTypes(Blanks, {
        {"SKU", type text}, {"ProductName", type text}, {"Qty", Int64.Type}, {"DailyDemand", type number},
        {"DaysOfCover", type number}, {"OrderQty", Int64.Type}}, "en-US")
in
    Typed
