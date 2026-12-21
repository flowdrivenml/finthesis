"use client";

import { useRef, useState } from "react";
import { createPortal } from "react-dom";

export function Screenshot({ src, alt }: { src: string; alt: string }) {
  const [open, setOpen] = useState(false);
  const [zoom, setZoom] = useState(false);
  const trigger = useRef<HTMLAnchorElement>(null);
  return (
    <>
      <a
        className="screen-preview"
        ref={trigger}
        href={src}
        aria-haspopup="dialog"
        aria-label={`Enlarge screenshot of ${alt}`}
        onClick={(event) => {
          if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
            return;
          event.preventDefault();
          setOpen(true);
        }}
      >
        <img src={src} alt={alt} loading="lazy" decoding="async" />
        <span aria-hidden="true">Enlarge ↗</span>
      </a>
      {open &&
        createPortal(
          <dialog
            className="screen-dialog"
            aria-label={alt}
            ref={(element) => {
              if (element && !element.open) element.showModal();
            }}
            onClose={() => {
              setOpen(false);
              setZoom(false);
              trigger.current?.focus({ preventScroll: true });
            }}
          >
            <form method="dialog">
              <button type="button" onClick={() => setZoom(!zoom)}>
                {zoom ? "Fit to screen" : "Actual size"}
              </button>
              <button>Close</button>
            </form>
            <div
              tabIndex={0}
              role="region"
              aria-label="Screenshot"
              data-zoom={zoom}
            >
              <img src={src} alt={alt} />
            </div>
          </dialog>,
          document.body,
        )}
    </>
  );
}
