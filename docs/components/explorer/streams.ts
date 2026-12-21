import type { Lesson } from "./lesson";

const archives = "/workflows/acquisition/managing-acquisitions";
const ordering = "/concepts/ordering";
const publication = "/reference/data-formats/publication-merge";

export const acquisition: Lesson = {
  question: "Can this archive be reused?",
  intro:
    "A daily archive has a registered local copy. Compare the provider’s revision and the file on disk with the record in SQLite.",
  trials: [
    {
      label: "Matching copy",
      steps: [
        ["r17", "ETag", "inputs"],
        ["Same", "Byte count"],
        ["a81c…", "Local SHA-256", "research"],
        ["a81c…", "Recorded", "research"],
      ],
      tone: "success",
      title: "Reuse the verified copy",
      explanation:
        "The revision, size and full digest match, and the archive passes its container check. These bytes can be reused. The checksum alone cannot tell us whether the exchange omitted events.",
    },
    {
      label: "Changed bytes",
      steps: [
        ["r17", "ETag", "inputs"],
        ["Same", "Byte count"],
        ["d79e…", "Local SHA-256", "error"],
        ["a81c…", "Recorded", "inputs"],
      ],
      tone: "error",
      title: "The checksum exposes a changed file",
      explanation:
        "The downloader marks this local copy corrupt. It looks for another verified copy of the same revision before requesting a replacement from the provider.",
    },
    {
      label: "New revision",
      steps: [
        ["r17", "Stored ETag"],
        ["r18", "Current ETag", "inputs"],
        ["Same", "Object key"],
        ["New copy", "For r18", "merged"],
      ],
      tone: "warning",
      title: "Keep the revisions separate",
      explanation:
        "The provider changed the ETag for the same object. Acquiring r18 leaves the path and checksum of r17 intact for earlier runs, even if both files have the same size.",
    },
    {
      label: "Missing copy",
      steps: [
        ["r17", "Registered", "inputs"],
        ["Absent", "Raw file", "error"],
        ["Absent", "Temporary file", "error"],
      ],
      tone: "warning",
      title: "The registry entry cannot supply the bytes",
      explanation:
        "The downloader marks this copy missing. If no other verified copy exists, retrieval depends on the provider still offering the archive. Check the storage root before retrying.",
    },
  ],
  checks: [
    [
      "Object identity and revision",
      "Exchange, market scope, data type and provider object key identify an archive. ETag and last-modified values distinguish reported revisions. A renewed download URL alone changes neither.",
      archives,
      "Archive identity",
    ],
    [
      "Availability and coverage",
      "Discovery lists available archives for a requested interval. A daily file describes a nominal day. Inspect decoded timestamps and feed continuity separately to assess actual coverage.",
      "/concepts/time",
      "Time and coverage",
    ],
    [
      "Managed copies and checksums",
      "The downloader compares local size and SHA-256 with the registration. It reads ZIP and gzip containers through to the end and samples plain delimited files. Normalization interprets the events.",
      "/workflows/storage",
      "Inspect managed copies",
    ],
    [
      "Partial downloads and retries",
      "Check the run report and wait out any provider cooldown. A retry can reuse a verified file or recover a complete temporary copy with a recorded checksum. An incomplete transfer starts over.",
      archives,
      "Recover a partial acquisition",
    ],
    [
      "External recordings",
      "Import preserves raw bytes. Registration also checks a bounded sample against an installed profile and binds the recording to a catalogue instrument and historical specification. Review the selected files before copying.",
      "/workflows/acquisition/external-data",
      "Bring external data",
    ],
  ],
};

export const merge: Lesson = {
  question: "Why does 220 come before 210?",
  intro:
    "A book update at 210 ns depends on a snapshot stamped 220 ns. A separate stream has a trade at 215 ns. All times share one origin.",
  initial: 1,
  trials: [
    {
      label: "Timestamp sort",
      steps: [
        ["210 ns", "Update", "error"],
        ["215 ns", "Trade", "inputs"],
        ["220 ns", "Snapshot", "normalized"],
      ],
      tone: "error",
      title: "The update has no book to change",
      explanation:
        "Sorting these events by time alone would apply the update before its snapshot. The Engine rejects chronological merge for segmented depth. Compatible inputs can still use chronological order.",
    },
    {
      label: "Causal replay",
      steps: [
        ["215 ns", "Trade", "inputs"],
        ["220 ns", "Snapshot", "normalized"],
        ["210 ns", "Update", "merged"],
      ],
      tone: "success",
      title: "The snapshot precedes its update",
      explanation:
        "At first, only the trade and snapshot are eligible. The trade has the earlier timestamp. The snapshot then establishes the book and makes the update eligible, even though its timestamp moves backwards.",
    },
    {
      label: "Missing input",
      question: "Can the middle part be left out?",
      intro:
        "A normalized depth stream spans three files. The selection includes only the first and last.",
      steps: [
        ["Part 1", "Selected", "normalized"],
        ["Part 2", "Missing", "error"],
        ["Part 3", "Selected", "normalized"],
      ],
      tone: "error",
      title: "The depth stream is incomplete",
      explanation:
        "Part 3 can depend on book state established in part 2. Select every primary part of this depth stream from the same publication, including the parts needed for reconstruction.",
    },
    {
      label: "Equal timestamps",
      question: "What breaks a tie at 100 ns?",
      intro:
        "Two streams have eligible observations with the same timestamp. Their prepared ranks differ.",
      steps: [
        ["100 ns", "Rank 3", "inputs"],
        ["100 ns", "Rank 14", "normalized"],
      ],
      tone: "info",
      title: "The lower stream rank goes first",
      explanation:
        "Prepared rank puts 3 before 14 every time. That priority says nothing about which event occurred first at the exchange.",
    },
  ],
  checks: [
    [
      "Generation and file membership",
      "When generations compete, select the intended registry publication IDs. Preparation pins each normalized primary file, its owning Engine dataset ID and the file and manifest checksums. The Engine verifies stream membership.",
      "/reference/data-formats/prepared-merge",
      "Prepared merge inputs",
    ],
    [
      "Compatibility and overlap",
      "Several venues can share a timeline when their instrument namespace and layouts are compatible. Check the requested half-open interval and resolve unsupported overlaps within a stream before merging.",
      "/concepts/merge",
      "What a merge combines",
    ],
    [
      "Eligible events and ties",
      "Causal merge compares the next eligible observation from each stream by event time, then stream rank. A dependent update must wait for its own stream’s preceding observations.",
      ordering,
      "Ordering and causality",
    ],
    [
      "Reconstruction and replay",
      "Read causal rows in physical timeline_sequence order. A segment can include reconstruction_only rows outside the requested interval. Replay them for book state and exclude them from in-range event counts.",
      ordering,
      "Replay context and boundaries",
    ],
    [
      "Continuity across partitions",
      "Follow the manifest across files and partitions. A new file does not reset the book. Carry state forward or start from a validated checkpoint where the layout supports one.",
      publication,
      "Merged publication layout",
    ],
    [
      "Trace an observation",
      "Use the stream rank, source task, event ordinal and canonical row span to locate the normalized input. One depth observation can represent several level changes.",
      publication,
      "Timeline fields and provenance",
    ],
  ],
};
