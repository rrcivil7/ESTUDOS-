import { useState, type FormEvent } from "react";
import { AlertCircle, CheckCircle2, GraduationCap, KeyRound, Loader2, Lock, Mail } from "lucide-react";
import {
  sendPasswordReset,
  signInWithPassword,
  signUpWithPassword,
  updateSupabasePassword,
} from "../lib/supabaseAuth";

type Mode = "login" | "signup" | "reset" | "legacy";

interface AuthScreenProps {
  supabaseReady: boolean;
  legacyPasswordEnabled: boolean;
  recoveryMode: boolean;
  initialError?: string;
  onAuthenticated: () => void;
  onLegacyPasswordLogin: (password: string) => Promise<void>;
  onRecoveryComplete: () => void;
}

export function AuthScreen({
  supabaseReady,
  legacyPasswordEnabled,
  recoveryMode,
  initialError = "",
  onAuthenticated,
  onLegacyPasswordLogin,
  onRecoveryComplete,
}: AuthScreenProps) {
  const [mode, setMode] = useState<Mode>(supabaseReady ? "login" : "legacy");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPwd, setConfirmPwd] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(initialError);
  const [info, setInfo] = useState("");

  const switchMode = (next: Mode) => {
    setMode(next);
    setErr("");
    setInfo("");
    setPassword("");
    setConfirmPwd("");
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setErr("");
    setInfo("");
    setBusy(true);
    try {
      if (recoveryMode) {
        if (password.length < 6) {
          throw new Error("A nova senha precisa ter pelo menos 6 caracteres.");
        }
        if (password !== confirmPwd) {
          throw new Error("As senhas não coincidem.");
        }
        await updateSupabasePassword(password);
        onRecoveryComplete();
        return;
      }

      if (mode === "legacy") {
        await onLegacyPasswordLogin(password);
        return;
      }

      if (!email.trim()) {
        throw new Error("Informe seu e-mail.");
      }

      if (mode === "reset") {
        await sendPasswordReset(email);
        setInfo("Se existir uma conta com este e-mail, enviamos o link de redefinição. Confira caixa de entrada e spam.");
        return;
      }

      if (mode === "login") {
        await signInWithPassword(email, password);
        onAuthenticated();
        return;
      }

      if (password.length < 6) {
        throw new Error("A senha precisa ter pelo menos 6 caracteres.");
      }
      if (password !== confirmPwd) {
        throw new Error("As senhas não coincidem.");
      }
      const res = await signUpWithPassword(email, password);
      if (res.session) {
        onAuthenticated();
      } else {
        setInfo("Conta criada! Confirme seu e-mail pelo link enviado e depois entre com sua senha.");
        setMode("login");
        setPassword("");
        setConfirmPwd("");
      }
    } catch (error) {
      setErr((error as Error).message || "Não foi possível concluir a operação.");
    } finally {
      setBusy(false);
    }
  };

  const inputCls =
    "w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400";

  return (
    <div className="flex min-h-[100dvh] items-center justify-center bg-[#F3F5F9] px-4 py-8 dark:bg-[#0D1117]">
      <div className="w-full max-w-md rounded-3xl border border-slate-200 bg-white p-6 text-slate-900 shadow-lg dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#F0F6FC]">
        <div className="mb-5 flex items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-sky-500/15 text-sky-600 dark:text-sky-400">
            <GraduationCap className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-base font-bold text-slate-900 dark:text-[#F0F6FC]">ESTUDOS</h1>
            <p className="text-xs text-slate-500 dark:text-[#9BA3B0]">
              {recoveryMode
                ? "Defina sua nova senha"
                : mode === "legacy"
                ? "Acesso administrativo por senha"
                : "Mesma conta do APP-HUUFMA · cofre de estudos separado"}
            </p>
          </div>
        </div>

        {!recoveryMode && supabaseReady && mode !== "legacy" && (
          <div className="mb-4 grid grid-cols-2 gap-1 rounded-xl border border-slate-200 bg-slate-100/80 p-1 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117]">
            <button
              type="button"
              onClick={() => switchMode("login")}
              className={`rounded-lg py-1.5 text-xs font-semibold transition ${
                mode === "login" || mode === "reset"
                  ? "bg-white text-slate-900 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                  : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
              }`}
            >
              Entrar
            </button>
            <button
              type="button"
              onClick={() => switchMode("signup")}
              className={`rounded-lg py-1.5 text-xs font-semibold transition ${
                mode === "signup"
                  ? "bg-white text-slate-900 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                  : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
              }`}
            >
              Criar conta
            </button>
          </div>
        )}

        {err && (
          <div className="mb-3 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2.5 text-xs text-red-700 dark:border-red-500/30 dark:bg-red-950/50 dark:text-red-200">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{err}</span>
          </div>
        )}

        {info && (
          <div className="mb-3 flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-xs text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-950/40 dark:text-emerald-200">
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{info}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-3">
          {!recoveryMode && mode !== "legacy" && (
            <div>
              <label className="mb-1 flex items-center gap-1.5 text-xs font-medium text-slate-600 dark:text-[#9BA3B0]">
                <Mail className="h-3.5 w-3.5" />
                E-mail
              </label>
              <input
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="voce@exemplo.com"
                className={inputCls}
              />
            </div>
          )}

          {(recoveryMode || mode === "login" || mode === "signup" || mode === "legacy") && (
            <div>
              <label className="mb-1 flex items-center gap-1.5 text-xs font-medium text-slate-600 dark:text-[#9BA3B0]">
                <Lock className="h-3.5 w-3.5" />
                {recoveryMode ? "Nova senha" : mode === "legacy" ? "Senha de acesso" : "Senha"}
              </label>
              <input
                type="password"
                required
                autoComplete={mode === "signup" || recoveryMode ? "new-password" : "current-password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={mode === "signup" || recoveryMode ? "Mínimo de 6 caracteres" : "Sua senha"}
                className={inputCls}
              />
            </div>
          )}

          {(recoveryMode || mode === "signup") && (
            <div>
              <label className="mb-1 flex items-center gap-1.5 text-xs font-medium text-slate-600 dark:text-[#9BA3B0]">
                <Lock className="h-3.5 w-3.5" />
                Confirmar senha
              </label>
              <input
                type="password"
                required
                autoComplete="new-password"
                value={confirmPwd}
                onChange={(e) => setConfirmPwd(e.target.value)}
                placeholder="Repita a senha"
                className={inputCls}
              />
            </div>
          )}

          <button
            type="submit"
            disabled={busy}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-sky-600 py-2.5 text-sm font-semibold text-white transition hover:bg-sky-700 disabled:opacity-60"
          >
            {busy && <Loader2 className="h-4 w-4 animate-spin" />}
            {recoveryMode
              ? "Salvar nova senha"
              : mode === "login"
              ? "Entrar"
              : mode === "signup"
              ? "Criar conta grátis"
              : mode === "reset"
              ? "Enviar link de recuperação"
              : "Entrar como admin"}
          </button>
        </form>

        {!recoveryMode && supabaseReady && mode !== "legacy" && (
          <div className="mt-4 rounded-xl border border-slate-200/80 bg-slate-50 p-3 text-[11px] leading-relaxed text-slate-600 dark:border-[rgba(240,246,252,0.08)] dark:bg-[#0D1117]/70 dark:text-[#9BA3B0]">
            <div className="mb-0.5 flex items-center gap-1.5 font-semibold text-slate-700 dark:text-[#E6EDF3]">
              <KeyRound className="h-3.5 w-3.5 text-sky-500" />
              Como funcionam os planos
            </div>
            <p>
              <strong>Grátis (BYOK):</strong> cadastre suas próprias chaves do Gemini (separadas das chaves do hospital) com rodízio automático.
            </p>
            <p className="mt-1">
              <strong>Pro (R$ 30/mês):</strong> acesso às IAs gerenciadas pelo servidor, sem se preocupar com cotas das suas chaves.
            </p>
          </div>
        )}

        {!recoveryMode && (
          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500 dark:text-[#9BA3B0]">
            {supabaseReady && mode === "login" && (
              <button
                type="button"
                onClick={() => switchMode("reset")}
                className="font-medium text-sky-600 hover:underline dark:text-sky-400"
              >
                Esqueci minha senha
              </button>
            )}
            {supabaseReady && mode === "reset" && (
              <button
                type="button"
                onClick={() => switchMode("login")}
                className="font-medium text-sky-600 hover:underline dark:text-sky-400"
              >
                Voltar para login
              </button>
            )}
            {legacyPasswordEnabled && supabaseReady && mode !== "legacy" && (
              <button
                type="button"
                onClick={() => switchMode("legacy")}
                className="ml-auto text-slate-500 hover:text-slate-800 hover:underline dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
              >
                Senha admin
              </button>
            )}
            {supabaseReady && mode === "legacy" && (
              <button
                type="button"
                onClick={() => switchMode("login")}
                className="font-medium text-sky-600 hover:underline dark:text-sky-400"
              >
                Entrar com conta de usuário
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
