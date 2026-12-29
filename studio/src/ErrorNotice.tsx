import "./ErrorNotice.css";

export function ErrorNotice({ error }: { error: Error | null }) {
  if (!error) return null;
  const detail = (error as Error & { detail?: string }).detail;
  return (
    <div className="op-warning" role="alert">
      <p>{error.message}</p>
      {detail && detail !== error.message && (
        <details>
          <summary>Technical details</summary>
          <pre>{detail}</pre>
        </details>
      )}
    </div>
  );
}
