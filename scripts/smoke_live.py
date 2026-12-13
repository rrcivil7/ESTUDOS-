"""Smoke test real de latência e qualidade (lê apenas variáveis de ambiente, nunca grava chaves)."""
from __future__ import annotations

import sys
import time

from core.config import get_gemini_keys, get_notion_config
from core.notion_client import NotionClient
from core.text_tools import html_to_text
from core.workflows import build_notion_live_step, generate_v4_cards


def main() -> int:
    keys = get_gemini_keys()
    notion_token, _ = get_notion_config()
    if not keys and not notion_token:
        print("Nenhuma chave no ambiente. Exemplo de uso temporário (não fica salvo):")
        print('  GEMINI_API_KEY="sua_chave" NOTION_TOKEN="seu_token" python3 scripts/smoke_live.py')
        return 0

    if keys:
        t0 = time.perf_counter()
        cards, resp = generate_v4_cards(
            "IAM de parede inferior (D2, D3, aVF): pedir V3R e V4R. No IAM de VD evitar morfina, nitrato e BB; tratar com volume e reperfusão.",
            qtd=2,
            default_tag="Cardiologia::SCA",
            keys=keys,
        )
        dt = time.perf_counter() - t0
        viol = sum(len(c.get("violations", [])) for c in cards)
        print(f"[GEMINI V4] OK | modelo={resp.model} | tempo={dt:.2f}s | cards={len(cards)} | violacoes={viol}")
        for i, c in enumerate(cards, start=1):
            print(f"  Card {i}: {html_to_text(c['frente'])[:90]}")

        t1 = time.perf_counter()
        doc, _, r1 = build_notion_live_step(None, tema_aula="SCA", novo_topico="Definição e classificação: AI, IAMSSST e IAMCSST", keys=keys)
        dt1 = time.perf_counter() - t1
        t2 = time.perf_counter()
        doc2, blocks2, r2 = build_notion_live_step(doc, tema_aula="SCA", novo_topico="IAM de VD: clínica e o que não usar (M, N, B)", keys=keys)
        dt2 = time.perf_counter() - t2
        print(
            f"[GEMINI NOTION LIVE] OK | passo1={dt1:.2f}s ({r1.model}) | passo2={dt2:.2f}s ({r2.model}) "
            f"| blocos_spec={len(doc2['blocos'])} | blocos_api={len(blocks2)}"
        )

    if notion_token:
        ok, msg = NotionClient(token=notion_token).test_connection()
        print(f"[NOTION] {'OK' if ok else 'ERRO'} | {msg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
