//! Field semantics shared by the Python adapter and native strategy host.
//! Only a selected scalar is scaled. A nested record carries no converted data.
use num_bigint::BigInt;
use num_integer::Integer;
use num_rational::BigRational;
use num_traits::ToPrimitive;

/// Exact decimal input is opt-in. A binary float never goes through this parser.
pub(crate) fn decimal(text: &str) -> Result<BigRational, &'static str> {
    let bad = "需要有限十进制数";
    let (mantissa, exponent) = text.split_once(['e', 'E']).unwrap_or((text, "0"));
    let exp_digits = exponent.strip_prefix(['+', '-']).unwrap_or(exponent);
    if exp_digits.is_empty() || !exp_digits.bytes().all(|d| d.is_ascii_digit()) {
        return Err(bad);
    }
    let negative = mantissa.starts_with('-');
    let unsigned = mantissa.strip_prefix(['+', '-']).unwrap_or(mantissa);
    let (whole, tail) = unsigned.split_once('.').unwrap_or((unsigned, ""));
    if (whole.is_empty() && tail.is_empty())
        || !whole
            .bytes()
            .chain(tail.bytes())
            .all(|d| d.is_ascii_digit())
    {
        return Err(bad);
    }
    let digits = [whole, tail].concat();
    let digits = digits.trim_start_matches('0');
    if digits.is_empty() {
        return Ok(BigRational::from_integer(0.into()));
    }
    // Match the Loader's decimal input bound before allocating a power of ten.
    let exponent = exponent
        .parse::<i32>()
        .map_err(|_| "十进制数超过 4096 位")?;
    let e = i64::from(exponent) - tail.len() as i64;
    if digits.len() > 4096 || e < -4095 || digits.len() as i64 + e > 4096 {
        return Err("十进制数超过 4096 位");
    }
    let n = BigInt::parse_bytes(digits.as_bytes(), 10).ok_or(bad)?;
    let n = if negative { -n } else { n };
    let factor = BigInt::from(10u8).pow(e.unsigned_abs() as u32);
    Ok(if e < 0 {
        BigRational::new(n, factor)
    } else {
        BigRational::from_integer(n * factor)
    })
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Field {
    Child(&'static str),
    Plain,
    Id,
    OrderId,
    Count,
    WideCount,
    Amount,
    Total,
    Rate,
    Quantity,
    Quote,
    Volume,
    Weighted,
    Industry,
}
use Field::*;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Width {
    U32,
    U64,
    I64,
    I128,
    Unbounded,
}

#[derive(Clone, Copy, Debug)]
pub(crate) struct Scale {
    pub digits: Option<u32>,
    pub width: Width,
}

// World precisions fit in i128. Weighted aggregates can use up to twice
// as many digits and continue to use the arbitrary-precision path.
pub(crate) const POW10: [i128; 39] = {
    let mut a = [1; 39];
    let mut i = 1;
    while i < a.len() {
        a[i] = 10 * a[i - 1];
        i += 1;
    }
    a
};

pub(crate) fn factor(digits: u32) -> BigInt {
    POW10
        .get(digits as usize)
        .map_or_else(|| BigInt::from(10u8).pow(digits), |&n| n.into())
}

impl Scale {
    pub fn check(&self, n: i128) -> Result<i128, &'static str> {
        match self.width {
            Width::U32 if u32::try_from(n).is_err() => Err("超出 u32 范围"),
            Width::U64 if u64::try_from(n).is_err() => Err("超出 u64 范围"),
            Width::I64 if i64::try_from(n).is_err() => Err("超出 i64 范围"),
            _ => Ok(n),
        }
    }

    pub fn encode(&self, x: &BigRational) -> Result<i128, &'static str> {
        let digits = self.digits.ok_or("需要整数")?;
        let scaled = x.numer() * factor(digits);
        // floor works on both sides of zero. Keep the full remainder until here.
        let (q, r) = scaled.div_mod_floor(x.denom());
        let twice = r << 1usize;
        let up = twice > *x.denom() || (twice == *x.denom() && q.is_odd());
        let n = (q + u8::from(up)).to_i128().ok_or("超出整数范围")?;
        self.check(n)
    }
}

impl Field {
    pub fn needs_good(self) -> bool {
        matches!(self, Quantity | Quote | Volume | Weighted)
    }

    pub fn scale(
        self,
        precision: Option<u32>,
        rate_precision: Option<u32>,
        good: Option<u32>,
    ) -> Result<Scale, &'static str> {
        use Width::*;
        if precision.into_iter().chain(rate_precision).any(|d| d > 38) {
            return Err("精度须为 0..38");
        }
        let p = || precision.ok_or("缺少 precision");
        let r = || rate_precision.ok_or("缺少 rate_precision");
        let g = || good.ok_or("无法确定单位，缺少 good_id");
        let (digits, width) = match self {
            Child(_) => return Err("需要标量字段"),
            Id => (None, U32),
            OrderId => (None, U64),
            Count => (None, I64),
            WideCount => (None, I128),
            Plain => (None, Unbounded),
            Amount => (Some(p()?), I64),
            Total => (Some(p()?), I128),
            Rate => (Some(r()?), I64),
            Quantity | Volume => (
                if g()? == 1 { None } else { Some(p()?) },
                if self == Quantity { I64 } else { I128 },
            ),
            Quote => (Some(if g()? == 0 { r()? } else { p()? }), I64),
            Weighted => (
                Some(match g()? {
                    0 => p()? + r()?,
                    1 => p()?,
                    _ => 2 * p()?,
                }),
                I128,
            ),
            Industry => (Some(p()?), Unbounded),
        };
        Ok(Scale { digits, width })
    }
}

/// Good-specific plan queues fix the unit even for a partial search or edit.
pub(crate) fn plan_field(queue: &str, key: &str) -> Option<Field> {
    Some(match (queue, key) {
        ("employment" | "labor_orders", "qty") => Count,
        ("goods" | "goods_orders" | "loans" | "loan_orders", "qty") => Amount,
        ("loans", "price") | ("loan_orders", "price_min" | "price_max") => Rate,
        ("goods" | "employment", "price")
        | ("goods_orders" | "labor_orders", "price_min" | "price_max") => Amount,
        _ => return None,
    })
}

/// Shape of one child at a known record boundary. No fallback by field name.
/// Plural nodes represent maps or sequences, including positional v9 records.
pub(crate) fn field(record: &str, key: &str) -> Option<Field> {
    if let Some(queue) = record.strip_prefix("plan.") {
        return plan_field(queue, key);
    }
    Some(match (record, key) {
        ("Fill", "qty") | ("Order" | "Listing", "qty") => Quantity,
        ("Fill", "price") | ("Order" | "Listing", "price_min" | "price_max") => Quote,
        (
            "Fill" | "Order" | "Listing",
            "duration" | "deleted_at" | "created_at" | "seller_id" | "buyer_id" | "good_id",
        ) => Id,
        ("Fill" | "Order", "ask_order" | "bid_order" | "order_id") => OrderId,
        (
            "Order",
            "principal" | "quantity" | "min_price" | "max_price" | "min_wage" | "max_wage",
        ) => Amount,
        ("Order", "min_rate" | "max_rate") => Rate,
        ("Order", "headcount") => Count,
        ("Order", "pending") => Child("Pending"),
        ("Orders", _) => Child("Order"),
        ("Matches", _) => Child("Fills"),
        ("Fills", _) => Child("Fill"),
        ("Payments", _) => Child("Payment"),
        ("Payment", "1") => Amount,
        ("Listings", _) => Child("Listing"),
        ("Pending", "goods" | "net" | "tax") => Amount,
        ("Receipt", "price" | "qty" | "tax") => Amount,
        ("Debt", "outstanding" | "cash" | "payment") | ("Payroll", "earned") => Amount,
        ("Debt", "wage") | ("Order", "status") => Plain,
        ("Debts", _) => Child("Debt"),
        ("Payrolls", _) => Child("Payroll"),
        ("Subject", "wage_per_tick") => Amount,
        ("Subject", "income") => Total,
        ("Subject", "ledger") => Child("Ledger"),
        ("Subject", "orders") => Child("Orders"),
        ("Subject", "debts") => Child("Debts"),
        ("Subject", "payroll") => Child("Payrolls"),
        ("Subjects", _) => Child("Subject"),
        ("Ledger", _) => Child("Balance"),
        ("Balance", "hold" | "in_transit" | "gone") | ("Amounts", _) => Amount,
        ("Totals", _) => Total,
        ("Case", "cash" | "accrued_wages") => Amount,
        ("Case", "inventory") => Child("Amounts"),
        ("Case", "claims" | "debts") => Child("Debts"),
        ("Case", "pending_orders") => Child("Transits"),
        ("Cases", _) => Child("Case"),
        ("Transit", "qty" | "net") => Amount,
        ("Transits", _) => Child("Transit"),
        ("SettleInKind", "qty" | "amount")
        | ("Auction", "qty" | "price")
        | ("TransferAsset", "qty")
        | ("WriteOff", "amount") => Amount,

        ("World", "holdings" | "deposit" | "wage" | "initial_mi" | "inputs" | "outputs") => Amount,
        ("World" | "Definition", "tax_ratio") | ("gov", _) => Plain,
        ("Definition", "households") => Child("HouseholdRows"),
        ("Definition", "enterprises") => Child("EnterpriseRows"),
        ("Definition", "recipes") => Child("RecipeRows"),
        ("Definition", "initial_mi") => Child("Amounts"),
        ("Definition", "holdings") => Child("Holdings"),
        ("Holdings", _) => Child("Holding"),
        ("Holding", "2") => Amount,
        ("HouseholdRows", _) => Child("Household"),
        ("Household", "0" | "population") => Count,
        ("Household", "1" | "deposit") => Amount,
        ("EnterpriseRows", _) => Child("Enterprise"),
        ("Enterprise", "1" | "wage") => Amount,
        ("RecipeRows", _) => Child("Recipe"),
        ("Recipe", "0" | "1" | "inputs" | "outputs") => Child("Amounts"),
        ("Recipe", "2" | "workers") => Count,
        ("Recipe", "3" | "duration") => Id,
        (
            "Industry",
            "opening" | "closing_on_hand" | "targets" | "final_demand" | "per_capita" | "output"
            | "consumption" | "capacity_gaps" | "signed_output",
        ) => Industry,
        ("Industry", "multiples" | "coefficient") => Plain,
        ("IndustrySchedule", _) => Child("IndustryEvent"),
        ("IndustryEvent", "qty") => Industry,
        ("IndustryReport", "flows") => Child("IndustryFlows"),
        ("IndustryFlows", _) => Child("IndustryFlow"),
        (
            "IndustryFlow",
            "produced"
            | "consumed"
            | "final_use"
            | "in_transit"
            | "on_hand"
            | "material_gap"
            | "before_first_arrival_gap"
            | "balance_error",
        ) => Industry,
        ("IndustryReport", "outputs") => Child("IndustryOutputs"),
        ("IndustryOutputs", _) => Child("IndustryOutput"),
        ("IndustryOutput", "target" | "available" | "gap") => Industry,
        ("IndustryReport", "inventory") => Child("IndustryStockRows"),
        ("IndustryStockRows", _) => Child("IndustryStock"),
        ("IndustryStock", "2") => Industry,

        ("mi", "goods") => Child("GoodsQuotes"),
        ("mi", "loans") => Child("mi.loans"),
        ("mi", "labor") => Child("mi.labor"),
        ("mi", "price") => Amount,
        ("GoodsQuotes", _) => Child("mi.goods"),
        (
            "mi.goods" | "mi.loans",
            "volume" | "demand" | "supply" | "unfilled_supply" | "unfilled_demand",
        )
        | ("mi.goods", "turnover")
        | ("mi.loans", "due_amount" | "default_amount") => Total,
        (
            "mi.labor",
            "volume" | "demand" | "supply" | "unfilled_supply" | "unfilled_demand" | "layoffs",
        )
        | ("mi.goods" | "mi.loans" | "mi.labor", "trades")
        | ("mi.loans", "defaults") => WideCount,
        ("mi.goods", "price_avg" | "price_high" | "price_low")
        | ("mi.labor", "wage_avg" | "wage_high" | "wage_low") => Amount,
        ("mi.loans", "rate_avg" | "rate_high" | "rate_low") => Rate,
        ("mi.loans", "duration_avg") => Plain,
        ("gi", "entities") => Child("Entities"),
        ("Entities", _) => Child("gi.entities"),
        ("gi.entities", "cash") | ("gi.enterprises", "wage") => Amount,
        ("gi.entities", "inventory") => Child("Amounts"),
        ("gi", "enterprises") => Child("Enterprises"),
        ("Enterprises", _) => Child("gi.enterprises"),
        ("gi", "recipes") => Child("RecipeRows"),
        ("gi", "transit") => Child("Transits"),
        ("gi" | "Business" | "Basis", "debts") => Child("Debts"),
        ("gi.total", "cash" | "inventory") => Total,
        ("gi.total", "population" | "employed") => WideCount,

        ("Snapshot", "business") => Child("Business"),
        ("Snapshot", "book") => Child("Book"),
        ("Snapshot", "ledger") => Child("LedgerState"),
        ("Snapshot", "pending") => Child("PendingRows"),
        ("Snapshot", "gi") => Child("gi"),
        ("Snapshot", "mi") => Child("Amounts"),
        ("Snapshot", "market") => Child("mi"),
        ("Snapshot", "initial") => Child("Totals"),
        ("Snapshot", "initial_hold") => Child("Holdings"),
        ("Snapshot", "basis") => Child("Basis"),
        ("Snapshot", "schedule") => Child("Schedule"),
        ("Snapshot", "history") => Child("History"),
        ("LedgerState", "rows") => Child("Rows"),
        ("Rows", _) => Child("Slots"),
        ("Slots", _) => Child("Slot"),
        ("Slot", "bal") => Child("Amounts"),
        ("Book", "orders") => Child("Orders"),
        ("PendingRows", _) => Child("Pending"),
        ("Schedule", "queues") => Child("Queues"),
        ("Schedule", "requests") => Child("Requests"),
        ("Queues", _) => Child("Queue"),
        ("Queue", "goods" | "loans" | "employment") => Child("Fills"),
        ("Requests", _) => Child("Request"),
        ("Request", "listings") => Child("Listings"),
        ("Business", "definition") => Child("Definition"),
        ("Business", "income" | "inputs" | "outputs") => Child("Totals"),
        ("Business", "payroll") => Child("Payrolls"),
        ("Business", "tasks") => Child("Tasks"),
        ("Tasks", _) => Child("Task"),
        ("Task", "started") => Child("Recipe"),
        ("Basis", "outstanding") => Child("Amounts"),
        ("History", _) => Child("Flows"),
        ("Flows", _) => Child("Flow"),
        ("Flow", "volume") => Volume,
        ("Flow", "high" | "low") => Quote,
        ("Flow", "weighted") => Weighted,
        ("Flow", "duration" | "due" | "unpaid" | "turnover") => Total,

        ("Result", "reports") => Child("Reports"),
        ("Result", "bankrupt") => Child("BankruptRows"),
        ("BankruptRows", _) => Child("Bankrupt"),
        ("Bankrupt", "cash") => Amount,
        ("Bankrupt", "inventory") => Child("Amounts"),
        ("Bankrupt", "outstanding") => Total,
        ("Reports", _) => Child("Report"),
        ("Result" | "Report", "defaults") => Child("Defaults"),
        ("Defaults", _) => Child("Default"),
        ("Default", "default_amount") => Amount,
        ("Report", "moves") => Child("Moves"),
        ("Moves", _) => Child("Move"),
        ("Move", "qty" | "4") => Amount,
        ("Move", "kind" | "0" | "src" | "dst") => Plain,
        ("Move", "good_id" | "tick") => Id,
        ("Move", "seq") => OrderId,
        ("Report", "accepted") => Child("Accepted"),
        ("Accepted", _) => Child("Acceptance"),
        _ => return None,
    })
}

/// Nullable fields in the published tables and v9 checkpoint. Required prices
/// and quantities still go through the normal numeric and business checks.
pub(crate) fn nullable(record: &str, key: &str) -> bool {
    matches!(
        (record, key),
        ("mi.goods" | "mi.loans" | "mi.labor", _)
            | ("IndustryFlow" | "IndustryOutput" | "IndustryStock", _)
            | ("Listing", "duration")
            | ("Flow", "low" | "high")
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn category_and_scale_are_independent() {
        let unit = |field: Field, id| field.scale(Some(2), Some(6), id).unwrap().digits;
        assert_eq!(unit(Quote, Some(0)), Some(6));
        assert_eq!(unit(Quote, Some(1)), Some(2));
        assert_eq!(unit(Quantity, Some(1)), None);
        assert_eq!(unit(Quantity, Some(2)), Some(2));
        assert!(Quote.scale(Some(2), Some(6), None).is_err());
        assert!(Quote.scale(Some(2), None, Some(0)).is_err());
        assert!(Amount.scale(Some(39), None, None).is_err());
        assert_eq!(unit(Weighted, Some(0)), Some(8));
        assert_eq!(unit(Weighted, Some(1)), Some(2));
        assert_eq!(unit(Weighted, Some(2)), Some(4));
    }

    #[test]
    fn ties_and_wide_totals() {
        let prices = Amount.scale(Some(2), None, None).unwrap();
        for (n, expected) in [(1245, 124), (1255, 126), (-1245, -124), (-1255, -126)] {
            assert_eq!(
                prices.encode(&BigRational::new(n.into(), 1000.into())),
                Ok(expected)
            );
        }
        let total = Total.scale(Some(2), None, None).unwrap();
        let x = BigRational::new((1u128 << 63).into(), 100.into());
        assert_eq!(total.encode(&x), Ok(1i128 << 63));
        assert!(prices.encode(&x).is_err());
        let binary = BigRational::from_float(2.675).unwrap();
        assert_eq!(prices.encode(&binary), Ok(267));
    }
}
