```mermaid
flowchart TD
    R["Runtime"]

    R --> T1["WebSocket Transport"]
    R --> T2["WebSocket Transport"]
    R --> H["HTTP Transport"]

    subgraph EX["Exchange · Bybit"]
        direction TB
        E["Endpoints and Feed Definitions"]
        P["Subscription Protocol"]
        HB["Heartbeat Policy"]
        C["Message Classification"]
        D["Native Decoders"]
        N["Normalization"]
        I["Integrity Policies"]
        REC["Recovery Policies"]

        E --> P
        E --> HB
        P --> C
        C --> D
        D --> N
        N --> I
        I --> REC
    end

    T1 --> P
    T2 --> P
    H --> REC

    I --> S1["Trade Stream"]
    I --> S2["Depth Stream"]

    S1 --> M["Ordering and Merge"]
    S2 --> M

    M --> V["Conversion"]

    classDef optional stroke-dasharray: 5 5
    class N,REC,V optional
```
```
