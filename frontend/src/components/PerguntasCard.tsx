import { useState } from "react";
import type { PerguntaPendente } from "../lib/types";

interface Props {
  perguntas: PerguntaPendente[];
  loading?: boolean;
  onSubmit: (respostas: Record<string, string>) => void;
  onSkip: () => void;
}

export function PerguntasCard({ perguntas, loading, onSubmit, onSkip }: Props) {
  const [values, setValues] = useState<Record<string, string>>({});
  if (!perguntas.length) return null;

  return (
    <div className="card" style={{ borderColor: "var(--accent)", borderWidth: 2 }}>
      <strong style={{ display: "block", marginBottom: 8 }}>
        Preciso de uma confirmação antes de continuar
      </strong>
      {perguntas.map((p) => (
        <div key={p.id} className="field">
          <label className="label">{p.pergunta}</label>
          {p.opcoes && p.opcoes.length > 0 ? (
            <div className="row">
              {p.opcoes.map((opt) => (
                <button
                  key={opt}
                  type="button"
                  className={`btn ${values[p.id] === opt ? "active" : ""}`}
                  onClick={() => setValues((prev) => ({ ...prev, [p.id]: opt }))}
                >
                  {opt}
                </button>
              ))}
            </div>
          ) : (
            <input
              className="input"
              value={values[p.id] || ""}
              placeholder={p.placeholder || "Digite sua resposta..."}
              onChange={(e) => setValues((prev) => ({ ...prev, [p.id]: e.target.value }))}
            />
          )}
        </div>
      ))}
      <div className="row" style={{ marginTop: 10 }}>
        <button
          type="button"
          className="btn btn-primary"
          disabled={loading}
          onClick={() => onSubmit(values)}
        >
          {loading ? "Processando..." : "Enviar resposta"}
        </button>
        <button type="button" className="btn" disabled={loading} onClick={onSkip}>
          Não tenho / continuar assim mesmo
        </button>
      </div>
    </div>
  );
}
