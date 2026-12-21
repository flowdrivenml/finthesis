//! A typed, stateless wallet consumer. No opening snapshot is assumed.
use finthesis_execution::balance;
use finthesis_numerical::{Domain, FixedPointDecoder};
use finthesis_sdk::execution::{Account, Balance, Change, Environment, Update};

fn main() {
    let account = Account {
        environment: Environment::BybitDemo,
        id: "synthetic",
    };
    let fields = Balance {
        account,
        time_ms: 1740000000000,
        kind: Update::Delta,
        asset: "USDT",
        total: Change::Value("10.50"),
        available: Change::Absent,
    };
    let cents = FixedPointDecoder::new(2, Domain::Signed).unwrap();
    let update = balance(account, "USDT", fields, &cents).unwrap();
    assert_eq!(update.available, Change::Absent);
    if let Change::Value(value) = update.total {
        println!("{} wallet total in cents = {}", update.asset, value.units());
    }
}
