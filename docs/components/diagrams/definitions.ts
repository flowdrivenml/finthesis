export type Role =
  | "source"
  | "acquisition"
  | "normalization"
  | "merge"
  | "configuration"
  | "verification"
  | "publication"
  | "registry"
  | "decision"
  | "optional"
  | "failure"
  | "recovery"
  | "research"
  | "evidence"
  | "processing"
  | "conversion";
export const connections = {
  processing: "text-muted",
  optional: "choice",
  metadata: "time",
  dependency: "word",
  retry: "choice",
  recovery: "choice",
  failure: "down-text",
  lineage: "up-text",
} as const;
export type Kind = keyof typeof connections;
export interface Diagram {
  caption: string;
  view:
    | "decisions"
    | "branches"
    | "pipeline"
    | "layers"
    | "events"
    | "valuation"
    | "steps";
  direction?: "LR" | "TB";
  title: string;
  nodes: Record<string, [Role, string]>;
  groups?: Record<string, string[]>;
  edges: [source: string, target: string, label?: string, kind?: Kind][];
}

export const diagrams = {
  publication: {
    caption:
      "Parquet holds the observations. SQLite maps normalized and merged publications to files. Converted outputs have separate work references.",
    view: "layers",
    title: "Publication, files and registry records",
    groups: {
      Preparation: ["Raw", "Task", "Job"],
      Filesystem: ["Pub", "Primary", "Evidence", "Groups"],
      "SQLite registry and index": ["RP", "RF", "Index"],
    },
    nodes: {
      Raw: ["source", "Managed raw copy"],
      Task: ["normalization", "Normalization task"],
      Job: ["configuration", "Engine job"],
      Pub: ["publication", "Committed Engine publication"],
      Primary: ["publication", "Primary Parquet files"],
      Evidence: ["evidence", "Manifest and supporting artifacts"],
      Groups: ["publication", "Parquet row groups"],
      RP: ["registry", "Registry publication when registered"],
      RF: ["registry", "Registered primary-file records"],
      Index: ["registry", "Indexed converted output when supported"],
    },
    edges: [
      ["Raw", "Task"],
      ["Task", "Job"],
      ["Job", "Pub", undefined, "dependency"],
      ["Pub", "Primary", undefined, "lineage"],
      ["Pub", "Evidence", undefined, "metadata"],
      ["Primary", "Groups", undefined, "lineage"],
      ["Pub", "RP", undefined, "metadata"],
      ["RP", "RF", undefined, "metadata"],
      ["Primary", "RF", undefined, "metadata"],
      ["Pub", "Index", undefined, "metadata"],
    ],
  },
  reuse: {
    caption:
      "Check the existing claim and verify physical evidence before reusing or recovering output.",
    title: "Work reuse and verification",
    view: "decisions",
    groups: {
      Resolve: ["Selection", "Lookup", "Reuse", "Wait"],
      Materialize: ["Job", "Stage", "Failure", "Commit"],
      Verify: ["Verify", "Diagnose", "Finish", "Recover", "Ready"],
    },
    nodes: {
      Selection: ["configuration", "Resolved selection"],
      Lookup: ["decision", "Verified equivalent work exists?"],
      Reuse: ["verification", "Return existing identities"],
      Wait: ["evidence", "Inspect in-progress work"],
      Job: ["configuration", "Prepare and validate exact work"],
      Stage: ["processing", "Materialize in staging"],
      Failure: ["failure", "Inspect retained diagnostics"],
      Commit: ["publication", "Committed publication"],
      Verify: ["decision", "Physical verification passes?"],
      Diagnose: ["failure", "Inspect publication and verification evidence"],
      Finish: ["registry", "Register or index as supported"],
      Recover: ["recovery", "Recover using retained evidence"],
      Ready: ["verification", "Verified output is discoverable"],
    },
    edges: [
      ["Selection", "Lookup", undefined, "dependency"],
      ["Lookup", "Reuse", "Yes"],
      ["Lookup", "Wait", "Already claimed", "metadata"],
      ["Lookup", "Job", "No claim"],
      ["Job", "Stage", undefined, "dependency"],
      ["Stage", "Failure", "Failure before commit", "failure"],
      ["Stage", "Commit", "Commit"],
      ["Commit", "Verify", undefined, "lineage"],
      ["Verify", "Diagnose", "No", "failure"],
      ["Verify", "Finish", "Yes", "metadata"],
      ["Finish", "Recover", "Pending or failed", "recovery"],
      ["Recover", "Finish", undefined, "retry"],
      ["Finish", "Ready", "Complete"],
    ],
  },
  architecture: {
    caption:
      "Forge coordinates work. The Engine publishes files that researchers can also open directly.",
    view: "layers",
    title: "Historical architecture",
    groups: {
      Forge: ["U", "F", "DB"],
      "Files and processing": ["RAW", "JOB", "ENG", "PUB"],
      Research: ["READ"],
    },
    nodes: {
      U: ["configuration", "Studio, Python and CLI"],
      F: ["processing", "Forge orchestration"],
      DB: ["registry", "SQLite registry"],
      RAW: ["source", "Managed source files"],
      JOB: ["configuration", "Prepared jobs and retained evidence"],
      ENG: ["processing", "Normalize, Merge or Convert"],
      PUB: ["publication", "Published datasets"],
      READ: ["research", "Dataset discovery and inspection"],
    },
    edges: [
      ["U", "F", undefined, "dependency"],
      ["F", "DB", "Registry metadata", "metadata"],
      ["DB", "F", "Registry metadata"],
      ["F", "RAW", "Acquire or import"],
      ["F", "JOB", "Prepare and supervise"],
      ["JOB", "ENG", undefined, "dependency"],
      ["RAW", "ENG", "Normalize inputs"],
      ["PUB", "ENG", "Merge or Convert inputs", "lineage"],
      ["ENG", "PUB", "Finalize output"],
      ["PUB", "F", "Verified evidence", "lineage"],
      ["PUB", "READ", "Scan files and manifests", "lineage"],
      ["DB", "READ", "Registry-backed inspection"],
    ],
  },
  normalization: {
    caption:
      "Raw observations become canonical rows. A failed policy check stops publication.",
    view: "layers",
    groups: {
      Prepare: ["Inputs", "Preflight", "Streams", "Admission"],
      Transform: ["Routing", "Workers", "Reconciliation", "Writers"],
      Check: ["Metrics", "Finalization", "Valid"],
      Outcome: ["Publication", "Result", "Failure"],
    },
    title: "Normalization and reconciliation",
    nodes: {
      Inputs: ["configuration", "Resolved jobs and runtime settings"],
      Preflight: ["verification", "Validate jobs, sources, and output paths"],
      Streams: ["normalization", "Group compatible source tasks into streams"],
      Admission: ["processing", "Admit work within shared resource budgets"],
      Routing: ["source", "Read sources and route family instruments"],
      Workers: ["normalization", "Normalize trades or depth observations"],
      Reconciliation: ["normalization", "Spool, order, and reconcile"],
      Writers: ["publication", "Write canonical data and event evidence"],
      Metrics: ["evidence", "Task metrics and source evidence"],
      Finalization: [
        "verification",
        "Aggregate reports and validate staged output",
      ],
      Valid: ["decision", "Policies and manifest valid?"],
      Publication: ["publication", "Write checksums and publish directory"],
      Failure: ["failure", "Failed result and retained diagnostics"],
      Result: ["verification", "Completed job result"],
    },
    edges: [
      ["Inputs", "Preflight", undefined, "dependency"],
      ["Preflight", "Streams"],
      ["Streams", "Admission"],
      ["Admission", "Routing"],
      ["Routing", "Workers"],
      ["Workers", "Reconciliation", "Trades and reconciled depth"],
      ["Workers", "Writers", "Strict single-source depth"],
      ["Reconciliation", "Writers"],
      ["Workers", "Metrics", undefined, "metadata"],
      ["Reconciliation", "Metrics", undefined, "metadata"],
      ["Writers", "Finalization", undefined, "lineage"],
      ["Metrics", "Finalization"],
      ["Finalization", "Valid"],
      ["Valid", "Publication", "Yes"],
      ["Valid", "Failure", "No", "failure"],
      ["Publication", "Result", undefined, "lineage"],
    ],
  },
  routing: {
    view: "layers",
    groups: {
      Resolve: ["Archive", "Decode", "Identity", "Filtered"],
      "Instrument A": ["SpoolA", "WorkerA", "StreamA"],
      "Instrument B": ["SpoolB", "WorkerB", "StreamB"],
    },
    caption:
      "One decode separates selected instruments and records evidence for filtered rows.",
    title: "Family routing",
    nodes: {
      Archive: ["source", "Family archive or member"],
      Decode: ["processing", "One forward decode"],
      Identity: ["configuration", "Resolve native identity and selection"],
      SpoolA: ["source", "Decoded spool A"],
      SpoolB: ["source", "Decoded spool B"],
      Filtered: ["evidence", "Filtered-record evidence"],
      WorkerA: ["processing", "Concrete worker A"],
      WorkerB: ["processing", "Concrete worker B"],
      StreamA: ["normalization", "Stream A processing"],
      StreamB: ["normalization", "Stream B processing"],
    },
    edges: [
      ["Archive", "Decode"],
      ["Decode", "Identity"],
      ["Identity", "SpoolA", "Selected instrument A", "dependency"],
      ["Identity", "SpoolB", "Selected instrument B", "dependency"],
      ["Identity", "Filtered", "Unselected record", "metadata"],
      ["SpoolA", "WorkerA"],
      ["SpoolB", "WorkerB"],
      ["WorkerA", "StreamA"],
      ["WorkerB", "StreamB"],
    ],
  },
  ordering: {
    caption:
      "Causal merge compares available stream heads. Replay follows output order even when timestamps regress.",
    view: "events",
    title: "Ordering and reconstruction",
    nodes: {
      J: ["configuration", "Resolved merge job and runtime"],
      R: ["verification", "Verify inputs and stream declarations"],
      N: ["source", "Normalized publications"],
      I: ["processing", "Build trade and depth inventories"],
      O: ["decision", "Timeline ordering"],
      T: ["processing", "Plan time partitions"],
      C: ["configuration", "Select reconstruction dependencies"],
      L: ["merge", "Merge event references"],
      V: ["verification", "Validate logical timeline"],
      M: ["processing", "Materialize canonical payloads"],
      P: ["verification", "Validate physical output"],
      E: ["evidence", "Build manifest and publication evidence"],
      F: ["publication", "Publish merged dataset"],
    },
    edges: [
      ["J", "R", undefined, "dependency"],
      ["N", "R"],
      ["R", "I"],
      ["I", "O"],
      ["O", "T", "Chronological"],
      ["O", "C", "Causal"],
      ["T", "L"],
      ["C", "L", undefined, "dependency"],
      ["L", "V"],
      ["V", "M"],
      ["N", "M", "Canonical rows and event metadata"],
      ["M", "P"],
      ["P", "E", undefined, "metadata"],
      ["E", "F"],
    ],
  },
  materialization: {
    view: "layers",
    groups: {
      Plan: ["T", "W", "I", "P"],
      Reconstruct: ["D", "R", "E"],
      Write: ["B", "F"],
    },
    caption:
      "Readers recover the payloads in the order established by the validated event references.",
    title: "Merge materialization",
    nodes: {
      T: ["verification", "Validated logical references"],
      W: ["processing", "Whole-event windows"],
      P: ["configuration", "Canonical read planner"],
      I: ["source", "File and row-group inventories"],
      D: ["processing", "Forward canonical readers"],
      R: ["merge", "Restore event and slice order"],
      B: ["merge", "Trade, depth, or combined builder"],
      E: ["evidence", "Depth event metadata"],
      F: ["publication", "Physical Parquet parts"],
    },
    edges: [
      ["T", "W"],
      ["W", "P"],
      ["I", "P"],
      ["P", "D", undefined, "dependency"],
      ["D", "R"],
      ["W", "R"],
      ["R", "B"],
      ["E", "B"],
      ["B", "F"],
    ],
  },
  conversion: {
    caption:
      "Each non-identity leg needs eligible trade evidence. A reachable path alone cannot establish a rate.",
    view: "valuation",
    title: "Conversion inputs and checks",
    nodes: {
      J: ["configuration", "Prepared conversion job"],
      B: ["verification", "Bind publications and stream identities"],
      S: ["source", "Source physical merge"],
      R: ["optional", "Optional reference trade merge"],
      P: ["configuration", "Plan currency conversion paths"],
      V: ["verification", "Verify input payload checksums"],
      C: ["processing", "Initialize reference state or build checkpoints"],
      K: ["conversion", "Convert events in source order"],
      O: ["publication", "Write converted Parquet"],
      E: ["evidence", "Retain execution receipt"],
      G: ["verification", "Validate output and reconcile accounting"],
      M: ["evidence", "Write conversion manifest"],
      F: ["publication", "Publish converted dataset"],
    },
    edges: [
      ["J", "B", undefined, "dependency"],
      ["S", "B"],
      ["R", "B", undefined, "optional"],
      ["B", "P"],
      ["P", "V", undefined, "dependency"],
      ["V", "C"],
      ["C", "K"],
      ["S", "K"],
      ["R", "K", "Eligible reference observations", "optional"],
      ["K", "O"],
      ["K", "E", undefined, "metadata"],
      ["O", "G", undefined, "lineage"],
      ["E", "G"],
      ["S", "G", "Original columns"],
      ["G", "M", undefined, "metadata"],
      ["M", "F"],
    ],
  },
  normalizeRun: {
    caption:
      "A preparation failure can leave a report without an Engine execution.",
    view: "decisions",
    groups: {
      Preparation: ["R", "P", "B", "X"],
      Execution: ["E", "F", "O"],
      Registration: ["V", "D"],
    },
    title: "Normalization lifecycle",
    nodes: {
      R: ["configuration", "Recipe or archive selection"],
      P: ["verification", "Forge resolves evidence"],
      B: ["normalization", "Prepared batch v4"],
      X: ["failure", "Preparation report"],
      E: ["processing", "Engine validates and processes"],
      F: ["failure", "Result and diagnostics"],
      O: ["publication", "Committed publications"],
      V: ["verification", "Engine inventory and lineage"],
      D: ["registry", "Registry publication and files"],
    },
    edges: [
      ["R", "P", undefined, "dependency"],
      ["P", "B", "inputs pinned"],
      ["P", "X", "selection fails", "failure"],
      ["B", "E", "batch submission"],
      ["E", "F", "failure", "failure"],
      ["E", "O", "validated output"],
      ["O", "V", undefined, "lineage"],
      ["V", "D", "verified", "metadata"],
    ],
  },
  mergeRun: {
    caption:
      "A rejected job retains diagnostic evidence. Only a verified commit can be registered.",
    view: "decisions",
    groups: {
      Preparation: ["R", "S", "J"],
      Validation: ["V", "B"],
      Execution: ["E", "O", "D"],
    },
    title: "Merge lifecycle",
    nodes: {
      R: ["configuration", "Merge recipe"],
      S: ["source", "Resolve normalized files"],
      J: ["configuration", "Pinned MergeJob"],
      V: ["decision", "Engine job validation"],
      E: ["merge", "Merge partition execution"],
      B: ["failure", "Retain generated job and report"],
      O: ["publication", "Committed merge"],
      D: ["registry", "Forge registers file identities"],
    },
    edges: [
      ["R", "S", undefined, "dependency"],
      ["S", "J"],
      ["J", "V", undefined, "dependency"],
      ["V", "E", "accepted"],
      ["V", "B", "rejected", "failure"],
      ["E", "O", "checks pass"],
      ["O", "D", undefined, "metadata"],
    ],
  },
  convertRun: {
    caption:
      "Check compatibility before conversion. The manifest and receipt describe the converted result.",
    view: "decisions",
    groups: {
      Selection: ["R", "P", "C"],
      Validation: ["J", "V", "B"],
      Execution: ["E", "O"],
    },
    title: "Conversion lifecycle",
    nodes: {
      R: ["configuration", "Conversion recipe"],
      P: ["verification", "Verify merge and reference lineage"],
      C: ["configuration", "Forge collection"],
      J: ["configuration", "Standalone ConvertJob"],
      V: ["decision", "Engine validation"],
      E: ["conversion", "Materialize and publish"],
      B: ["failure", "Retained compatibility evidence"],
      O: ["publication", "Converted manifest and receipt"],
    },
    edges: [
      ["R", "P", undefined, "dependency"],
      ["P", "C"],
      ["C", "J", undefined, "dependency"],
      ["J", "V", undefined, "dependency"],
      ["V", "E", "run requested and accepted"],
      ["V", "B", "incompatible", "failure"],
      ["E", "O"],
    ],
  },
  pipelineRun: {
    caption:
      "The pipeline can stop after preparation. Continuing produces a merge, which feeds conversion when the recipe includes a conversion policy.",
    view: "decisions",
    groups: {
      Plan: ["Scope", "Plan", "Raw"],
      Normalize: ["Batch", "Stop", "Run"],
      Merge: ["Merge", "Result", "Value"],
    },
    title: "Pipeline lifecycle",
    nodes: {
      Scope: ["configuration", "Validated pipeline recipe"],
      Plan: ["evidence", "Plan and retained run"],
      Raw: ["acquisition", "Acquire and verify raw revisions"],
      Batch: ["configuration", "Prepare normalization batch"],
      Run: ["normalization", "Execute and register normalized files"],
      Merge: ["merge", "Prepare merge from those file IDs"],
      Result: ["publication", "Execute and register merge"],
      Value: ["conversion", "Convert, verify and index"],
      Stop: ["optional", "Optional stop after preparation"],
    },
    edges: [
      ["Scope", "Plan", undefined, "metadata"],
      ["Plan", "Raw"],
      ["Raw", "Batch"],
      ["Batch", "Run", "Continue", "dependency"],
      ["Run", "Merge"],
      ["Merge", "Result"],
      ["Result", "Value", "[convert] configured", "optional"],
      ["Batch", "Stop", "Preparation only", "optional"],
    ],
  },
  sources: {
    caption:
      "Discovery, decoding and field mapping belong to distinct components.",
    direction: "LR",
    view: "branches",
    title: "Extending a source",
    nodes: {
      A: ["source", "Source change"],
      D: ["acquisition", "Acquisition"],
      F: ["processing", "Reader"],
      P: ["configuration", "Profile"],
    },
    edges: [
      ["A", "D", "find files"],
      ["A", "F", "decode bytes"],
      ["A", "P", "map fields"],
    ],
  },
  operations: {
    caption: "Coordinate input selection, Engine rules and storage contracts.",
    direction: "LR",
    view: "branches",
    title: "Extending an operation",
    nodes: {
      O: ["configuration", "Operation change"],
      G: ["processing", "Forge"],
      E: ["processing", "Engine"],
      C: ["evidence", "Contract"],
    },
    edges: [
      ["O", "G", "input selection", "dependency"],
      ["O", "E", "event rules", "dependency"],
      ["O", "C", "stored format", "metadata"],
    ],
  },
} satisfies Record<string, Diagram>;
