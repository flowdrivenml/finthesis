import type { Lesson } from "./lesson";

export const publication: Lesson = {
  question: "When is a result ready to use?",
  intro:
    "Forge prepares the job. The Engine executes it and commits the files. What can still go wrong before a researcher opens them?",
  trials: [
    {
      label: "Registered merge",
      steps: [
        ["Commit", "Engine", "merged"],
        ["Verified", "Publication", "research"],
        ["Registered", "SQLite", "research"],
      ],
      tone: "success",
      title: "The merge is registered",
      explanation:
        "Forge verified the committed output and recorded the publication and its primary files. Use the registry publication ID to inspect all streams or a file ID to inspect one part.",
    },
    {
      label: "Registration failed",
      steps: [
        ["Complete", "Execution", "merged"],
        ["Verified", "Publication", "research"],
        ["Failed", "Registry write", "error"],
      ],
      tone: "error",
      title: "The files passed, the database write failed",
      explanation:
        "Here SQLite rolled back the registration. The committed files remain on disk without a registered publication. Resolve the write failure and review the original execution intent for recovery.",
    },
    {
      label: "Registry interrupted",
      steps: [
        ["Complete", "Execution", "merged"],
        ["Verified", "Publication", "research"],
        ["Interrupted", "Registration", "error"],
      ],
      tone: "warning",
      title: "The Engine finished. Did registration finish?",
      explanation:
        "The files passed verification before the interruption. Check the original registry and registration receipt before retrying. A missing receipt alone cannot establish whether the database write committed.",
    },
    {
      label: "Missing primary",
      steps: [
        ["Part 1", "Present", "merged"],
        ["Part 2", "Missing", "error"],
        ["Part 3", "Present", "merged"],
      ],
      tone: "error",
      title: "The manifest lists a missing Parquet file",
      explanation:
        "Part 2 belongs to this merge. The remaining files cannot establish a complete timeline. Check the data root, restore the exact missing part from a trusted copy and verify it again.",
    },
    {
      label: "Changed checksum",
      steps: [
        ["Recorded", "File digest", "research"],
        ["Mismatch", "Fresh check", "error"],
        ["Hold", "Investigate", "merged"],
      ],
      tone: "error",
      title: "The current bytes differ from the recorded file",
      explanation:
        "The earlier run can still show success. Check that the selected file ID and path belong to the intended publication. Preserve the mismatch for investigation before replacing any bytes.",
    },
    {
      label: "Missing sidecar",
      steps: [
        ["Present", "Parquet", "merged"],
        ["Missing", "Partitions", "error"],
        ["Blocked", "Verification", "error"],
      ],
      tone: "error",
      title: "The partition evidence is missing",
      explanation:
        "The merge verifier reads merge-partitions.json to check the physical layout against the manifest. Even readable Parquet files cannot replace that sidecar. Restore it from the same commit.",
    },
    {
      label: "Recover registration",
      steps: [
        ["Intent", "Original run", "inputs"],
        ["Recheck", "Inputs + files", "merged"],
        ["Register", "Same registry", "research"],
      ],
      tone: "success",
      title: "Recover the verified merge without processing it again",
      explanation:
        "For this unregistered merge, ft merge register takes the retained execution-intent.json. The registry, submitted job, inputs, runtime and committed output match, so Forge can record the existing files.",
    },
    {
      label: "Converted output",
      question: "How do I find a verified conversion?",
      intro:
        "The converter committed a new inventory from a registered merge. Follow its separate lookup path.",
      steps: [
        ["Commit", "Engine", "converted"],
        ["Verified", "Inventory", "research"],
        ["Indexed", "Output ref.", "converted"],
      ],
      tone: "success",
      title: "Open the conversion by its output reference",
      explanation:
        "Keep the full output reference from the work index for research. Conversion does not create a new registry publication ID.",
    },
  ],
  checks: [
    [
      "Preparation and execution",
      "Compare the prepared job with the execution intent. It records the submitted job hash, effective runtime and executable fingerprint. Read execution-result.json for the outcome.",
      "/reference/data-formats/prepared-forge",
      "Prepared inputs and run evidence",
    ],
    [
      "Commit and physical verification",
      "The Engine commits a manifest, primary files and supporting artifacts. For a merge, verification checks the inventory, partition evidence and input bindings before registration.",
      "/reference/data-formats/publication-merge",
      "Merge publication contract",
    ],
    [
      "Registration and recovery",
      "Normalize and Merge register eligible primary files. Match the environment and registry UUID to the intent. Check the receipt for publication and file IDs before attempting recovery.",
      "/reference/cli/merge#registration-and-recovery",
      "Recover a merge",
    ],
    [
      "Conversion indexing",
      "A verified conversion can still fail at indexing. Check both outcomes and use the indexed output reference to find the converted data.",
      "/workflows/conversion#6-inspect-the-result",
      "Inspect a conversion",
    ],
    [
      "A fresh file check",
      "ft datasets verify FILE_ID checks one registered primary file and its shared manifest. Repeat for each file you plan to use. Matching digests cannot establish exchange coverage.",
      "/reference/cli/datasets",
      "Dataset verification",
    ],
  ],
};

export const research: Lesson = {
  question: "Which inputs explain this row?",
  intro:
    "A merge selects three normalized files, A, B and C. Trace one depth event in part 2 of the merged timeline.",
  trials: [
    {
      label: "Selected inputs",
      steps: [
        ["A + B + C", "Inputs", "normalized"],
        ["Merge", "Publication", "merged"],
        ["Part 2", "One file", "inputs"],
      ],
      tone: "info",
      title: "Three files were selected for the publication",
      explanation:
        "The publication records the full selection. To find which inputs supplied rows to part 2, inspect that file’s contribution records.",
    },
    {
      label: "File parents",
      steps: [
        ["Part 2", "Merged file", "merged"],
        ["A + C", "Parent files", "normalized"],
        ["2 of 3", "Contributors", "research"],
      ],
      tone: "success",
      title: "Only A and C contributed to part 2",
      explanation:
        "The file-level links point to two normalized primary files. B may contribute elsewhere. To distinguish A from C for a single event, read the provenance fields on its timeline row.",
    },
    {
      label: "Event origin",
      steps: [
        ["Rank 2", "Stream", "inputs"],
        ["18", "Dataset", "normalized"],
        ["Task 7", "Ordinal 31", "normalized"],
        ["[52, 55)", "Source rows", "research"],
      ],
      tone: "success",
      title: "One depth event spans three canonical rows",
      explanation:
        "Stream rank 2 maps to normalized dataset 18. Within task 7, event ordinal 31 has offset 52 and count 3. Its source span covers canonical level rows 52 through 54.",
    },
  ],
  checks: [
    [
      "Selection and contribution",
      "Use ft datasets lineage FILE_ID --publication to compare the file’s direct parents with the full selection. Keep the primary-file ID distinct from the Engine dataset ID.",
      "/workflows/inspection/datasets",
      "Inspect dataset lineage",
    ],
    [
      "Event provenance",
      "Read stream_rank, dataset_id, task_id and event_ordinal together. The half-open span starts at canonical_row_offset and extends for canonical_row_count rows.",
      "/reference/data-formats/publication-merge",
      "Timeline fields",
    ],
    [
      "Stream and clock",
      "With Workflows.open() in the original registry, use await ft.datasets.open(publication_id=publication_id). Inspect streams() before choosing bounds. Replay causal rows by timeline_sequence.",
      "/python/execution#read-a-publication",
      "Open a publication in Python",
    ],
    [
      "Bounded inspection",
      "Use scan() for a lazy Polars query over compatible columns. Read Arrow batches with batches() to preserve exact Decimal256 amounts. Sparse trades alone cannot establish a gap.",
      "/research/arrow-polars",
      "Arrow and Polars",
    ],
    [
      "Reopen the reviewed inputs",
      "In marimo or JupyterLab, run the setup cell explicitly. Compare the project, registry, ordered files, stream identifiers, clock and bounds with the reviewed selection.",
      "/research/reviewed-selection",
      "Reopen a selection",
    ],
    [
      "Reproducible interpretation",
      "Keep source revisions and checksums, profile fingerprints, applicable instrument specifications and ordering choices with the manifest, recipe, prepared job, effective settings and Engine fingerprint.",
      "/concepts/evidence",
      "Evidence and reproducibility",
    ],
  ],
};
