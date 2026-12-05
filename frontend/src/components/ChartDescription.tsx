import { useEffect } from "react";

interface Props {
  title: string;
  description: string;
  onClose: () => void;
}

export default function ChartDescription({ title, description, onClose }: Props) {
  useEffect(() => {
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="chart-description-title"
        className="w-full max-w-md rounded-xl border border-gray-700 bg-gray-900 p-5 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-4">
          <h2 id="chart-description-title" className="text-base font-semibold text-gray-100">
            {title}
          </h2>
          <button
            type="button"
            aria-label="Close description"
            autoFocus
            onClick={onClose}
            className="-mt-1 rounded px-2 py-1 text-lg leading-none text-gray-400 hover:bg-gray-800 hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400"
          >
            ×
          </button>
        </div>
        <p className="mt-3 text-sm leading-6 text-gray-300">{description}</p>
      </section>
    </div>
  );
}
