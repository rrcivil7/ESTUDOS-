import { useMemo, useRef, useState, type ClipboardEvent, type ChangeEvent } from "react";
import { ImageOff, X } from "lucide-react";
import { api } from "../lib/api";
import { findCardImages, removeCardImage, type CardImageInfo } from "../lib/cardMedia";

interface CardMediaFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  rows: number;
  className: string;
}

export function CardMediaField({ label, value, onChange, rows, className }: CardMediaFieldProps) {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const galleryRef = useRef<HTMLInputElement | null>(null);
  const cameraRef = useRef<HTMLInputElement | null>(null);
  const valueRef = useRef(value);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");
  const [brokenImages, setBrokenImages] = useState<Record<string, boolean>>({});
  valueRef.current = value;

  const images = useMemo(() => findCardImages(value), [value]);

  async function uploadFiles(files: FileList | File[], cursorStart?: number, cursorEnd?: number) {
    const imageFiles = Array.from(files).filter((file) => file.type.startsWith("image/"));
    if (!imageFiles.length) return;

    setUploading(true);
    setUploadError("");
    let updated = valueRef.current;
    let position = cursorStart ?? updated.length;
    let selectionEnd = cursorEnd ?? position;
    let uploadedCount = 0;
    let failureMessage = "";

    try {
      for (const file of imageFiles) {
        try {
          const { url } = await api.uploadLiveDraftImage(file);
          const publicUrl = new URL(url);
          if (publicUrl.protocol !== "https:") {
            throw new Error("O servidor não retornou uma URL segura para a imagem.");
          }
          const safeUrl = publicUrl.href.replace(/"/g, "%22");
          const tag = `<div class="card-media"><img src="${safeUrl}" alt="Imagem do flashcard" loading="lazy" /></div>`;
          updated = `${updated.slice(0, position)}${tag}${updated.slice(selectionEnd)}`;
          position += tag.length;
          selectionEnd = position;
          uploadedCount += 1;
        } catch (error) {
          failureMessage = error instanceof Error ? error.message : "Erro desconhecido.";
        }
      }

      if (uploadedCount > 0) {
        valueRef.current = updated;
        onChange(updated);
        requestAnimationFrame(() => textareaRef.current?.setSelectionRange(position, position));
      }
      if (failureMessage) setUploadError(`Falha ao enviar imagem: ${failureMessage}`);
    } finally {
      setUploading(false);
    }
  }

  function handlePaste(event: ClipboardEvent<HTMLTextAreaElement>) {
    const fromItems = Array.from(event.clipboardData?.items || [])
      .filter((item) => item.type.startsWith("image/"))
      .map((item) => item.getAsFile())
      .filter((file): file is File => Boolean(file));
    const fromFiles = Array.from(event.clipboardData?.files || []).filter((file) =>
      file.type.startsWith("image/")
    );
    const files = fromItems.length ? fromItems : fromFiles;
    if (!files.length) return;

    event.preventDefault();
    void uploadFiles(files, event.currentTarget.selectionStart, event.currentTarget.selectionEnd);
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const files = event.currentTarget.files;
    if (files) void uploadFiles(files);
    event.currentTarget.value = "";
  }

  function handleRemoveImage(image: CardImageInfo) {
    const updated = removeCardImage(valueRef.current, {
      src: image.src,
      imgIndex: image.imgIndex,
    });
    valueRef.current = updated;
    onChange(updated);
  }

  return (
    <div className="space-y-2">
      <label className="block text-xs font-semibold">{label}</label>
      <textarea
        ref={textareaRef}
        rows={rows}
        value={value}
        onChange={(event) => {
          valueRef.current = event.target.value;
          onChange(event.target.value);
        }}
        onPaste={handlePaste}
        className={className}
      />
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => galleryRef.current?.click()}
          disabled={uploading}
          className="rounded-lg border px-2.5 py-1.5 text-[11px] font-semibold disabled:opacity-50"
        >
          Galeria / Arquivo
        </button>
        <button
          type="button"
          onClick={() => cameraRef.current?.click()}
          disabled={uploading}
          className="rounded-lg border px-2.5 py-1.5 text-[11px] font-semibold disabled:opacity-50"
        >
          Câmera
        </button>
        <input ref={galleryRef} type="file" accept="image/*" multiple className="hidden" onChange={handleFileChange} />
        <input
          ref={cameraRef}
          type="file"
          accept="image/*"
          capture="environment"
          multiple
          className="hidden"
          onChange={handleFileChange}
        />
        {uploading ? (
          <span className="text-[11px] text-sky-500">Enviando imagem...</span>
        ) : (
          <span className="text-[11px] text-slate-400">Dica: Ctrl+V cola imagem direto no cursor</span>
        )}
      </div>
      {uploadError && <p role="alert" className="text-xs text-red-600">{uploadError}</p>}
      {images.length > 0 && (
        <div className="flex flex-wrap gap-2.5 pt-1">
          {images.map((image, index) => {
            const key = `${image.imgIndex}-${image.src}`;
            const showFallback = !image.isRenderableUrl || brokenImages[key];
            return (
              <div key={key} className="relative inline-block">
                {showFallback ? (
                  <div className="flex h-16 w-16 flex-col items-center justify-center gap-1 rounded-lg border border-slate-300 bg-slate-100 p-1 text-center text-[9px] text-slate-500 dark:border-white/15 dark:bg-white/5 dark:text-slate-400">
                    <ImageOff className="h-4 w-4 shrink-0" />
                    <span className="line-clamp-2 break-all">{image.src.slice(0, 24)}</span>
                  </div>
                ) : (
                  <img
                    src={image.src}
                    alt={image.alt}
                    onError={() => setBrokenImages((prev) => ({ ...prev, [key]: true }))}
                    className="h-16 w-16 rounded-lg border object-cover dark:border-white/15"
                  />
                )}
                <button
                  type="button"
                  aria-label={`Remover imagem ${index + 1}`}
                  title="Remover imagem"
                  onClick={(event) => {
                    event.preventDefault();
                    event.stopPropagation();
                    handleRemoveImage(image);
                  }}
                  className="absolute -top-2 -right-2 z-10 flex h-6 w-6 cursor-pointer items-center justify-center rounded-full bg-slate-900/95 text-white shadow-md ring-2 ring-white transition hover:bg-red-600 active:scale-95 dark:ring-[#161B22]"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
