import { useCallback, useEffect, useRef, useState } from "react";
import {
  Bold,
  Highlighter,
  Image as ImageIcon,
  Italic,
  List,
  Loader2,
  RemoveFormatting,
  Stethoscope,
  Underline,
} from "lucide-react";
import { sanitizeCardHtml, stripCardHtml } from "../lib/ankiReview";
import { api } from "../lib/api";

interface VisualCardFieldProps {
  label: string;
  value: string;
  syncVersion: number;
  dark: boolean;
  placeholder?: string;
  minHeightClass?: string;
  onChange: (html: string) => void;
  onOpenMedicalImage?: () => void;
}

/**
 * Editor visual limpo para autoria e edição de flashcards sem expor HTML bruto,
 * com suporte a formatação rápida, colagem direta de imagens (Ctrl+V) e galeria.
 */
export function VisualCardField({
  label,
  value,
  syncVersion,
  dark,
  placeholder,
  minHeightClass = "min-h-[88px]",
  onChange,
  onOpenMedicalImage,
}: VisualCardFieldProps) {
  const editorRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const lastEmittedRef = useRef<string>(value);
  const [uploading, setUploading] = useState(false);
  const [uploadErr, setUploadErr] = useState("");

  useEffect(() => {
    const el = editorRef.current;
    if (!el) return;
    if (el.innerHTML !== value) {
      el.innerHTML = sanitizeCardHtml(value);
      lastEmittedRef.current = el.innerHTML;
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [syncVersion]);

  const emitHtml = useCallback(() => {
    const el = editorRef.current;
    if (!el) return;
    const html = el.innerHTML;
    if (html !== lastEmittedRef.current) {
      lastEmittedRef.current = html;
      onChange(html);
    }
  }, [onChange]);

  const runCmd = (command: string, arg?: string) => {
    editorRef.current?.focus();
    try {
      document.execCommand(command, false, arg);
    } catch {
      // ignora fallback de execCommand bloqueado
    }
    emitHtml();
  };

  const uploadAndInsertImages = async (files: FileList | File[]) => {
    const imgs = Array.from(files).filter((f) => f.type.startsWith("image/"));
    if (!imgs.length) return;
    setUploading(true);
    setUploadErr("");
    try {
      for (const file of imgs) {
        const { url } = await api.uploadLiveDraftImage(file);
        const publicUrl = new URL(url);
        if (publicUrl.protocol !== "https:") {
          throw new Error("URL de imagem inválida retornada pelo servidor.");
        }
        const safeUrl = publicUrl.href.replace(/"/g, "%22");
        const snippet = `<div class="card-media"><img src="${safeUrl}" alt="Imagem do flashcard" loading="lazy" /></div>`;
        editorRef.current?.focus();
        try {
          document.execCommand("insertHTML", false, snippet);
        } catch {
          if (editorRef.current) editorRef.current.innerHTML += snippet;
        }
      }
      emitHtml();
    } catch (err) {
      setUploadErr((err as Error).message || "Falha ao enviar imagem.");
    } finally {
      setUploading(false);
    }
  };

  const isEmpty = !stripCardHtml(value) && !/<img\b/i.test(value);

  const btnCls =
    "inline-flex h-7 items-center justify-center gap-1 rounded-lg border border-slate-200/90 bg-white px-2 text-[11px] font-semibold text-slate-700 transition hover:bg-slate-100 active:scale-[0.96] dark:border-white/[0.12] dark:bg-[#1F2630] dark:text-[#E6EDF3] dark:hover:bg-[#2B3442]";

  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <span className="text-xs font-bold text-slate-800 dark:text-[#E6EDF3]">{label}</span>
        <div className="flex flex-wrap items-center gap-1">
          <button
            type="button"
            title="Negrito (Ctrl+B)"
            onMouseDown={(e) => {
              e.preventDefault();
              runCmd("bold");
            }}
            className={btnCls}
          >
            <Bold className="h-3 w-3" />
          </button>
          <button
            type="button"
            title="Itálico (Ctrl+I)"
            onMouseDown={(e) => {
              e.preventDefault();
              runCmd("italic");
            }}
            className={btnCls}
          >
            <Italic className="h-3 w-3" />
          </button>
          <button
            type="button"
            title="Sublinhado (Ctrl+U)"
            onMouseDown={(e) => {
              e.preventDefault();
              runCmd("underline");
            }}
            className={btnCls}
          >
            <Underline className="h-3 w-3" />
          </button>
          <button
            type="button"
            title="Lista com marcadores"
            onMouseDown={(e) => {
              e.preventDefault();
              runCmd("insertUnorderedList");
            }}
            className={btnCls}
          >
            <List className="h-3 w-3" />
          </button>
          <button
            type="button"
            title="Destacar texto"
            onMouseDown={(e) => {
              e.preventDefault();
              runCmd("hiliteColor", dark ? "#713F12" : "#FEF08A");
            }}
            className={btnCls}
          >
            <Highlighter className="h-3 w-3 text-amber-500" />
          </button>
          <button
            type="button"
            title="Limpar formatação do trecho"
            onMouseDown={(e) => {
              e.preventDefault();
              runCmd("removeFormat");
            }}
            className={btnCls}
          >
            <RemoveFormatting className="h-3 w-3" />
          </button>
          <button
            type="button"
            title="Inserir imagem do dispositivo (ou cole com Ctrl+V)"
            disabled={uploading}
            onClick={() => fileInputRef.current?.click()}
            className={btnCls}
          >
            {uploading ? (
              <Loader2 className="h-3 w-3 animate-spin text-sky-500" />
            ) : (
              <ImageIcon className="h-3 w-3 text-sky-500" />
            )}
            <span className="hidden sm:inline">Imagem</span>
          </button>
          {onOpenMedicalImage && (
            <button
              type="button"
              title="Buscar imagem médica"
              onClick={onOpenMedicalImage}
              className={btnCls}
            >
              <Stethoscope className="h-3 w-3 text-emerald-500" />
              <span className="hidden sm:inline">Img médica</span>
            </button>
          )}
          <input
            ref={fileInputRef}
            type="file"
            accept="image/*"
            multiple
            className="hidden"
            onChange={(e) => {
              if (e.currentTarget.files) void uploadAndInsertImages(e.currentTarget.files);
              e.currentTarget.value = "";
            }}
          />
        </div>
      </div>

      <div className="relative">
        {isEmpty && placeholder && (
          <div className="pointer-events-none absolute inset-x-3.5 top-2.5 select-none text-[13px] text-slate-400 dark:text-[#7D8590]">
            {placeholder}
          </div>
        )}
        <div
          ref={editorRef}
          contentEditable
          spellCheck={false}
          suppressContentEditableWarning
          onInput={emitHtml}
          onBlur={emitHtml}
          onPaste={(e) => {
            const items = Array.from(e.clipboardData?.items || [])
              .filter((it) => it.type.startsWith("image/"))
              .map((it) => it.getAsFile())
              .filter((f): f is File => Boolean(f));
            const files = items.length
              ? items
              : Array.from(e.clipboardData?.files || []).filter((f) => f.type.startsWith("image/"));
            if (files.length) {
              e.preventDefault();
              void uploadAndInsertImages(files);
            }
          }}
          className={`${minHeightClass} max-h-[360px] w-full overflow-y-auto rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-[13.5px] leading-relaxed text-slate-900 focus:border-sky-500 focus:ring-2 focus:ring-sky-500/20 focus:outline-none dark:border-white/[0.14] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:focus:border-sky-400 [&_img]:max-h-52 [&_img]:rounded-lg [&_table]:w-full [&_table]:border-collapse [&_td]:border [&_td]:border-slate-300 [&_td]:px-2 [&_td]:py-1 [&_th]:border [&_th]:border-slate-300 [&_th]:px-2 [&_th]:py-1 dark:[&_td]:border-white/15 dark:[&_th]:border-white/15`}
        />
      </div>
      {uploadErr && <p className="text-[11px] text-red-600 dark:text-red-400">{uploadErr}</p>}
    </div>
  );
}
