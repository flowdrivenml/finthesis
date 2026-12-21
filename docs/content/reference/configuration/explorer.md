# Configuration Explorer

Open **Configuration** in [Studio](../../workflows/studio.md#inspect-local-settings-and-storage) to inspect the effective configuration. Check the selected file and source of a setting before changing a default or an override.

| Tab | Configuration | Reference |
| --- | --- | --- |
| Application | Selected Forge application file. Default `data/.config/forge/finthesis.toml` | [Application settings](application.md) |
| Normalize | `data/.config/engine/normalize.toml` | [Normalization runtime](normalization-runtime.md) |
| Merge | `data/.config/engine/merge.toml` | [Merge runtime](merge-runtime.md) |
| Convert | `data/.config/engine/convert.toml` | [Conversion runtime](conversion-runtime.md) |
| Pipeline | `data/.config/engine/pipeline.toml` | [Pipeline overrides and precedence](pipeline-runtime.md) |

## Review a change

1. Choose **Edit** on a writable field. Application changes cover presentation mode, color and HTTP limits in the default managed file. The [data root](application.md#edit-from-studio) can be selected from trusted directories. Editor commands and custom settings files stay read-only.
2. Choose **Stage and continue** to adjust related fields in the same file. For an eligible explicit setting, **Stage reset** can restore an inherited or default value. Check [pipeline precedence](pipeline-runtime.md) before resetting overrides.
3. Choose **Review change** or **Review reset**. Check the proposed configuration and effective values. Integrity-critical settings require explicit acknowledgement. A looser threshold can change which inputs pass publication checks.
4. Choose **Apply change**. If the source file changed, reload it and review the new candidate. Restart Studio to pick up application settings. New Engine settings apply to subsequent work.

## Inspect historical configuration

Under **Run history → Retained evidence and run maintenance**, select **Inspect retained report** and check **Pipeline snapshots**. Verify the pinned TOML evidence before comparing it with current workspace settings. Editing today’s defaults leaves previous submissions unchanged.
