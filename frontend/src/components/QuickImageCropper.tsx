import { useEffect, useMemo, useRef, useState } from "react";
import { Check, Crop, Loader2, RotateCcw, X } from "lucide-react";

interface Props {
  file: File;
  caption: string;
  onCaptionChange: (v: string) => void;
  busy?: boolean;
  onCancel: () => void;
  onConfirm: (croppedFile: File) => Promise<void> | void;
}

export function QuickImageCropper({
  file,
  caption,
  onCaptionChange,
  busy = false,
  onCancel,
  onConfirm,
}: Props) {
  const [topPct, setTopPct] = useState(0);
  const [bottomPct, setBottomPct] = useState(0);
  const [leftPct, setLeftPct] = useState(0);
  const [rightPct, setRightPct] = useState(0);
  const [naturalSize, setNaturalSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 });
  const [processing, setProcessing] = useState(false);
  const imgRef = useRef<HTMLImageElement | null>(null);

  const objectUrl = useMemo(() => URL.createObjectURL(file), [file]);
  useEffect(() => {
    return () => URL.revokeObjectURL(objectUrl);
  }, [objectUrl]);

  const hasCrop = topPct > 0 || bottomPct > 0 || leftPct > 0 || rightPct > 0;

  function resetCrop() {
    setTopPct(0);
    setBottomPct(0);
    setLeftPct(0);
    setRightPct(0);
  }

  async function handleConfirm(applyCrop: boolean) {
    if (!applyCrop || !hasCrop || !imgRef.current || !naturalSize.w || !naturalSize.h) {
      await onConfirm(file);
      return;
    }
    setProcessing(true);
    try {
      const img = imgRef.current;
      const sx = Math.round((leftPct / 100) * naturalSize.w);
      const sy = Math.round((topPct / 100) * naturalSize.h);
      const sw = Math.max(32, Math.round(((100 - leftPct - rightPct) / 100) * naturalSize.w));
      const sh = Math.max(32, Math.round(((100 - topPct - bottomPct) / 100) * naturalSize.h));

      const canvas = document.createElement("canvas");
      canvas.width = sw;
      canvas.height = sh;
      const ctx = canvas.getContext("2d");
      if (!ctx) {
        await onConfirm(file);
        return;
      }
      ctx.drawImage(img, sx, sy, sw, sh, 0, 0, sw, sh);
      const outType = file.type === "image/png" ? "image/png" : "image/jpeg";
      const blob = await new Promise<Blob | null>((resolve) =>
        canvas.toBlob(resolve, outType, outType === "image/jpeg" ? 0.92 : undefined)
      );
      if (!blob) {
        await onConfirm(file);
        return;
      }
      const ext = outType === "image/png" ? "png" : "jpg";
      const croppedFile = new File([blob], `crop_${Date.now()}.${ext}`, { type: outType });
      await onConfirm(croppedFile);
    } finally {
      setProcessing(false);
    }
  }

  const croppedW = naturalSize.w
    ? Math.max(1, Math.round(((100 - leftPct - rightPct) / 100) * naturalSize.w))
    : 0;
  const croppedH = naturalSize.h
    ? Math.max(1, Math.round(((100 - topPct - bottomPct) / 100) * naturalSize.h))
    : 0;

  return (
    <div className="space-y-3 rounded-2xl border border-sky-500/35 bg-sky-50/40 p-3 dark:border-sky-400/30 dark:bg-sky-950/15">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-xs font-bold text-slate-800 dark:text-[#F0F6FC]">
          <Crop className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
          <span>Recorte rápido (opcional)</span>
          {croppedW > 0 && croppedH > 0 && (
            <span className="rounded-full bg-slate-200/80 px-2 py-0.5 text-[10px] font-medium tabular-nums text-slate-600 dark:bg-[#1F2630] dark:text-[#9BA3B0]">
              {croppedW}×{croppedH}px
            </span>
          )}
        </div>
        <div className="flex items-center gap-1">
          {hasCrop && (
            <button
              type="button"
              onClick={resetCrop}
              className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-semibold text-slate-600 hover:bg-slate-200/70 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630]"
            >
              <RotateCcw className="h-3 w-3" />
              Resetar
            </button>
          )}
          <button
            type="button"
            onClick={onCancel}
            aria-label="Cancelar imagem"
            className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-200/70 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Preview com máscara de recorte */}
      <div className="flex justify-center rounded-xl border border-slate-200 bg-slate-900/5 p-2 dark:border-white/10 dark:bg-black/30">
        <div className="relative inline-block max-h-[260px] overflow-hidden rounded-lg">
          <img
            ref={imgRef}
            src={objectUrl}
            alt="Prévia para recorte"
            onLoad={(e) => {
              setNaturalSize({
                w: e.currentTarget.naturalWidth,
                h: e.currentTarget.naturalHeight,
              });
            }}
            className="block max-h-[260px] max-w-full select-none object-contain"
          />
          {/* Máscaras escuras nas 4 bordas cortadas */}
          {topPct > 0 && (
            <div
              className="pointer-events-none absolute inset-x-0 top-0 bg-black/60"
              style={{ height: `${topPct}%` }}
            />
          )}
          {bottomPct > 0 && (
            <div
              className="pointer-events-none absolute inset-x-0 bottom-0 bg-black/60"
              style={{ height: `${bottomPct}%` }}
            />
          )}
          {leftPct > 0 && (
            <div
              className="pointer-events-none absolute left-0 bg-black/60"
              style={{ top: `${topPct}%`, bottom: `${bottomPct}%`, width: `${leftPct}%` }}
            />
          )}
          {rightPct > 0 && (
            <div
              className="pointer-events-none absolute right-0 bg-black/60"
              style={{ top: `${topPct}%`, bottom: `${bottomPct}%`, width: `${rightPct}%` }}
            />
          )}
          {hasCrop && (
            <div
              className="pointer-events-none absolute border-2 border-emerald-400 shadow-[0_0_0_1px_rgba(0,0,0,0.4)]"
              style={{
                top: `${topPct}%`,
                bottom: `${bottomPct}%`,
                left: `${leftPct}%`,
                right: `${rightPct}%`,
              }}
            />
          )}
        </div>
      </div>

      {/* Sliders touch-friendly para cortar bordas/logos rapidamente */}
      <div className="grid grid-cols-2 gap-x-3 gap-y-2 sm:grid-cols-4">
        <label className="space-y-0.5 text-[10.5px] font-medium text-slate-600 dark:text-[#9BA3B0]">
          <div className="flex justify-between">
            <span>Topo</span>
            <span className="tabular-nums">{topPct}%</span>
          </div>
          <input
            type="range"
            min={0}
            max={Math.max(0, 85 - bottomPct)}
            value={topPct}
            onChange={(e) => setTopPct(Number(e.target.value))}
            className="h-1.5 w-full accent-sky-600"
          />
        </label>
        <label className="space-y-0.5 text-[10.5px] font-medium text-slate-600 dark:text-[#9BA3B0]">
          <div className="flex justify-between">
            <span>Base</span>
            <span className="tabular-nums">{bottomPct}%</span>
          </div>
          <input
            type="range"
            min={0}
            max={Math.max(0, 85 - topPct)}
            value={bottomPct}
            onChange={(e) => setBottomPct(Number(e.target.value))}
            className="h-1.5 w-full accent-sky-600"
          />
        </label>
        <label className="space-y-0.5 text-[10.5px] font-medium text-slate-600 dark:text-[#9BA3B0]">
          <div className="flex justify-between">
            <span>Esquerda</span>
            <span className="tabular-nums">{leftPct}%</span>
          </div>
          <input
            type="range"
            min={0}
            max={Math.max(0, 85 - rightPct)}
            value={leftPct}
            onChange={(e) => setLeftPct(Number(e.target.value))}
            className="h-1.5 w-full accent-sky-600"
          />
        </label>
        <label className="space-y-0.5 text-[10.5px] font-medium text-slate-600 dark:text-[#9BA3B0]">
          <div className="flex justify-between">
            <span>Direita</span>
            <span className="tabular-nums">{rightPct}%</span>
          </div>
          <input
            type="range"
            min={0}
            max={Math.max(0, 85 - leftPct)}
            value={rightPct}
            onChange={(e) => setRightPct(Number(e.target.value))}
            className="h-1.5 w-full accent-sky-600"
          />
        </label>
      </div>

      {/* Legenda limpa */}
      <input
        type="text"
        value={caption}
        onChange={(e) => onCaptionChange(e.target.value)}
        placeholder="Legenda opcional da imagem..."
        className="h-9 w-full rounded-xl border border-slate-200 bg-white px-3 text-xs text-slate-900 placeholder:text-slate-400 focus:border-sky-500 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC]"
      />

      <div className="flex flex-wrap items-center justify-end gap-2">
        {hasCrop && (
          <button
            type="button"
            disabled={busy || processing}
            onClick={() => void handleConfirm(false)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-white/15 dark:bg-[#161B22] dark:text-[#C9D1D9]"
          >
            Usar original
          </button>
        )}
        <button
          type="button"
          disabled={busy || processing}
          onClick={() => void handleConfirm(true)}
          className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700 disabled:opacity-50"
        >
          {(busy || processing) ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Check className="h-3.5 w-3.5" />
          )}
          <span>{hasCrop ? "Recortar e inserir no card" : "Enviar e inserir no card"}</span>
        </button>
      </div>
    </div>
  );
}
