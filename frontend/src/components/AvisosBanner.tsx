import { AlertTriangle, X } from "lucide-react";

interface Props {
  avisos: string[];
  onDismiss?: () => void;
}

export function AvisosBanner({ avisos, onDismiss }: Props) {
  if (!avisos.length) return null;
  return (
    <div
      role="status"
      className="mb-4 rounded-xl border border-amber-200 bg-amber-50/90 px-4 py-3 text-sm text-amber-950 shadow-xs"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-semibold text-amber-900">
          <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
          <span>Avisos do sistema ({avisos.length})</span>
        </div>
        {onDismiss && (
          <button
            type="button"
            onClick={onDismiss}
            className="rounded-lg p-1 text-amber-700 hover:bg-amber-100"
            title="Fechar avisos"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>
      <ul className="mt-1.5 list-disc space-y-1 pl-5 text-xs leading-relaxed text-amber-900">
        {avisos.map((msg, i) => (
          <li key={i}>{msg}</li>
        ))}
      </ul>
    </div>
  );
}
