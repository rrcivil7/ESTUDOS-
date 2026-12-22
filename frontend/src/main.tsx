import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </StrictMode>
);


// ESTUDOS_AUTO_GROW: garante que todo <textarea> cresça na vertical conforme o texto
if (typeof window !== "undefined") {
  const autoGrow = (el: EventTarget | null) => {
    if (!(el instanceof HTMLTextAreaElement)) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight + 2, Math.round(window.innerHeight * 0.6))}px`;
  };
  document.addEventListener("input", (e) => autoGrow(e.target), true);
  document.addEventListener("paste", (e) => {
    const target = e.target;
    requestAnimationFrame(() => autoGrow(target));
  }, true);
  document.addEventListener("focusin", (e) => autoGrow(e.target), true);
}
