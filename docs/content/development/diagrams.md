# Draw a diagram

Documentation diagrams come from four components. You give names, short descriptions, pictures and connections; they work out the drawing. Use them in `.mdx` pages.

| The reader asks | Component |
| --- | --- |
| What happens, step by step? | `RealSteps` |
| Which one do I need? | `RealChoice` |
| What is inside this? | `RealInside`, `LayerStack` |
| What changed, or how far along is it? | `MoonSteps`, `MoonHistory`, `MoonOrbit` |
| How does messy data become clean, or where does it go? | `StreamSorting`, `StreamSplit` |

`LayerSteps` shows the same steps as `RealSteps` on tilted plates.

```jsx
<RealSteps
  title="How your file becomes a dataset"
  items={[
    { name: "Your file", text: "CSV, JSONL or ZIP", picture: "file" },
    { name: "Check", text: "First rows and period", picture: "check" },
    { name: "Dataset", text: "Ready in notebooks", picture: "candles" },
  ]}
  feedback={{ from: 1, to: 0, label: "if a row looks wrong" }}
/>
```

Pictures are `file`, `market`, `columns`, `check`, `candles`, `notebook`, `packages`, `runs` and `new-fields`.

Keep to one idea and seven items at most. Use one style in a diagram and no more than two on a page. The title states the point.

The sources are in [`docs/components/candle`](https://github.com/flowdrivenml/finthesis/tree/main/docs/components/candle).
