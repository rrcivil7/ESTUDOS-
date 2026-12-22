# Identidade Visual — ESTUDOS

Guia rápido dos ativos vetoriais oficiais do app (SVG puro, cores chapadas, sem gradientes, sombras, brilhos ou efeitos 3D).

## Paleta Oficial

| Elemento | Hex |
| --- | --- |
| Fundo escuro | `#0D1117` |
| Ficha traseira (índigo, atrás à direita e acima) | `#4F46E5` |
| Ficha frontal (azul sky) | `#0EA5E9` |
| Faixa superior da ficha frontal | `#38BDF8` |
| Recortes em espaço negativo (gap, cruz e `"R"`) | `#0D1117` (com fundo) ou transparente (`logo-mark.svg`) |

## Marca Registrada `"R"` Padronizada

`viewBox="0 0 100 100"` — arquivo: `frontend/public/r-mark.svg`

```xml
<path fill="#0D1117" fill-rule="evenodd" d="M20 12 H54 A22 22 0 0 1 62.75 54.2 L79.65 88 H64 L48 56 H34 V88 H20 Z M34 25 V43 H54 A9 9 0 0 0 54 25 Z"/>
```

Atributo `d` exato para reuso em outros apps:

```text
M20 12 H54 A22 22 0 0 1 62.75 54.2 L79.65 88 H64 L48 56 H34 V88 H20 Z M34 25 V43 H54 A9 9 0 0 0 54 25 Z
```

## Arquivos em `frontend/public/`

- `r-mark.svg` — marca `"R"` vetorial padronizada (`100x100`)
- `favicon.svg` — ícone principal com cantos arredondados (`rx="108"`, `512x512`)
- `logo-mark.svg` — logo transparente vazada com máscaras para headers, cards e sobreposições
- `favicon.ico` — ícone legado contendo `16x16` e `32x32`
- `favicon-32x32.png` — PNG `32x32`
- `apple-touch-icon.png` — PNG `180x180` com fundo quadrado opaco `#0D1117`
- `icon-192.png` — ícone PWA `192x192` com fundo quadrado opaco `#0D1117`
- `icon-512.png` — ícone PWA `512x512` com fundo quadrado opaco `#0D1117`
- `icon-512-maskable.png` — ícone PWA maskable `512x512` (fundo `#0D1117`, escala `0.84` para safe zone do Android)
