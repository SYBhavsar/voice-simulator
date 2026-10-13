import React, { useEffect, useId } from "react";

/**
 * Reusable Modal Component
 *
 * @param {boolean} isOpen - Whether modal is open
 * @param {function} onClose - Callback to close modal
 * @param {string} title - Modal title
 * @param {node} children - Modal content
 * @param {string} size - Modal size: 'sm', 'md', 'lg', 'xl', '2xl', '4xl'
 * @param {string} testIdPrefix - Prefix for data-test-id attributes
 */
export default function Modal({
  isOpen,
  onClose,
  title,
  children,
  size = "lg",
  testIdPrefix = "modal",
  panelClassName = "",
  bodyClassName = "",
  bodyStyle,
}) {
  const titleId = useId();

  useEffect(() => {
    if (isOpen) {
      document.body.style.overflow = "hidden";
    } else {
      document.body.style.overflow = "unset";
    }

    return () => {
      document.body.style.overflow = "unset";
    };
  }, [isOpen]);

  // Handle ESC key
  useEffect(() => {
    const handleEsc = (e) => {
      if (e.key === "Escape" && isOpen) {
        onClose();
      }
    };

    document.addEventListener("keydown", handleEsc);
    return () => document.removeEventListener("keydown", handleEsc);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const sizeClasses = {
    sm: "max-w-sm",
    md: "max-w-md",
    lg: "max-w-lg",
    xl: "max-w-xl",
    "2xl": "max-w-2xl",
    "3xl": "max-w-3xl",
    "4xl": "max-w-4xl",
    full: "max-w-[95vw]",
  };

  return (
    <div className="fixed inset-0 z-999 overflow-y-auto" data-test-id={`${testIdPrefix}-overlay`}>
      {/* Backdrop */}
      <div
        className="fixed inset-0 bg-black/50 transition-opacity"
        data-test-id={`${testIdPrefix}-backdrop`}
        onClick={onClose}
      />

      {/* Modal Content */}
      <div className="flex min-h-full items-center justify-center p-4">
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby={titleId}
          className={`relative w-full p-6 ${sizeClasses[size]} rounded-20 ${panelClassName || "bg-(--bg-primary)"}`}
          data-test-id={`${testIdPrefix}-content`}
          onClick={(e) => e.stopPropagation()}
        >
          {/* Header */}
          <div className="flex items-center justify-between pb-4">
            <h2 id={titleId} className="capitalize" data-test-id={`${testIdPrefix}-title`}>
              {title}
            </h2>
            <button
              onClick={onClose}
              aria-label="Close"
              data-test-id={`${testIdPrefix}-close-btn`}
              className="transition-colors rounded-lg p-1"
            >
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeWidth={2}
                  d="M6 18L18 6M6 6l12 12"
                />
              </svg>
            </button>
          </div>

          {/* Body */}
          <div className="max-h-80h overflow-y-auto" data-test-id={`${testIdPrefix}-body`}>
            {children}
          </div>
        </div>
      </div>
    </div>
  );
}
