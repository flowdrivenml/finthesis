 Crate | What it provides | How Builder uses it |
|---|---|---|
| `marketforge-websocket` | Tokio + Tungstenite transport with Rustls, timeouts, frame and message limits, and bounded read-ahead. Each connection has one owner and no implicit retry. | Fixed transport for generated trade and depth instances. |
| `marketforge-http` | Hyper HTTP/1.1 + Rustls client with bounded request and response sizes, deadlines, and optional reuse of one connection. | Fixed client for supported REST depth snapshots. |
| `marketforge-exchanges` | Catalog for **Binance, Bybit, Bitget, OKX, and Gate.io**. Describes endpoints, products, feeds, JSON/SBE formats, protocol rules, and known gaps. | Resolves the selected venue, market, and feed. Catalog coverage varies by combination. |
| `marketforge-subscription` | Venue-specific subscribe requests, acknowledgement state, and control/data frame classification. Includes SBE header handling for supported feeds. | Builder wires the protocol for the chosen feed and assigns subscriptions to connection owners. |
| `marketforge-heartbeat` | Active policies for Bybit, Bitget, OKX, and Gate spot/futures. Binance uses the transport’s WebSocket control-frame handling. | Derived from the selected feed rather than chosen separately. |
| `marketforge-auth` | Signed REST and authenticated WebSocket building blocks for Bybit Demo/Testnet and OKX Demo, with clock and request budgets. | Outside the generated market-data path. Venue execution acceptance remains open. |


