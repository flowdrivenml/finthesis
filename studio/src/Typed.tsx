import { useEffect, useRef, useState } from "react";

/** A box that changes the page a moment after typing stops. */
export default function Typed({
  value,
  change,
  ...props
}: Omit<React.InputHTMLAttributes<HTMLInputElement>, "onChange" | "value"> & {
  value: string;
  change: (value: string) => void;
}) {
  const [text, setText] = useState(value);
  const sent = useRef(value);
  const later = useRef(change);
  later.current = change;
  // Back, Forward and Clear all change the box from outside.
  useEffect(() => {
    if (value !== sent.current) setText((sent.current = value));
  }, [value]);
  useEffect(() => {
    if (text === sent.current) return;
    const timer = setTimeout(() => later.current((sent.current = text)), 300);
    return () => clearTimeout(timer);
  }, [text]);
  return (
    <input {...props} value={text} onChange={(e) => setText(e.target.value)} />
  );
}
