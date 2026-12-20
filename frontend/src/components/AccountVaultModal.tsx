import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Crown,
  ExternalLink,
  KeyRound,
  Loader2,
  Plus,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { api, type UserVault } from "../lib/api";

interface AccountVaultModalProps {
  open: boolean;
  vault: UserVault | null;
  onClose: () => void;
  onVaultUpdated: (vault: UserVault) => void;
}

function parseKeysInput(raw: string): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const part of raw.replace(/[;,]/g, "\n").split(/\r?\n/)) {
    const k = part.trim();
    if (k && !seen.has(k)) {
      seen.add(k);
      out.push(k);
    }
  }
  return out;
}

function formatExpiry(iso: string | null): string {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "";
  return dt.toLocaleDateString("pt-BR");
}

export function AccountVaultModal({ open, vault, onClose, onVaultUpdated }: AccountVaultModalProps) {
  const [geminiDraft, setGeminiDraft] = useState("");
  const [openRouterDraft, setOpenRouterDraft] = useState("");
  const [notionTokenDraft, setNotionTokenDraft] = useState("");
  const [notionDbDraft, setNotionDbDraft] = useState("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    if (!open) return;
    let active = true;
    setMsg(null);
    setLoading(true);
    api
      .getUserKeys()
      .then((data) => {
        if (!active) return;
        onVaultUpdated(data);
        setNotionDbDraft(data.notion_db_id || "");
      })
      .catch((err) => {
        if (!active) return;
        setMsg({ kind: "err", text: (err as Error).message });
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [open, onVaultUpdated]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const isLegacy = Boolean(vault?.is_legacy_admin);
  const isPro = vault?.plan === "pro" && vault?.plan_active;
  const isAdmin = vault?.plan === "admin" || isLegacy;

  const handleAddGemini = async () => {
    const parsed = parseKeysInput(geminiDraft);
    if (parsed.length === 0) {
      setMsg({ kind: "err", text: "Cole pelo menos uma chave do Gemini (uma por linha)." });
      return;
    }
    setSaving("gemini_add");
    setMsg(null);
    try {
      const updated = await api.updateUserKeys({ gemini_keys_add: parsed });
      onVaultUpdated(updated);
      setGeminiDraft("");
      setMsg({ kind: "ok", text: `Cofre atualizado (${updated.gemini_keys_count} chave(s) do Gemini salva(s)).` });
    } catch (err) {
      setMsg({ kind: "err", text: (err as Error).message });
    } finally {
      setSaving(null);
    }
  };

  const handleRemoveGemini = async (id: string) => {
    setSaving(`rm_${id}`);
    setMsg(null);
    try {
      const updated = await api.updateUserKeys({ gemini_key_remove_ids: [id] });
      onVaultUpdated(updated);
      setMsg({ kind: "ok", text: "Chave removida do cofre." });
    } catch (err) {
      setMsg({ kind: "err", text: (err as Error).message });
    } finally {
      setSaving(null);
    }
  };

  const handleTestGemini = async () => {
    setSaving("test_gemini");
    setMsg(null);
    try {
      const r = await api.testGemini();
      setMsg({
        kind: "ok",
        text: `Gemini conectado (${r.model} · chave #${r.key_index + 1} · ${r.total_s}s).`,
      });
    } catch (err) {
      setMsg({ kind: "err", text: (err as Error).message });
    } finally {
      setSaving(null);
    }
  };

  const handleSaveOpenRouter = async (clear = false) => {
    setSaving("openrouter");
    setMsg(null);
    try {
      const updated = await api.updateUserKeys({ openrouter_key: clear ? "" : openRouterDraft.trim() });
      onVaultUpdated(updated);
      setOpenRouterDraft("");
      setMsg({ kind: "ok", text: clear ? "Chave OpenRouter removida." : "Chave OpenRouter salva." });
    } catch (err) {
      setMsg({ kind: "err", text: (err as Error).message });
    } finally {
      setSaving(null);
    }
  };

  const handleSaveNotion = async (clearToken = false) => {
    setSaving("notion");
    setMsg(null);
    try {
      const patch: { notion_token?: string; notion_db_id: string } = {
        notion_db_id: notionDbDraft.trim(),
      };
      if (clearToken) {
        patch.notion_token = "";
      } else if (notionTokenDraft.trim()) {
        patch.notion_token = notionTokenDraft.trim();
      }
      const updated = await api.updateUserKeys(patch);
      onVaultUpdated(updated);
      setNotionTokenDraft("");
      setNotionDbDraft(updated.notion_db_id || "");
      setMsg({ kind: "ok", text: clearToken ? "Token do Notion removido." : "Configurações do Notion salvas." });
    } catch (err) {
      setMsg({ kind: "err", text: (err as Error).message });
    } finally {
      setSaving(null);
    }
  };

  const handleTestNotion = async () => {
    setSaving("test_notion");
    setMsg(null);
    try {
      const r = await api.testNotion();
      setMsg({ kind: r.ok ? "ok" : "err", text: r.message });
    } catch (err) {
      setMsg({ kind: "err", text: (err as Error).message });
    } finally {
      setSaving(null);
    }
  };

  const inputCls =
    "w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400";

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-slate-950/50 backdrop-blur-[2px] sm:items-center sm:p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex max-h-[90dvh] w-full max-w-xl flex-col rounded-t-3xl border border-slate-200 bg-white text-slate-900 shadow-2xl sm:rounded-3xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]">
        <div className="flex items-center justify-between border-b border-slate-200/80 px-5 py-4 dark:border-[rgba(240,246,252,0.1)]">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-sky-500/15 text-sky-600 dark:text-sky-400">
              <KeyRound className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-bold">Chaves de Estudos & Plano</h2>
              <p className="text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                {vault?.email || "Carregando conta..."}
              </p>
            </div>
          </div>
          <button
            type="button"
            aria-label="Fechar"
            onClick={onClose}
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {msg && (
            <div
              className={`flex items-start gap-2 rounded-xl border px-3 py-2.5 text-xs ${
                msg.kind === "ok"
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-950/40 dark:text-emerald-200"
                  : "border-red-200 bg-red-50 text-red-700 dark:border-red-500/30 dark:bg-red-950/40 dark:text-red-200"
              }`}
            >
              {msg.kind === "ok" ? (
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
              ) : (
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              )}
              <span>{msg.text}</span>
            </div>
          )}

          {/* Card do plano */}
          <div className="rounded-2xl border border-slate-200 bg-slate-50/80 p-3.5 dark:border-[rgba(240,246,252,0.1)] dark:bg-[#0D1117]/70">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                {isPro ? (
                  <Crown className="h-4 w-4 text-emerald-500" />
                ) : isAdmin ? (
                  <ShieldCheck className="h-4 w-4 text-sky-500" />
                ) : (
                  <Sparkles className="h-4 w-4 text-amber-500" />
                )}
                <span className="text-xs font-bold">
                  {isAdmin ? "Plano Admin" : isPro ? "Plano Pro Ativo" : "Plano Grátis · BYOK"}
                </span>
              </div>
              {isPro && vault?.plan_expires_at && (
                <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
                  Até {formatExpiry(vault.plan_expires_at)}
                </span>
              )}
              {!isPro && !isAdmin && (
                <span className="rounded-full bg-amber-500/15 px-2.5 py-0.5 text-[11px] font-medium text-amber-700 dark:text-amber-300">
                  Use suas chaves
                </span>
              )}
            </div>
            <p className="mt-2 text-[11px] leading-relaxed text-slate-600 dark:text-[#9BA3B0]">
              {isAdmin
                ? "Sua conta tem acesso administrativo ao pool de chaves do servidor."
                : isPro
                ? "As chamadas de IA usam as chaves gerenciadas pelo servidor. Suas chaves pessoais abaixo permanecem isoladas."
                : "Suas chaves ficam criptografadas e isoladas apenas na sua conta (cofre de estudos separado do hospital). Para usar as IAs gerenciadas sem gerenciar cotas próprias, fale com o administrador para ativar o plano Pro (R$ 30/mês)."}
            </p>
          </div>

          {loading ? (
            <div className="flex items-center justify-center gap-2 py-8 text-xs text-slate-500 dark:text-[#9BA3B0]">
              <Loader2 className="h-4 w-4 animate-spin" />
              Sincronizando cofre...
            </div>
          ) : isLegacy ? (
            <div className="rounded-2xl border border-amber-200 bg-amber-50 p-3.5 text-xs leading-relaxed text-amber-900 dark:border-amber-500/30 dark:bg-amber-950/30 dark:text-amber-200">
              Você entrou com a <strong>senha local de administrador</strong>. Para testar o cofre criptografado na nuvem, saia e entre com sua conta Supabase (e-mail e senha).
            </div>
          ) : (
            <>
              {/* Chaves Gemini */}
              <section className="space-y-2.5 rounded-2xl border border-slate-200 p-3.5 dark:border-[rgba(240,246,252,0.1)]">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-xs font-bold">
                      Chaves Gemini · Projetos de Estudos ({vault?.gemini_keys_count || 0})
                    </h3>
                    <p className="text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                      Adicione quantas quiser — o site faz rodízio automático entre elas.
                    </p>
                  </div>
                  <a
                    href="https://aistudio.google.com/apikey"
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-[11px] font-medium text-sky-600 hover:bg-slate-50 dark:border-[rgba(240,246,252,0.12)] dark:text-sky-400 dark:hover:bg-[#1F2630]"
                  >
                    AI Studio
                    <ExternalLink className="h-3 w-3" />
                  </a>
                </div>

                {!isPro && !isAdmin && (vault?.gemini_keys_count || 0) === 0 && (
                  <div className="flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-800 dark:border-amber-500/30 dark:bg-amber-950/30 dark:text-amber-200">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                    Cadastre ao menos 1 chave do Gemini para gerar e editar flashcards ou resumos.
                  </div>
                )}

                {vault && vault.gemini_keys.length > 0 && (
                  <div className="space-y-1.5">
                    {vault.gemini_keys.map((item, idx) => (
                      <div
                        key={item.id}
                        className="flex items-center justify-between rounded-xl border border-slate-200/80 bg-slate-50 px-3 py-1.5 text-xs dark:border-[rgba(240,246,252,0.08)] dark:bg-[#0D1117]"
                      >
                        <div className="flex items-center gap-2 font-mono text-[11px]">
                          <span className="text-slate-400 dark:text-[#7D8590]">#{idx + 1}</span>
                          <span>{item.masked}</span>
                        </div>
                        <button
                          type="button"
                          disabled={saving === `rm_${item.id}`}
                          onClick={() => handleRemoveGemini(item.id)}
                          aria-label={`Remover chave ${idx + 1}`}
                          className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-slate-400 transition hover:bg-red-50 hover:text-red-600 disabled:opacity-50 dark:hover:bg-red-950/40 dark:hover:text-red-400"
                        >
                          {saving === `rm_${item.id}` ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Trash2 className="h-3.5 w-3.5" />
                          )}
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                <textarea
                  rows={3}
                  value={geminiDraft}
                  onChange={(e) => setGeminiDraft(e.target.value)}
                  placeholder={"Cole uma ou várias chaves AIza... (uma por linha)\nDica: use projetos diferentes dos que você usa no hospital."}
                  className={`${inputCls} resize-y font-mono`}
                />

                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={saving === "gemini_add"}
                    onClick={handleAddGemini}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-sky-700 disabled:opacity-60"
                  >
                    {saving === "gemini_add" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
                    Adicionar chaves
                  </button>
                  <button
                    type="button"
                    disabled={saving === "test_gemini"}
                    onClick={handleTestGemini}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 disabled:opacity-60 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:hover:bg-[#1F2630]"
                  >
                    {saving === "test_gemini" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    Testar Gemini
                  </button>
                </div>
              </section>

              {/* OpenRouter opcional */}
              <section className="space-y-2 rounded-2xl border border-slate-200 p-3.5 dark:border-[rgba(240,246,252,0.1)]">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-xs font-bold">OpenRouter (opcional)</h3>
                  {vault?.has_openrouter_key && (
                    <span className="font-mono text-[11px] text-emerald-600 dark:text-emerald-400">
                      {vault.openrouter_key_masked}
                    </span>
                  )}
                </div>
                <input
                  type="password"
                  value={openRouterDraft}
                  onChange={(e) => setOpenRouterDraft(e.target.value)}
                  placeholder="sk-or-v1-..."
                  className={`${inputCls} font-mono`}
                />
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={saving === "openrouter" || !openRouterDraft.trim()}
                    onClick={() => handleSaveOpenRouter(false)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50 dark:bg-sky-600 dark:hover:bg-sky-700"
                  >
                    {saving === "openrouter" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    Salvar OpenRouter
                  </button>
                  {vault?.has_openrouter_key && (
                    <button
                      type="button"
                      disabled={saving === "openrouter"}
                      onClick={() => handleSaveOpenRouter(true)}
                      className="rounded-xl border border-red-200 px-3 py-1.5 text-xs font-semibold text-red-600 hover:bg-red-50 disabled:opacity-50 dark:border-red-500/30 dark:text-red-400 dark:hover:bg-red-950/40"
                    >
                      Remover
                    </button>
                  )}
                </div>
              </section>

              {/* Notion opcional */}
              <section className="space-y-2 rounded-2xl border border-slate-200 p-3.5 dark:border-[rgba(240,246,252,0.1)]">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-xs font-bold">Notion (opcional · seu workspace)</h3>
                  {vault?.has_notion_token && (
                    <span className="font-mono text-[11px] text-emerald-600 dark:text-emerald-400">
                      {vault.notion_token_masked}
                    </span>
                  )}
                </div>
                <input
                  type="password"
                  value={notionTokenDraft}
                  onChange={(e) => setNotionTokenDraft(e.target.value)}
                  placeholder={vault?.has_notion_token ? "Deixe em branco para manter o token atual" : "Internal Integration Token (ntn_... ou secret_...)"}
                  className={`${inputCls} font-mono`}
                />
                <input
                  type="text"
                  value={notionDbDraft}
                  onChange={(e) => setNotionDbDraft(e.target.value)}
                  placeholder="ID da página pai / database do Notion"
                  className={`${inputCls} font-mono`}
                />
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={saving === "notion"}
                    onClick={() => handleSaveNotion(false)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50 dark:bg-sky-600 dark:hover:bg-sky-700"
                  >
                    {saving === "notion" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    Salvar Notion
                  </button>
                  <button
                    type="button"
                    disabled={saving === "test_notion"}
                    onClick={handleTestNotion}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:hover:bg-[#1F2630]"
                  >
                    {saving === "test_notion" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    Testar Notion
                  </button>
                  {vault?.has_notion_token && (
                    <button
                      type="button"
                      disabled={saving === "notion"}
                      onClick={() => handleSaveNotion(true)}
                      className="rounded-xl border border-red-200 px-3 py-1.5 text-xs font-semibold text-red-600 hover:bg-red-50 disabled:opacity-50 dark:border-red-500/30 dark:text-red-400 dark:hover:bg-red-950/40"
                    >
                      Remover token
                    </button>
                  )}
                </div>
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
