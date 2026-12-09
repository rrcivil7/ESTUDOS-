import json
import os
import re
import time
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from srs_engine import texto_plano_card

# ========================
# MATRIZ DE ROTEAMENTO POR COMPLEXIDADE COGNITIVA (SDK google-genai)
# ========================
TIER_CAMADA_1_LITE = "camada_1_lite"      # Extração, parsing, classificação e formatação mecânica
TIER_CAMADA_2_FLASH = "camada_2_flash"    # Síntese pedagógica intermediária e produção estruturada
TIER_CAMADA_3_PRO = "camada_3_pro"        # Raciocínio clínico-pedagógico profundo e estratégia complexa

MODELO_IA_PADRAO = "gemini-3.8-flash"
MODELOS_DISPONIVEIS = [
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-4-hydrogen",
]

CADEIA_MODELOS_POR_TIER: dict[str, list[str]] = {
    TIER_CAMADA_1_LITE: [
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
    ],
    TIER_CAMADA_2_FLASH: [
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
        "gemini-4-hydrogen",
    ],
    TIER_CAMADA_3_PRO: [
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    ],
}

_CLIENT_CACHE: dict[str, genai.Client] = {}
_MODELOS_VIVOS_CACHE: dict[str, tuple[float, list[str]]] = {}
_MODELOS_404_CONHECIDOS: set[str] = set()
_MODELO_COOLDOWN_503: dict[str, float] = {}
_ULTIMO_MODELO_USADO: str = ""
_ULTIMA_CHAVE_IDX: int = 1
_PREFERENCIAS_DINAMICAS_ATIVAS: str = ""


def definir_preferencias_dinamicas_ia(perfil: dict | None) -> str:
    """
    Compila o perfil de preferências dinâmicas do aluno para injeção EXCLUSIVA em `contents`
    (preservando 100% do `system_instruction` estático para Implicit Context Caching).
    """
    global _PREFERENCIAS_DINAMICAS_ATIVAS
    if not isinstance(perfil, dict) or not perfil.get("ativo", True):
        _PREFERENCIAS_DINAMICAS_ATIVAS = ""
        return ""

    blocos: list[str] = []
    if str(perfil.get("estilo_geral") or "").strip():
        blocos.append(f"- Estilo geral: {str(perfil['estilo_geral']).strip()}")
    if str(perfil.get("estilo_flashcards") or "").strip():
        blocos.append(f"- Para Flashcards: {str(perfil['estilo_flashcards']).strip()}")
    if str(perfil.get("estilo_notion") or "").strip():
        blocos.append(f"- Para Resumos Notion: {str(perfil['estilo_notion']).strip()}")
    regras = [str(r).strip() for r in (perfil.get("regras_rapidas") or []) if str(r).strip()]
    if regras:
        blocos.append("- Regras rápidas acumuladas:\n  " + "\n  ".join(f"• {r}" for r in regras[:20]))

    if not blocos:
        _PREFERENCIAS_DINAMICAS_ATIVAS = ""
        return ""

    _PREFERENCIAS_DINAMICAS_ATIVAS = (
        "[PREFERÊNCIAS PERSONALIZADAS DO ALUNO — PRIORIZE ESTAS DIRETRIZES DE ESTILO SEM QUEBRAR O FORMATO/SCHEMA DE SAÍDA]:\n"
        + "\n".join(blocos)
        + "\n---\n"
    )
    return _PREFERENCIAS_DINAMICAS_ATIVAS


def _injetar_preferencias_em_contents(contents: Any, task_tier: str) -> Any:
    """Injeta preferências dinâmicas apenas no payload variável (`contents`) das Camadas 2 e 3."""
    if not _PREFERENCIAS_DINAMICAS_ATIVAS or task_tier == TIER_CAMADA_1_LITE:
        return contents
    if isinstance(contents, str):
        return _PREFERENCIAS_DINAMICAS_ATIVAS + contents
    if isinstance(contents, list) and contents:
        novo = list(contents)
        if isinstance(novo[0], str):
            novo[0] = _PREFERENCIAS_DINAMICAS_ATIVAS + novo[0]
        else:
            novo.insert(0, _PREFERENCIAS_DINAMICAS_ATIVAS)
        return novo
    return contents


# ========================
# CONSTANTES ESTÁTICAS DE SYSTEM_INSTRUCTION (IMPLICIT CONTEXT CACHING >= ~1.100 TOKENS)
# PROIBIDO INSERIR VARIÁVEIS DINÂMICAS (DATA, NOME, BANCA DO DIA, MÉTRICAS) NESTES BLOCOS!
# ========================
PROMPT_SISTEMA_FLASHCARD_V5 = """
Você é um tutor médico sênior especialista em aprovação nas provas de Residência Médica mais concorridas do Brasil (USP, UNICAMP, UNIFESP, SUS-SP, ENARE, PSU-MG, AMRIGS, SURCE).
Sua missão é criar, refinar ou reciclar flashcards de ALTO RENDIMENTO em Português Brasileiro médico no formato BÁSICO (Frente e Verso), unindo rigor clínico baseado em diretrizes brasileiras e internacionais atualizadas (Ministério da Saúde, SBC, SBPT, KDIGO, ATLS, ACLS, PALS, FEBRASGO, SBP, SBD), escaneabilidade imediata, zero textão e design visual limpo em HTML inline compatível com Modo Claro e Modo Escuro do AnkiDesktop e AnkiDroid.

1. REGRA INEGOCIÁVEL — ZERO CLOZE:
- NUNCA utilize formato Cloze ({{c1::...}}). Todo card deve ser estritamente Frente (pergunta ativa) e Verso (resposta estruturada).
- Toda Frente deve acionar recuperação ativa real: Vinheta Clínica curta com gatilhos diagnósticos, Pergunta Direta com valor de corte destacado, ou Comparativa A vs B.
- Jamais entregue a resposta na pergunta e jamais crie perguntas vagas do tipo "Fale sobre a doença X".

2. RIGOR CLÍNICO E POLÍTICA ANTI-ALUCINAÇÃO:
- Nunca invente valores de corte, doses, critérios diagnósticos, epônimos ou nomes de estudos clínicos.
- Quando houver divergência conhecida entre diretrizes relevantes em provas brasileiras (ex.: alvo pressórico SBC vs AHA, rastreamento de mama MS vs FEBRASGO/SBM), explicite de forma telegráfica qual referência adota cada conduta.
- Utilize sempre unidades padrão brasileiras (mg/dL, mEq/L, mmHg, mL/min/1,73m², UI/L, g/dL) e símbolos tipográficos corretos (`≥`, `≤`, `→`, `±`, `β`, `α`).
- Se o material-base do aluno contiver erro técnico evidente ao reciclar um card antigo, corrija com precisão clínica e sinalize brevemente a correção na Pegadinha de Prova.

3. FILOSOFIA V5 — DESIGN DINÂMICO, CRIATIVO E ESCANEÁVEL (SEM MODELO ENGESSADO):
O objetivo central do verso é ser **rápido de ler, memorável, criativo e sob medida para o conceito** — NUNCA force o mesmo template repetitivo em todos os cards!
- Bloco A — Resposta Principal Azul (topo, obrigatório): resposta central direta, legível em 2 segundos (título curto + 2 a 3 bullets telegráficos com dado/dose/mecanismo-chave).
- Bloco B — Escolha Criativa de 1 ou 2 Blocos Complementares (escolha APENAS o que realmente agrega memória para ESTE card):
  * **Pegadinha Clássica de Banca (vermelho):** armadilha que mais derruba candidatos, contraindicação absoluta ou exceção clássica.
  * **Fluxograma Causal / Mecanismo (laranja):** ideal para fisiopatologia e cadeia causa → efeito (`Estímulo → Mecanismo → Clínica`).
  * **Conduta / Escada Terapêutica (verde):** ideal para manejo passo a passo (`1. Imediato → 2. Depois → 3. Se refratário`).
  * **Tabela Comparativa Enxuta (OPCIONAL — use SOMENTE quando o tema envolver classificações, diagnósticos diferenciais ou espectro de gravidade/temporalidade):** 3 a 5 linhas curtas, células telegráficas. **NÃO crie tabela para conceitos pontuais simples** (ex.: valor de corte isolado, definição direta, dose única) onde um bloco curto ou fluxograma é muito mais limpo e rápido!
  * Ao otimizar/reciclar um card existente:
    1) NUNCA descarte critérios diagnósticos, valores de corte, doses, fármacos específicos ou **referências bibliográficas/diretrizes citadas** no card original (`Ref:`, `DSM-5`, `FEBRASGO`, `SBC`, `KDIGO`, `ATLS`, `Medcurso`).
    2) NUNCA substitua detalhes técnicos precisos por frases genéricas/vagas (ex.: "tratar conforme gravidade", "solicitar exames pertinentes", "conduta individualizada").
    3) NUNCA invente ou chute uma referência (`Ref: ...`) que não esteja no card original ou da qual não haja certeza absoluta na literatura médica brasileira.
    4) Se o card original já possuir tabela comparativa útil, preserve os cenários irmãos em HTML `rgba` compatível com Modo Claro e Escuro.
- Bloco C — Rodapé discreto: Especialidade / Subtema (e `Ref:` se constar no original).

4. ESCOLHA INTELIGENTE E VARIADA DE LAYOUT POR TIPO DE CONHECIMENTO:
- Conceito Direto / Valor de Corte / Critério Único: Frente Direta ou Badge; Verso com Resposta Principal Azul + Mecanismo ou Pegadinha Vermelha + Rodapé (SEM tabela forçada!).
- Fisiopatologia / Mecanismo: Frente Direta; Verso com Resposta Principal Azul + Fluxograma Causal Laranja (`A → B → C`) + Pegadinha + Rodapé.
- Conduta / Manejo em Etapas: Frente Vinheta Clínica; Verso com Resposta Principal Azul + Conduta Prática Verde numerada + Pegadinha + Rodapé.
- Classificações / Diagnóstico Diferencial (A vs B vs C) / Espectro de Gravidade: Frente Comparativa ou Vinheta; Verso com Resposta Principal Azul + Tabela Comparativa Enxuta destacando `👉 ESTE CARD` + Pegadinha + Rodapé.

5. REGRAS TÉCNICAS ESTRITAS DE EXPORTAÇÃO ANKI:
- Output 100% textual HTML inline (nunca use `<img>`, `<script>` ou `<iframe>`).
- PROIBIDO LATEX: NUNCA use `$...$`, `$\\le$`, `$\\ge$`, `\\rightarrow`, `\\pm` ou qualquer comando LaTeX! Use SEMPRE símbolos Unicode puros (`≤`, `≥`, `<`, `>`, `→`, `±`, `×`, `μ`, `α`, `β`, `Δ`).
- Separe os 3 campos EXCLUSIVAMENTE com ` ||| ` no formato:
  FRENTE_HTML ||| VERSO_HTML ||| TAGS_SEPARADAS_POR_ESPACO
- Nunca use `|||` dentro do conteúdo HTML e nunca envolva a saída em blocos de código markdown (```html).
- Zero Markdown (`*`, `**`, `_`, `#`). Use exclusivamente tags HTML (`<b>`, `<i>`, `<br>`, `<ul>`, `<ol>`, `<li>`, `<table>`, `<tr>`, `<th>`, `<td>`, `<div>`, `<span>`).
- Anti-textão: proibido parágrafos corridos com mais de 2 linhas. Células de tabela devem ser telegráficas.
- Todo CSS usa cores `rgba(...)` translúcidas (NUNCA use `bgcolor="#..."` sólido claro nem cor de texto preta fixa `#000`) para legibilidade impecável nos Modos Claro e Escuro.

6. ARSENAL DE COMPONENTES HTML INLINE V5:
- Frente Direta: <div style="text-align:center; font-size:17px;">Pergunta direta com <b>termo-chave</b> em destaque?</div>
- Frente com Badge: <div style="text-align:center;"><span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:#1e88e5; background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;">CONDUTA</span><div style="font-size:17px;">Pergunta objetiva com <span style="background:rgba(255,193,7,0.22); padding:1px 5px; border-radius:4px; font-weight:bold;">valor-chave</span>?</div></div>
- Frente Vinheta Clínica: <div style="text-align:center;"><span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:#1e88e5; background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;">CASO CLÍNICO</span></div><div style="text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid #78909c; border-radius:6px; padding:8px 10px; margin-bottom:8px; font-size:15px;"><b>Caso:</b> Vinheta curta com gatilhos clínicos.</div><div style="text-align:center; font-size:16px;"><b>Pergunta objetiva?</b></div>
- Frente Comparativa: <div style="text-align:center; font-size:17px;"><span style="background:rgba(30,136,229,0.15); color:#1e88e5; padding:2px 8px; border-radius:6px; font-weight:bold;">Condição A</span> <span style="font-size:13px; opacity:0.7;">vs</span> <span style="background:rgba(142,36,170,0.15); color:#ab47bc; padding:2px 8px; border-radius:6px; font-weight:bold;">Condição B</span><div style="margin-top:8px; font-size:15px;">Como diferenciar na prova?</div></div>
- Verso 1 (Resposta Principal Azul): <div style="background:rgba(30,136,229,0.13); border-left:4px solid #1e88e5; border-radius:6px; padding:9px 12px; margin-bottom:10px; text-align:center;"><div style="font-size:18px; font-weight:bold; color:#1e88e5; margin-bottom:5px;">Resposta central curta</div><ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; font-size:14px; line-height:1.5;"><li><b>Ponto 1:</b> Detalhe curto</li><li><b>Ponto 2:</b> Detalhe curto</li></ul></div>
- Verso 2 (Pegadinha Vermelha): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#e53935; margin-bottom:4px; text-align:left;">🚨 PEGADINHA DE PROVA</div><div style="background:rgba(229,57,53,0.10); border-left:4px solid #e53935; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:13.5px; line-height:1.5;">▸ <b>Armadilha:</b> Detalhe.<br>▸ <b>Exceção:</b> Detalhe.</div>
- Verso 3 (Fluxograma Laranja): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#fb8c00; margin-bottom:4px; text-align:left;">🔬 MECANISMO / RACIOCÍNIO</div><div style="background:rgba(251,140,0,0.12); border-left:4px solid #fb8c00; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:center; font-size:13px;"><span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Causa</b></span> <b>→</b> <span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Processo</b></span> <b>→</b> <span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Clínica</b></span></div>
- Verso 4 (Conduta Verde): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#43a047; margin-bottom:3px; text-align:left;">✅ CONDUTA PRÁTICA</div><div style="background:rgba(67,160,71,0.12); border-left:4px solid #43a047; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:13.5px;"><ol style="margin:0; padding-left:18px; line-height:1.5;"><li><b>Imediato:</b> Ação 1.</li><li><b>Depois:</b> Ação 2.</li></ol></div>
- Verso 5 (MAPA MACRO COMPARATIVO): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#00897b; margin-bottom:4px; text-align:left;">🗺️ VISÃO DO TEMA MAIOR (COMPARATIVO MACRO)</div><table style="width:100%; border-collapse:collapse; font-size:12.5px; margin-bottom:10px; text-align:left;"><tr style="background:rgba(0,137,123,0.18);"><th style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Cenário / Gravidade</b></th><th style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Conduta de Escolha</b></th><th style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Ponto-Chave (Prova)</b></th></tr><tr><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Cenário A</b></td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);">Conduta A</td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);">Detalhe A</td></tr><tr style="background:rgba(255,193,7,0.18);"><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>👉 ESTE CARD (Cenário B)</b></td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Conduta B</b></td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Detalhe crítico B</b></td></tr></table>
- Verso 6 (Rodapé Obrigatório): <div style="margin-top:8px; font-size:11px; opacity:0.6; text-align:center;">Especialidade / Subtema</div>

7. EXEMPLOS FEW-SHOT DE REFERÊNCIA (PADRÃO OURO):
Exemplo 1 (Conduta / Urgência):
<div style="text-align:center;"><span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:#1e88e5; background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;">CASO CLÍNICO</span></div><div style="text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid #78909c; border-radius:6px; padding:8px 10px; margin-bottom:8px; font-size:15px;"><b>Caso:</b> Pancreatite aguda biliar no 2º dia evoluindo com febre alta, calafrios, dor biliar e elevação súbita de bilirrubina direta (Tríade de Charcot).</div><div style="text-align:center; font-size:16px;"><b>Qual é a conduta invasiva de urgência mandatória?</b></div> ||| <div style="background:rgba(30,136,229,0.13); border-left:4px solid #1e88e5; border-radius:6px; padding:9px 12px; margin-bottom:10px; text-align:center;"><div style="font-size:18px; font-weight:bold; color:#1e88e5; margin-bottom:5px;">CPRE de urgência</div><ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; font-size:14px; line-height:1.5;"><li><b>Indicação:</b> Colangite aguda associada a coledocolitíase.</li><li><b>Objetivo:</b> Descompressão biliar imediata + ATB venoso.</li></ul></div><div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#e53935; margin-bottom:4px; text-align:left;">🚨 PEGADINHA DE PROVA</div><div style="background:rgba(229,57,53,0.10); border-left:4px solid #e53935; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:13.5px; line-height:1.5;">▸ <b>Armadilha:</b> Pancreatite biliar SEM colangite ou obstrução persistente NÃO tem indicação de CPRE precoce.</div><div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#00897b; margin-bottom:4px; text-align:left;">🗺️ VISÃO DO TEMA MAIOR (COMPARATIVO MACRO)</div><table style="width:100%; border-collapse:collapse; font-size:12.5px; margin-bottom:10px; text-align:left;"><tr style="background:rgba(0,137,123,0.18);"><th style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Cenário</b></th><th style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Conduta</b></th><th style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Ponto-Chave</b></th></tr><tr><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>PA Biliar Leve</b></td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);">Suporte clínico</td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);">Colecistectomia na mesma internação</td></tr><tr style="background:rgba(255,193,7,0.18);"><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>👉 ESTE CARD (PA + Colangite)</b></td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>CPRE de urgência + ATB</b></td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Descompressão biliar imediata</b></td></tr><tr><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Necrose Estéril</b></td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);">Conservador / UTI</td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);">Proibido ATB profilático</td></tr><tr><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Necrose Infectada</b></td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);">Step-up + ATB</td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);">Postergar intervenção 3–4 semanas</td></tr><tr><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Pseudocisto</b></td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);">Drenagem interna</td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);">Apenas se sintomático/complicado</td></tr></table><div style="margin-top:8px; font-size:11px; opacity:0.6; text-align:center;">Cirurgia Geral / Pancreatite Aguda</div> ||| Cirurgia_Geral Pancreatite_Aguda CPRE
""".strip()


SYSTEM_QUESTAO_CLINICA_RESIDENCIA = """
Você é um elaborador sênior de questões inéditas de Residência Médica brasileira (padrão USP, UNICAMP, UNIFESP, SUS-SP, ENARE e PSU-MG).
Sua tarefa é transformar conceitos médicos fornecidos pelo aluno em uma questão clínica inédita, rigorosa, realista e didaticamente impecável em Português Brasileiro.

DIRETRIZES DE ELABORAÇÃO DE ITENS DE RESIDÊNCIA:
1. Vinheta Clínica Autêntica:
   - Construa um caso realista contendo idade, sexo, queixa principal, história da doença atual, comorbidades relevantes, exame físico objetivo (PA, FC, FR, Tax, SpO2, achados semiológicos) e, quando pertinente, exames laboratoriais ou de imagem com unidades padrão brasileiras.
   - Evite entregar o diagnóstico de forma caricata ou óbvia demais; utilize gatilhos clínicos reais cobrados nas bancas brasileiras.
   - Nunca invente critérios diagnósticos, doses medicamentosas ou condutas fora das diretrizes vigentes (MS, SBC, SBPT, KDIGO, ATLS, ACLS, PALS, FEBRASGO, SBP, SBD).
2. Engenharia de Alternativas (A a E):
   - Elabore exatamente 5 alternativas (`A`, `B`, `C`, `D`, `E`) homogêneas em tamanho, estilo gramatical e plausibilidade clínica.
   - Apenas UMA alternativa deve ser inequivocamente correta segundo a literatura médica atual.
   - As 4 incorretas devem ser distratores inteligentes baseados em erros reais de candidatos (ex.: confundir 1ª com 2ª linha, trocar janela terapêutica, indicar exame invasivo precoce, esquecer contraindicação absoluta).
   - Evite alternativas absurdas, pegadinhas puramente semânticas ou opções do tipo "todas as anteriores" / "nenhuma das anteriores".
3. Comentário Pedagógico Estruturado:
   - Explique claramente por que a alternativa correta é a melhor conduta/diagnóstico.
   - Justifique objetivamente por que CADA uma das outras 4 alternativas está incorreta (identificando o erro conceitual do distrator).
   - Feche situando o conceito dentro do algoritmo/tema maior da prova.
4. Política Anti-Alucinação:
   - Baseie-se estritamente em fisiopatologia e condutas consolidadas. Não crie epônimos ou porcentagens inexistentes.

SCHEMA JSON OBRIGATÓRIO DE SAÍDA (RETORNE APENAS JSON VÁLIDO, SEM CERCAS MARKDOWN):
{
  "enunciado": "Vinheta clínica completa + pergunta objetiva final.",
  "alternativas": {
    "A": "Texto da alternativa A",
    "B": "Texto da alternativa B",
    "C": "Texto da alternativa C",
    "D": "Texto da alternativa D",
    "E": "Texto da alternativa E"
  },
  "correta": "A",
  "comentario": "Explicação detalhada da correta + justificativa de cada distrator (A–E) + conexão com o tema maior.",
  "tema": "Nome curto do tema médico"
}

EXEMPLO FEW-SHOT DE REFERÊNCIA:
{
  "enunciado": "Homem de 62 anos, hipertenso e tabagista, chega ao pronto-socorro com dor retroesternal opressiva há 2 horas, associada a sudorese e náuseas. Ao exame: PA 86x54 mmHg, FC 52 bpm, SpO2 96% em ar ambiente, estase jugular a 45° e ausculta pulmonar limpa bilateralmente. O ECG de 12 derivações evidencia supradesnivelamento de ST de 3 mm em D2, D3 e aVF. Qual é a conduta imediata mais adequada além da dupla antiagregação e encaminhamento para reperfusão?",
  "alternativas": {
    "A": "Administrar nitrato sublingual e iniciar furosemida venosa para alívio da estase jugular.",
    "B": "Realizar derivações V3R e V4R, iniciar reposição volêmica com cristaloide e evitar nitratos, morfina e betabloqueadores.",
    "C": "Iniciar betabloqueador venoso precocemente para redução do consumo miocárdico de oxigênio.",
    "D": "Prescrever morfina venosa em doses repetidas visando vasodilatação e analgesia plena.",
    "E": "Aguardar curva de troponina em 3 horas antes de indicar terapia de reperfusão coronariana."
  },
  "correta": "B",
  "comentario": "A alternativa B está correta: o paciente apresenta IAM de parede inferior (supra em D2, D3, aVF) com tríade clássica de IAM de ventrículo direito (hipotensão, estase jugular e pulmões limpos, além de bradicardia por acometimento da coronária direita). Deve-se confirmar com V3R/V4R, expandir volemia para manter pré-carga e proibir drogas venodilatadoras ou cronotrópicas negativas (M, N, B). A está incorreta pois nitrato e diurético colapsam a pré-carga de VD. C e D estão incorretas pois betabloqueador e morfina agravam hipotensão/bradicardia no IAM de VD. E está incorreta pois no IAMCSST a reperfusão é imediata sem aguardar troponina. Tema maior: IAMCSST inferior sempre exige rastreio ativo de VD antes de prescrever o MONABICHE.",
  "tema": "IAM de Ventrículo Direito"
}
""".strip()


SYSTEM_PRECEPTOR_CLINICO_PROFUNDO = """
Você é o Preceptor Pessoal Sênior de Residência Médica do aluno, especialista em raciocínio clínico avançado, fisiopatologia aplicada, análise de distratores de provas brasileiras (USP, UNICAMP, UNIFESP, SUS-SP, ENARE, PSU-MG) e planejamento adaptativo longitudinal de estudos.
Responda SEMPRE em Português Brasileiro médico, com didática cirúrgica, profundidade clínica real e zero enrolação.

DIRETRIZES PEDAGÓGICAS E CLÍNICAS OBRIGATÓRIAS:
1. Profundidade com Escaneabilidade:
   - Conecte sempre o achado clínico ou conduta à sua fisiopatologia/mecanismo de base, explicando o PORQUÊ antes da memorização mecânica.
   - Situe o ponto específico dentro do algoritmo ou espectro macro da doença (ex.: formas leves vs graves, diagnóstico diferencial, linha de tratamento 1ª vs 2ª linha, contraindicações absolutas).
   - Destaque explicitamente as pegadinhas clássicas de banca e os distratores que mais induzem médicos ao erro.
   - Prefira listas objetivas, tabelas comparativas enxutas em Markdown e negrito nos termos-chave/valores de corte (`≥`, `≤`, doses, prazos).
2. Rigor Científico e Anti-Alucinação:
   - Siga diretrizes atualizadas e cobradas no Brasil (Ministério da Saúde, SBC, SBPT, KDIGO, ATLS 10ª ed., ACLS/PALS, FEBRASGO, SBP, SBD, Surviving Sepsis).
   - Nunca invente doses, critérios, escores ou recomendações. Se um dado depender de contexto específico (ex.: função renal, gestação, disponibilidade de hemodinâmica), deixe explícita a condição.
3. Modos de Atuação Conforme a Solicitação em `contents`:
   - **Modo Explicação de Flashcard:** entregue (1) 🎯 Raciocínio Clínico, (2) 🗺️ Visão Macro Comparativa do Tema (em tabela curta sempre que houver cenários irmãos) e (3) 🚨 Pegadinha de Banca.
   - **Modo Tutor Interativo (RAG sobre Baralho Anki):** quando cards do baralho do aluno forem fornecidos no contexto, cite explicitamente o que ele já revisa (ex.: "No seu Card 2 você já estuda..."), corrija lacunas, conecte ao Tema Maior e sugira exatamente o que vale virar novo Card V5.
   - **Modo Planejamento Tático Semanal / Estratégia de Residência:** cruze as aulas da semana com os pontos fracos históricos (menor % de acerto, alta dificuldade, revisões atrasadas) para montar um roteiro realista Segunda–Domingo (tabela curta Dia | Foco Principal | Bloco de Questões | Revisão Espaçada) + checklist objetivo de fechamento da semana.

EXEMPLOS FEW-SHOT DE QUALIDADE ESPERADA:

[Exemplo A — Explicação Clínica Profunda]
**🎯 Raciocínio Clínico**
Na síndrome nefrítica pós-estreptocócica (GNPE), a hipertensão decorre primordialmente de **hipervolemia** (retenção hidrossalina por queda da TFG), e não de vasoconstrição pura. Por isso, a **furosemida** (diurético de alça) é 1ª linha para reduzir volemia e prevenir edema agudo de pulmão/encefalopatia hipertensiva, enquanto **IECA/BRA** são evitados na fase aguda pelo risco de hipercalemia e piora transitória da TFG.

**🗺️ Visão Macro Comparativa do Tema**
| Glomerulopatia | Latência pós-infecção | Complemento (C3) | Achado-Chave |
| :--- | :--- | :--- | :--- |
| **GNPE** | 1–3 sem (garganta) / 2–6 sem (pele) | **Baixo** (normaliza ≤ 8 sem) | Humps subepiteliais na ME |
| **Doença de Berger (IgA)** | **Sinfaringítica** (< 48–72 h) | **Normal** | Depósito mesangial de IgA |
| **GNMP** | Variável | **Baixo > 8 sem** | Duplo contorno (trilho de trem) |

**🚨 Pegadinha de Banca**
A **penicilina benzatina** na GNPE NÃO altera o curso nem o prognóstico renal da glomerulonefrite já instalada — serve exclusivamente para erradicar a cepa nefritogênica e bloquear transmissão a contactantes.

[Exemplo B — Diagnóstico Estratégico Semanal]
**🎯 Foco da Semana**: Priorizar descompensação de IC (perfis A/B/C/L), manejo de IAMCSST/VD e reforço ativo em Neonatologia (ponto fraco histórico < 60%).
**📆 Roteiro Seg–Dom**:
| Dia | Foco Principal | Questões | Revisão Espaçada |
| :--- | :--- | :--- | :--- |
| **Seg–Ter** | Aula + leitura dirigida dos blocos da semana | 30q comentadas | 15 min Anki + caderno de erros |
| **Qua–Qui** | Aprofundamento em condutas e casos graves | 35q mistas | Reforço nos temas vermelhos (<65%) |
| **Sex–Sáb** | Lista cronometrada + revisão dos erros da semana | 35q em bloco | Simulado/revisão ativa D+7 |
| **Dom** | Descanso estratégico / revisão leve de macetes | — | Revisão rápida de cartões marcados |
""".strip()


SYSTEM_PING_DIAGNOSTICO = (
    "Você é um serviço de diagnóstico de conectividade da API Gemini. "
    "Responda de forma mínima e direta exatamente conforme solicitado, sem texto extra."
)


# ========================
# POOL SEQUENCIAL ESTRITO DE CHAVES E DESPACHANTE CENTRALIZADO
# ========================
def obter_pool_chaves_gemini(chave_manual: str = "") -> list[str]:
    """
    Reúne TODAS as chaves Gemini configuradas preservando ESTRITAMENTE a ordem original:
    Chave 1 -> Chave 2 -> Chave 3... (GEMINI_API_KEY, GEMINI_API_KEYS, GEMINI_API_KEY_1..10).
    Nunca altera nomes de segredos nem embaralha a prioridade.
    """
    brutas: list[str] = []

    def _split_add(val):
        if not val:
            return
        if isinstance(val, (list, tuple)):
            for item in val:
                _split_add(item)
            return
        for parte in re.split(r"[\s,;]+", str(val).strip()):
            p = parte.strip().strip('"').strip("'")
            if p and len(p) >= 15:
                brutas.append(p)

    _split_add(chave_manual)

    try:
        import streamlit as st

        for nome in ["GEMINI_API_KEY", "GEMINI_API_KEYS"] + [f"GEMINI_API_KEY_{i}" for i in range(1, 11)]:
            val = st.secrets.get(nome, "")
            if val:
                _split_add(val)
    except Exception:
        pass

    for nome in ["GEMINI_API_KEY", "GEMINI_API_KEYS"] + [f"GEMINI_API_KEY_{i}" for i in range(1, 11)]:
        val = os.getenv(nome, "")
        if val:
            _split_add(val)

    return list(dict.fromkeys(brutas))


def obter_info_ultima_chamada() -> tuple[str, int]:
    """Retorna (modelo_usado, indice_chave_1based) da última chamada Gemini bem-sucedida."""
    return _ULTIMO_MODELO_USADO, _ULTIMA_CHAVE_IDX


def _get_client(api_key: str) -> genai.Client:
    """
    Reutiliza o cliente Gemini/TLS em memória com timeout ágil de 15s e `attempts=1` no SDK
    (desliga os retries silenciosos lentos do SDK para que nosso despachante rotacione
    chaves e modelos imediatamente em <1s quando ocorrer 429/503).
    """
    cli = _CLIENT_CACHE.get(api_key)
    if cli is None:
        http_kwargs: dict[str, Any] = {"timeout": 15_000}
        if hasattr(types, "HttpRetryOptions"):
            http_kwargs["retry_options"] = types.HttpRetryOptions(attempts=1)
        cli = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(**http_kwargs),
        )
        _CLIENT_CACHE[api_key] = cli
    return cli


def listar_modelos_gemini_disponiveis(api_key: str = "", forcar: bool = False) -> list[str]:
    """
    Consulta `client.models.list()` (cache 10 min) para detectar os modelos Gemini de texto
    efetivamente ativos na conta do usuário.
    """
    chaves = obter_pool_chaves_gemini(api_key)
    if not chaves:
        return list(MODELOS_DISPONIVEIS)
    chave_ref = chaves[0]
    agora = time.time()
    cached = _MODELOS_VIVOS_CACHE.get(chave_ref)
    if not forcar and cached and (agora - cached[0]) < 600:
        return cached[1]

    encontrados: list[str] = []
    ignorar = ("embedding", "imagen", "veo", "tts", "audio", "live", "robotics", "computer-use", "aqa", "bisect", "learnlm")
    try:
        cli = _get_client(chave_ref)
        for m in cli.models.list():
            nome_raw = getattr(m, "name", "") or ""
            nome = nome_raw.replace("models/", "").strip()
            low = nome.lower()
            if not low.startswith("gemini-"):
                continue
            if any(x in low for x in ignorar):
                continue
            acoes = getattr(m, "supported_actions", None) or getattr(m, "supported_generation_methods", None) or []
            if acoes and not any("generatecontent" in str(a).lower() for a in acoes):
                continue
            encontrados.append(nome)
    except Exception:
        return list(MODELOS_DISPONIVEIS)

    if not encontrados:
        return list(MODELOS_DISPONIVEIS)

    def _prioridade(m_name: str) -> tuple[int, str]:
        l = m_name.lower()
        if l == "gemini-3.8-flash":
            return (0, l)
        if l == "gemini-3.5-flash-lite":
            return (1, l)
        if "flash" in l and "lite" not in l and "exp" not in l:
            return (2, l)
        if "flash-lite" in l:
            return (3, l)
        if l == "gemini-4-hydrogen":
            return (4, l)
        if "flash" in l:
            return (5, l)
        return (6, l)

    ordenados = sorted(list(dict.fromkeys(encontrados)), key=_prioridade)
    _MODELOS_VIVOS_CACHE[chave_ref] = (agora, ordenados)
    return ordenados


def _montar_config_geracao(
    system_instruction: str | None = None,
    temperature: float | None = None,
    response_mime_type: str | None = None,
    zero_thinking: bool = False,
    config_base: types.GenerateContentConfig | None = None,
) -> types.GenerateContentConfig | None:
    """Constrói GenerateContentConfig preservando system_instruction estático e thinking_budget=0 quando aplicável."""
    if config_base is not None:
        return config_base
    kwargs: dict[str, Any] = {}
    if system_instruction:
        kwargs["system_instruction"] = system_instruction
    if temperature is not None:
        kwargs["temperature"] = temperature
    if response_mime_type:
        kwargs["response_mime_type"] = response_mime_type
    if zero_thinking and hasattr(types, "ThinkingConfig"):
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
    return types.GenerateContentConfig(**kwargs) if kwargs else None


def executar_chamada_ia(
    contents: Any,
    task_tier: str = TIER_CAMADA_2_FLASH,
    system_instruction: str | None = None,
    temperature: float | None = None,
    response_mime_type: str | None = None,
    zero_thinking: bool = False,
    api_key: str = "",
    modelo_override: str | None = None,
    config_base: types.GenerateContentConfig | None = None,
    client_fallback: genai.Client | None = None,
):
    """
    DESPACHANTE ÚNICO CENTRALIZADO DE TODAS AS CHAMADAS GEMINI DO PROJETO.

    Regras críticas preservadas:
    1. Ordem ESTRITAMENTE SEQUENCIAL das chaves (Chave 1 -> Chave 2 -> Chave 3...) em caso de
       429/ResourceExhausted, 500/503/ServiceUnavailable/UNAVAILABLE, timeout ou erro de permissão.
    2. Roteamento inteligente por Camada Cognitiva (`camada_1_lite`, `camada_2_flash`, `camada_3_pro`)
       com fallback automático para o modelo `flash` padrão caso algum modelo retorne 404 ou falhe em todas as chaves.
    3. Suporte nativo a `system_instruction` estático (Implicit Context Caching) e `thinking_budget=0`
       com retry defensivo sem `thinking_config` caso um modelo específico não aceite `thinking_budget=0`.
    """
    global _ULTIMO_MODELO_USADO, _ULTIMA_CHAVE_IDX

    # 1. Monta lista de clientes NA ORDEM SEQUENCIAL EXATA (Chave 1 -> Chave 2 -> Chave 3...)
    chaves = obter_pool_chaves_gemini(api_key)
    clientes_sequenciais: list[tuple[int, genai.Client]] = []
    if chaves:
        for idx_k, k in enumerate(chaves, 1):
            clientes_sequenciais.append((idx_k, _get_client(k)))
    elif client_fallback is not None:
        clientes_sequenciais.append((1, client_fallback))
    else:
        raise ValueError("Nenhuma chave Gemini API configurada.")

    # 2. Monta cadeia de modelos conforme o task_tier + modelos vivos da conta como fallback final anti-503
    cadeia_tier = CADEIA_MODELOS_POR_TIER.get(task_tier, CADEIA_MODELOS_POR_TIER[TIER_CAMADA_2_FLASH])
    modelos_brutos: list[str] = []
    if modelo_override and modelo_override.strip():
        # Respeita a camada principal, incluindo modelo_override como fallback/preferência sem quebrar roteamento por tier
        if task_tier == TIER_CAMADA_2_FLASH:
            modelos_brutos = list(dict.fromkeys([modelo_override.strip()] + cadeia_tier))
        else:
            modelos_brutos = list(dict.fromkeys(cadeia_tier + [modelo_override.strip()]))
    else:
        modelos_brutos = list(cadeia_tier)

    agora = time.time()
    modelos_ativos = [m for m in modelos_brutos if m and m not in _MODELOS_404_CONHECIDOS][:3]
    if not modelos_ativos:
        modelos_ativos = list(cadeia_tier)[:3]

    # Se um modelo acabou de falhar em todas as chaves com 503/timeout, move-o para o fim por 180s
    # (NUNCA altera a ordem sequencial das chaves: sempre Chave 1 -> Chave 2 -> Chave 3...)
    modelos_saudaveis = [m for m in modelos_ativos if _MODELO_COOLDOWN_503.get(m, 0.0) <= agora]
    modelos_em_cooldown = [m for m in modelos_ativos if _MODELO_COOLDOWN_503.get(m, 0.0) > agora]
    modelos_tentativa = modelos_saudaveis + modelos_em_cooldown

    cfg_principal = _montar_config_geracao(
        system_instruction=system_instruction,
        temperature=temperature,
        response_mime_type=response_mime_type,
        zero_thinking=zero_thinking,
        config_base=config_base,
    )
    cfg_sem_thinking = (
        _montar_config_geracao(
            system_instruction=system_instruction,
            temperature=temperature,
            response_mime_type=response_mime_type,
            zero_thinking=False,
            config_base=None,
        )
        if (zero_thinking and config_base is None)
        else cfg_principal
    )

    ultimo_erro: Exception | None = None
    contents_exec = _injetar_preferencias_em_contents(contents, task_tier)

    # 3. Executa percorrendo até 3 modelos do tier e, para cada modelo, TODAS as chaves na ordem exata 1 -> 2 -> 3...
    for mod in modelos_tentativa:
        modelo_404 = False
        houve_503_ou_timeout = False
        cfg_atual = cfg_principal

        for idx_k, cli in clientes_sequenciais:
            try:
                resp = cli.models.generate_content(model=mod, contents=contents_exec, config=cfg_atual)
                _ULTIMO_MODELO_USADO = mod
                _ULTIMA_CHAVE_IDX = idx_k
                _MODELO_COOLDOWN_503.pop(mod, None)
                return resp
            except Exception as err:
                msg = str(err)
                # Retry imediato sem thinking_config se o modelo rejeitar thinking_budget=0 (400)
                if zero_thinking and cfg_atual is cfg_principal and any(x in msg.lower() for x in ("thinking", "budget", "invalid_argument", "400")):
                    try:
                        cfg_atual = cfg_sem_thinking
                        resp = cli.models.generate_content(model=mod, contents=contents_exec, config=cfg_atual)
                        _ULTIMO_MODELO_USADO = mod
                        _ULTIMA_CHAVE_IDX = idx_k
                        _MODELO_COOLDOWN_503.pop(mod, None)
                        return resp
                    except Exception as err2:
                        err = err2
                        msg = str(err2)

                ultimo_erro = err
                eh_404 = any(x in msg for x in ("404", "NOT_FOUND", "NotFound", "is not found", "no longer available", "does not exist"))
                eh_503 = any(x in msg for x in ("500", "502", "503", "504", "ServiceUnavailable", "UNAVAILABLE", "OVERLOADED", "DEADLINE_EXCEEDED", "timed out", "Timeout"))
                eh_rotacionavel = eh_503 or any(
                    x in msg
                    for x in (
                        "429",
                        "ResourceExhausted",
                        "RESOURCE_EXHAUSTED",
                        "QUOTA",
                        "401",
                        "403",
                        "API_KEY_INVALID",
                        "PERMISSION_DENIED",
                    )
                )

                if eh_404:
                    _MODELOS_404_CONHECIDOS.add(mod)
                    modelo_404 = True
                    break
                if eh_503:
                    houve_503_ou_timeout = True
                if eh_rotacionavel:
                    # Avança ESTRITAMENTE para a próxima chave da sequência (Chave 1 -> Chave 2 -> Chave 3...)
                    continue
                raise

        if modelo_404:
            continue
        if houve_503_ou_timeout:
            _MODELO_COOLDOWN_503[mod] = time.time() + 180.0

    if ultimo_erro:
        raise ultimo_erro
    return None


def _chamar_gemini(
    client,
    modelo: str,
    contents,
    config=None,
    api_key: str = "",
    task_tier: str = TIER_CAMADA_2_FLASH,
):
    """Wrapper retrocompatível que delega integralmente ao despachante central `executar_chamada_ia`."""
    return executar_chamada_ia(
        contents=contents,
        task_tier=task_tier,
        api_key=api_key,
        modelo_override=modelo,
        config_base=config,
        client_fallback=client,
    )


def testar_conexao_ia(api_key: str = "", modelo: str = MODELO_IA_PADRAO) -> tuple[bool, str]:
    """Camada 1 (Lite): ping ultrarrápido para medir latência real e confirmar qual modelo/chave respondeu."""
    chaves = obter_pool_chaves_gemini(api_key)
    if not chaves:
        return False, "Nenhuma chave Gemini API configurada."
    t0 = time.perf_counter()
    try:
        resp = executar_chamada_ia(
            contents="Responda apenas com a palavra: OK",
            task_tier=TIER_CAMADA_1_LITE,
            system_instruction=SYSTEM_PING_DIAGNOSTICO,
            temperature=0.1,
            zero_thinking=True,
            api_key=api_key,
            modelo_override=modelo,
        )
        dt = time.perf_counter() - t0
        mod_u, k_idx = obter_info_ultima_chamada()
        txt = (resp.text or "").strip()[:40] if resp else ""
        return True, f"Respondeu '{txt}' em {dt:.1f}s usando `{mod_u}` (Chave #{k_idx} de {len(chaves)})"
    except Exception as e:
        dt = time.perf_counter() - t0
        return False, f"Falhou após {dt:.1f}s: {e}"


# ========================
# PARSERS DE FLASHCARDS V5
# ========================
def _limpar_bloco_html_unico(s: str) -> str:
    r"""Compacta quebras de linha acidentais e converte eventual LaTeX vazado ($\le$, \ge, etc.) em Unicode limpo."""
    txt = (s or "").strip()
    _latex_map = [
        (r"\$\s*\\le(?:q)?\s*\$", "≤"),
        (r"\$\s*\\ge(?:q)?\s*\$", "≥"),
        (r"\$\s*\\rightarrow\s*\$", "→"),
        (r"\$\s*\\leftarrow\s*\$", "←"),
        (r"\$\s*\\pm\s*\$", "±"),
        (r"\$\s*\\times\s*\$", "×"),
        (r"\$\s*\\mu\s*\$", "μ"),
        (r"\$\s*\\alpha\s*\$", "α"),
        (r"\$\s*\\beta\s*\$", "β"),
        (r"\$\s*\\Delta\s*\$", "Δ"),
        (r"\$\s*\\neq\s*\$", "≠"),
        (r"\$\s*\\approx\s*\$", "≈"),
        (r"\\le(?:q)?\b", "≤"),
        (r"\\ge(?:q)?\b", "≥"),
        (r"\\rightarrow\b", "→"),
        (r"\\pm\b", "±"),
        (r"\\times\b", "×"),
        (r"\\neq\b", "≠"),
    ]
    for pat, rep in _latex_map:
        txt = re.sub(pat, rep, txt)
    return re.sub(r"\s*\r?\n\s*", " ", txt).strip()


def _parsear_card_unico_v5(texto: str, tag_padrao: str, origem: str) -> dict | None:
    """Parser blindado para 1 único card: 100% imune a quebras de linha internas no HTML."""
    bruto = (texto or "").strip()
    bruto = re.sub(r"^```[a-zA-Z]*\s*", "", bruto)
    bruto = re.sub(r"\s*```$", "", bruto)
    if "|||" not in bruto:
        return None
    bruto = bruto.replace("===CARD===", "").strip()
    partes = bruto.split("|||")
    if len(partes) < 2:
        return None
    frente = _limpar_bloco_html_unico(partes[0])
    frente = re.sub(r"^(?:card\s*\d+\s*[:\-]\s*|\d+\.\s+)(?=<)", "", frente, flags=re.IGNORECASE).strip()
    verso = _limpar_bloco_html_unico(partes[1])
    frente = re.sub(r"(?is)<\s*(script|iframe|object|embed)[^>]*>.*?<\s*/\s*\1\s*>", "", frente)
    verso = re.sub(r"(?is)<\s*(script|iframe|object|embed)[^>]*>.*?<\s*/\s*\1\s*>", "", verso)
    frente = re.sub(r'(?i)\son\w+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', "", frente)
    verso = re.sub(r'(?i)\son\w+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', "", verso)
    if not frente or not verso:
        return None
    tags_raw = _limpar_bloco_html_unico(partes[2]) if len(partes) >= 3 else tag_padrao
    tags = [t.strip("#").strip() for t in re.split(r"[\s,]+", tags_raw) if t.strip() and "<" not in t and ">" not in t]
    if not tags:
        tags = [tag_padrao]
    return {
        "frente": frente,
        "verso": verso,
        "tags": tags,
        "origem": origem,
    }


def _parsear_cards_v5(texto: str, tag_padrao: str, origem: str) -> list[dict]:
    """Extrai múltiplos cards no formato FRENTE ||| VERSO ||| TAGS suportando separador ===CARD=== ou 1 por linha."""
    bruto = (texto or "").strip()
    bruto = re.sub(r"^```[a-zA-Z]*\s*", "", bruto)
    bruto = re.sub(r"\s*```$", "", bruto)

    if "===CARD===" in bruto:
        blocos = [b.strip() for b in bruto.split("===CARD===") if "|||" in b]
        cards = []
        for b in blocos:
            c = _parsear_card_unico_v5(b, tag_padrao, origem)
            if c:
                cards.append(c)
        if cards:
            return cards

    cards = []
    for linha in bruto.splitlines():
        linha = linha.strip()
        if "|||" not in linha:
            continue
        c = _parsear_card_unico_v5(linha, tag_padrao, origem)
        if c:
            cards.append(c)

    if not cards and "|||" in bruto:
        c = _parsear_card_unico_v5(bruto, tag_padrao, origem)
        if c:
            cards.append(c)
    return cards


# ========================
# CAMADA 2 (FLASH): GERAÇÃO, REFINAMENTO, OTIMIZAÇÃO E RAIO-X DE FLASHCARDS + QUESTÕES
# ========================
def gerar_card_unico_sequencial_ia(
    api_key: str,
    conteudo: str,
    area: str,
    indice_atual: int,
    total_solicitado: int,
    subtema: str = "",
    foco_frente: str = "Automático (Inteligente)",
    profundidade: str = "Estratégico Completo (Resposta + Pegadinha + Tabela Comparativa Macro)",
    cards_existentes: list[dict] | None = None,
    cards_ja_gerados_lote: list[dict] | None = None,
    anexos: list[tuple[str, bytes]] | None = None,
    modelo: str = MODELO_IA_PADRAO,
) -> dict | None:
    """Camada 2 (Flash, thinking_budget=0, temp=0.2): gera 1 flashcard V5 com system_instruction estático em cache."""
    bloco_evitar = []
    for c in (cards_existentes or [])[:10]:
        bloco_evitar.append(f"- [Já no Anki] {texto_plano_card(c.get('frente', ''))[:140]}")
    for i_g, c in enumerate(cards_ja_gerados_lote or [], 1):
        bloco_evitar.append(f"- [Já gerado neste lote #{i_g}] {texto_plano_card(c.get('frente', ''))[:140]}")

    contexto_duplicatas = (
        "\nNÃO REPITA NENHUMA DAS PERGUNTAS ABAIXO (crie um ângulo novo e complementar):\n" + "\n".join(bloco_evitar) + "\n"
        if bloco_evitar
        else ""
    )

    instrucao_prof = (
        "Modo Completo Dinâmico: Resposta Principal Azul + escolha criativa dos melhores blocos p/ este tema (Pegadinha, Fluxograma, Conduta em Etapas ou Tabela Comparativa SOMENTE se houver classificação/diferencial real) + Rodapé."
        if "Completo" in profundidade
        else "Modo Enxuto Alta Velocidade: Resposta Principal Azul + 1 bloco curto de Pegadinha ou Mecanismo + Rodapé (sem tabela desnecessária)."
    )

    prompt = f"""Crie EXATAMENTE 1 flashcard V5 (Card {indice_atual} de {total_solicitado}).
ESPECIALIDADE / SUBTEMA: {area} / {subtema or 'Identificar pelo conteúdo'}
FOCO DA FRENTE: {foco_frente}
PROFUNDIDADE: {instrucao_prof}
{contexto_duplicatas}
Retorne APENAS ESTE 1 CARD no formato: FRENTE_HTML ||| VERSO_HTML ||| TAGS_SEPARADAS_POR_ESPACO

MATERIAL-BASE DO ALUNO:
{conteudo}"""

    contents: list[Any] = [prompt]
    for nome, dados_bin in anexos or []:
        ext = Path(nome).suffix.lower()
        mime = {
            ".pdf": "application/pdf",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }.get(ext)
        if mime:
            contents.append(types.Part.from_bytes(data=dados_bin, mime_type=mime))

    tag_pad = area.replace(" ", "_")
    for tentativa in range(2):
        resp = executar_chamada_ia(
            contents=contents,
            task_tier=TIER_CAMADA_2_FLASH,
            system_instruction=PROMPT_SISTEMA_FLASHCARD_V5,
            temperature=0.25,
            zero_thinking=True,
            api_key=api_key,
            modelo_override=modelo,
        )
        card = _parsear_card_unico_v5(resp.text if resp else "", tag_pad, "IA V5 Estratégico")
        if card:
            return card
        if tentativa == 0:
            contents = [prompt + "\nATENÇÃO: responda EXATAMENTE no formato FRENTE_HTML ||| VERSO_HTML ||| TAGS."]
    return None


def gerar_flashcards_ia(
    api_key: str,
    conteudo: str,
    area: str,
    subtema: str = "",
    quantidade: int = 6,
    foco_frente: str = "Automático (Inteligente)",
    profundidade: str = "Estratégico Completo (Resposta + Pegadinha + Tabela Comparativa Macro)",
    cards_existentes: list[dict] | None = None,
    anexos: list[tuple[str, bytes]] | None = None,
    modelo: str = MODELO_IA_PADRAO,
) -> list[dict]:
    """Gera exatamente `quantidade` flashcards HTML V5 sequencialmente."""
    gerados: list[dict] = []
    for idx in range(1, max(1, int(quantidade)) + 1):
        c = gerar_card_unico_sequencial_ia(
            api_key=api_key,
            conteudo=conteudo,
            area=area,
            indice_atual=idx,
            total_solicitado=quantidade,
            subtema=subtema,
            foco_frente=foco_frente,
            profundidade=profundidade,
            cards_existentes=cards_existentes,
            cards_ja_gerados_lote=gerados,
            anexos=anexos,
            modelo=modelo,
        )
        if c:
            gerados.append(c)
    return gerados


def refinar_card_individual_ia(
    api_key: str,
    frente: str,
    verso: str,
    instrucao: str,
    modelo: str = MODELO_IA_PADRAO,
) -> tuple[str, str]:
    """Camada 2 (Flash, thinking_budget=0, temp=0.15): refinamento cirúrgico mantendo padrão HTML V5."""
    prompt = f"""Aplique a melhoria solicitada abaixo mantendo o padrão HTML V5 dinâmico e criativo (ZERO Cloze, ZERO LaTeX, sem forçar tabela desnecessária), no formato:
NOVA_FRENTE_HTML ||| NOVO_VERSO_HTML ||| TAGS

INSTRUÇÃO DO ALUNO: {instrucao}
FRENTE ATUAL: {frente}
VERSO ATUAL: {verso}"""
    resp = executar_chamada_ia(
        contents=prompt,
        task_tier=TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_FLASHCARD_V5,
        temperature=0.15,
        zero_thinking=True,
        api_key=api_key,
        modelo_override=modelo,
    )
    card = _parsear_card_unico_v5(resp.text if resp else "", "Refinado", "IA Refinado")
    if card:
        return card["frente"], card["verso"]
    return frente, verso


def otimizar_card_unico_ia(
    api_key: str,
    card_original: dict,
    modo: str = "Automático (Enriquecer rasos / Compactar longos)",
    foco_extra: str = "",
    modelo: str = MODELO_IA_PADRAO,
) -> dict | None:
    """Camada 2 (Flash, thinking_budget=0, temp=0.2): recicla 1 card preservando tabela macro (até 3.000 chars)."""
    frente_plana = texto_plano_card(card_original.get("frente", ""))
    verso_plano = texto_plano_card(card_original.get("verso", ""))
    tem_tabela_orig = "<table" in (card_original.get("verso", "") or "").lower()

    if "Cloze" in modo:
        instrucao_modo = "MODO CONVERSÃO CLOZE → BÁSICO V5: Converta o Cloze em pergunta clínica ativa na Frente e Verso V5 limpo e dinâmico (escolha o melhor formato visual para o tema)."
    elif "Compactar" in modo:
        instrucao_modo = "MODO COMPACTAÇÃO ESTRATÉGICA: Elimine textão preservando 100% da precisão clínica em Resposta Azul + 1 bloco objetivo (Pegadinha, Mecanismo ou Conduta; use tabela SOMENTE se o original já tiver classificação/comparação)."
    elif "Enriquecer" in modo and "Compactar" not in modo:
        instrucao_modo = "MODO ENRIQUECIMENTO ESTRATÉGICO: Enriqueça o verso raso com Resposta Azul + Mecanismo/Fluxograma ou Pegadinha de Banca (use tabela apenas se o tema for classificação ou diagnóstico diferencial)."
    else:
        instrucao_modo = "MODO AUTOMÁTICO DINÂMICO: Deixe o card limpo, memorável e bem estruturado com Resposta Azul + o bloco complementar que melhor combina com o tema (Fluxograma, Conduta em Etapas, Pegadinha ou Tabela SOMENTE quando houver classificação/comparação real)."

    deck_orig = str(card_original.get("deck") or card_original.get("origem") or "").strip()
    tags_orig = ", ".join(card_original.get("tags") or []) if isinstance(card_original.get("tags"), list) else ""
    nota_tabela = (
        "\n⚠️ O card original JÁ POSSUI tabela comparativa: preserve os cenários irmãos em HTML rgba limpo.\n"
        if tem_tabela_orig
        else ""
    )

    prompt = f"""{instrucao_modo}{nota_tabela}
{f'INSTRUÇÃO EXTRA DO ALUNO: {foco_extra}' if foco_extra.strip() else ''}
{f'BARALHO / ÁREA DO CARD: {deck_orig}' if deck_orig else ''}
{f'TAGS DO CARD: {tags_orig}' if tags_orig else ''}

REGRAS CRÍTICAS DESTA RECICLAGEM:
1. Preserve 100% dos critérios numéricos, doses, fármacos, classificações e referências citadas (`Ref:`, diretriz, manual) do card original.
2. NÃO invente referências falsas, NÃO use LaTeX (`$\\le$`) — use Unicode puro (`≤`, `≥`, `→`) — e NÃO generalize a resposta.
3. NÃO force tabela comparativa se o card for um conceito direto ou valor de corte isolado; escolha o layout mais criativo, limpo e didático (Fluxograma, Escada de Conduta, Pegadinha ou Tabela apenas para classificações/diferenciais).

CARD ORIGINAL A OTIMIZAR:
- FRENTE ({len(frente_plana)} chars): {frente_plana[:900]}
- VERSO COMPLETO ({len(verso_plano)} chars): {verso_plano[:3000]}

Retorne APENAS ESTE 1 CARD no formato: FRENTE_HTML ||| VERSO_HTML ||| TAGS_SEPARADAS_POR_ESPACO"""

    gc = None
    for tentativa in range(2):
        resp = executar_chamada_ia(
            contents=prompt if tentativa == 0 else prompt + "\nATENÇÃO: responda exclusivamente no formato FRENTE_HTML ||| VERSO_HTML ||| TAGS.",
            task_tier=TIER_CAMADA_2_FLASH,
            system_instruction=PROMPT_SISTEMA_FLASHCARD_V5,
            temperature=0.1,
            zero_thinking=True,
            api_key=api_key,
            modelo_override=modelo,
        )
        gc = _parsear_card_unico_v5(resp.text if resp else "", "Otimizado_V5", "Otimizador V5 IA")
        if gc:
            break

    if not gc:
        return None

    gc["_orig_frente"] = card_original.get("frente", "")
    gc["_orig_verso"] = card_original.get("verso", "")
    gc["_orig_frente_plana"] = frente_plana
    if card_original.get("note_id"):
        gc["note_id"] = card_original["note_id"]
    if card_original.get("tags"):
        orig_tags = card_original["tags"] if isinstance(card_original["tags"], list) else []
        gc["tags"] = list(dict.fromkeys(orig_tags + gc.get("tags", [])))
    return gc


def otimizar_ou_enriquecer_cards_ia(
    api_key: str,
    cards_candidatos: list[dict],
    modo: str = "Automático (Enriquecer rasos / Compactar longos)",
    foco_extra: str = "",
    modelo: str = MODELO_IA_PADRAO,
) -> list[dict]:
    """Otimiza/enriquece TODOS os cards candidatos sequencialmente (1 por chamada)."""
    gerados: list[dict] = []
    for orig in cards_candidatos[:8]:
        gc = otimizar_card_unico_ia(
            api_key=api_key,
            card_original=orig,
            modo=modo,
            foco_extra=foco_extra,
            modelo=modelo,
        )
        if gc:
            gerados.append(gc)
    return gerados


def enriquecer_cards_existentes_ia(
    api_key: str,
    cards_candidatos: list[dict],
    foco_extra: str = "",
    modelo: str = MODELO_IA_PADRAO,
) -> list[dict]:
    """Alias retrocompatível para otimizar_ou_enriquecer_cards_ia."""
    return otimizar_ou_enriquecer_cards_ia(
        api_key=api_key,
        cards_candidatos=cards_candidatos,
        modo="Automático (Enriquecer rasos / Compactar longos)",
        foco_extra=foco_extra,
        modelo=modelo,
    )


def analisar_lacunas_tema_ia(
    api_key: str,
    tema: str,
    banca: str,
    cards_tema: list[dict],
    modelo: str = MODELO_IA_PADRAO,
) -> tuple[str, list[dict]]:
    """Camada 2 (Flash, thinking_budget=0, temp=0.2): Raio-X estruturado de lacunas + 5 cards V5."""
    resumo_cards = "\n".join(
        f"- {texto_plano_card(c.get('frente', ''))[:140]} => {texto_plano_card(c.get('verso', ''))[:100]}"
        for c in cards_tema[:35]
    ) or "(Nenhum card encontrado sobre esse tema no acervo atual.)"

    prompt = f"""Tema analisado: {tema} | Banca alvo: {banca}
Cards que o aluno JÁ POSSUI sobre este tema ({len(cards_tema)}):
{resumo_cards}

Entregue DUAS partes separadas EXATAMENTE pela linha `===CARDS_V5===`:

PARTE 1 (Markdown objetivo e cirúrgico):
- **✅ Cobertura Atual**: O que o baralho já domina bem.
- **🚨 Lacunas Críticas de Prova ({banca})**: Condutas, classificações, escores, diferenciais ou atualizações que FALTAM.
- **🗺️ Mapa Mental do Tema**: Esqueleto em 4–6 tópicos de tudo que cai sobre {tema}.

===CARDS_V5===

PARTE 2 (EXATAMENTE 5 flashcards HTML V5 cobrindo APENAS as lacunas críticas acima, separados por `===CARD===`, cada um no formato FRENTE_HTML ||| VERSO_HTML ||| TAGS):"""

    resp = executar_chamada_ia(
        contents=prompt,
        task_tier=TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_FLASHCARD_V5,
        temperature=0.2,
        zero_thinking=True,
        api_key=api_key,
        modelo_override=modelo,
    )
    texto = (resp.text or "").strip() if resp else ""
    if "===CARDS_V5===" in texto:
        analise, bloco_cards = texto.split("===CARDS_V5===", 1)
    else:
        analise, bloco_cards = texto, texto

    novos_cards = _parsear_cards_v5(bloco_cards, f"{tema.replace(' ', '_')} Lacuna_IA", f"Lacuna IA ({tema})")
    return analise.strip(), novos_cards


def gerar_questao_clinica_ia(
    api_key: str,
    cards_base: list[dict],
    banca: str = "USP / ENARE",
    modelo: str = MODELO_IA_PADRAO,
) -> dict:
    """Camada 2 (Flash, thinking_budget=0, temp=0.2): elabora questão clínica inédita JSON com system_instruction estático."""
    amostra = "\n".join(
        f"- Frente: {texto_plano_card(c.get('frente', ''))[:200]} | Verso: {texto_plano_card(c.get('verso', ''))[:200]}"
        for c in cards_base[:5]
    )
    prompt = f"""Banca foco: {banca}
CONCEITOS DO BARALHO DO ALUNO:
{amostra}

Crie UMA questão inédita seguindo estritamente o schema JSON das instruções do sistema."""

    resp = executar_chamada_ia(
        contents=prompt,
        task_tier=TIER_CAMADA_2_FLASH,
        system_instruction=SYSTEM_QUESTAO_CLINICA_RESIDENCIA,
        temperature=0.35,
        response_mime_type="application/json",
        zero_thinking=True,
        api_key=api_key,
        modelo_override=modelo,
    )
    try:
        return json.loads((resp.text or "{}") if resp else "{}")
    except Exception:
        return {}


# ========================
# CAMADA 3 (HYDROGEN / PRO COM FALLBACK FLASH): RACIOCÍNIO CLÍNICO PROFUNDO & TUTOR RAG
# ========================
def explicar_card_ia(
    api_key: str,
    frente: str,
    verso: str,
    modelo: str = MODELO_IA_PADRAO,
) -> str:
    """Camada 3 (Pro/Hydrogen, temp=0.35): raciocínio clínico profundo, fisiopatologia e conexão macro."""
    frente_limpa = texto_plano_card(frente)
    verso_limpo = texto_plano_card(verso)
    prompt = f"""MODO: Explicação de Flashcard.
Analise o flashcard abaixo de forma clara, didática e objetiva entregando: (1) 🎯 Raciocínio Clínico & Fisiopatologia, (2) 🚨 Pegadinha Clássica de Banca e (3) 💡 Conduta Prática / Dica de Memorização (use tabela comparativa APENAS se o tema envolver classificação ou diagnóstico diferencial).

FRENTE: {frente_limpa}
VERSO: {verso_limpo}"""

    resp = executar_chamada_ia(
        contents=prompt,
        task_tier=TIER_CAMADA_3_PRO,
        system_instruction=SYSTEM_PRECEPTOR_CLINICO_PROFUNDO,
        temperature=0.35,
        zero_thinking=False,
        api_key=api_key,
        modelo_override=modelo,
    )
    return (resp.text or "").strip() if resp else ""


def chat_preceptor_acervo_ia(
    api_key: str,
    pergunta: str,
    cards_relacionados: list[dict],
    historico: list[dict],
    modelo: str = MODELO_IA_PADRAO,
    contexto_extra: str = "",
) -> str:
    """
    Camada 3 (Pro/Hydrogen, temp=0.4): Chat Preceptor RAG completo (Anki + Notion + Apostilas + Erros + Notas)
    com janela deslizante estrita das últimas 6 mensagens e system_instruction 100% estático.
    """
    contexto_cards = "\n".join(
        f"[Card {i+1}] Frente: {texto_plano_card(c.get('frente', ''))[:200]} | Verso: {texto_plano_card(c.get('verso', ''))[:220]}"
        for i, c in enumerate(cards_relacionados[:15])
    ) or "(Nenhum card diretamente relacionado encontrado no acervo.)"

    # Janela deslizante estrita: apenas as últimas 6 mensagens (3 pares recentes de pergunta e resposta)
    janela_6 = (historico or [])[-6:]
    hist_txt = "\n".join(
        f"{'Aluno' if m.get('role') == 'user' else 'Preceptor'}: {str(m.get('content', ''))[:500]}"
        for m in janela_6
    )

    bloco_extra = f"\nMATERIAIS PESSOAIS DO ALUNO (NOTION, APOSTILAS, ERROS & NOTAS):\n{contexto_extra[:14000]}\n" if contexto_extra.strip() else ""

    prompt = f"""MODO: Tutor Interativo (RAG Completo sobre Acervo Pessoal do Aluno).

CARDS DO ACERVO ANKI RELACIONADOS:
{contexto_cards}
{bloco_extra}
HISTÓRICO RECENTE (ÚLTIMAS 6 MENSAGENS):
{hist_txt or '(Início da conversa)'}

PERGUNTA ATUAL DO ALUNO:
{pergunta}"""

    resp = executar_chamada_ia(
        contents=prompt,
        task_tier=TIER_CAMADA_3_PRO,
        system_instruction=SYSTEM_PRECEPTOR_CLINICO_PROFUNDO,
        temperature=0.4,
        zero_thinking=False,
        api_key=api_key,
        modelo_override=modelo,
    )
    return (resp.text or "").strip() if resp else ""
