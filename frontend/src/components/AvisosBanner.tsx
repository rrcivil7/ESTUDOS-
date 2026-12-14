interface Props {
  avisos: string[];
  onDismiss?: () => void;
}

export function AvisosBanner({ avisos, onDismiss }: Props) {
  if (!avisos.length) return null;
  return (
    <div className="banner-warn" role="status">
      <div className="row-between" style={{ marginBottom: 4 }}>
        <strong>Avisos ({avisos.length})</strong>
        {onDismiss && (
          <button type="button" className="btn btn-sm btn-ghost" onClick={onDismiss}>
            Fechar
          </button>
        )}
      </div>
      <ul style={{ margin: "0 0 0 18px", padding: 0 }}>
        {avisos.map((msg, i) => (
          <li key={i} style={{ marginBottom: 2 }}>
            {msg}
          </li>
        ))}
      </ul>
    </div>
  );
}
