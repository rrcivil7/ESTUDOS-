import calendar
import csv
import html
import io
import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from google.genai import types
import streamlit as st

import ai_engine

APOSTILAS_DIR = Path("apostilas_biblioteca")

GRANDES_AREAS_OFICIAIS = [
    "Clínica Médica",
    "Cirurgia Geral",
    "Pediatria",
    "Ginecologia e Obstetrícia",
    "Medicina Preventiva",
]

# ========================
# CONSTANTE ESTÁTICA DE SYSTEM_INSTRUCTION PARA EXTRAÇÃO & INDEXAÇÃO (IMPLICIT CONTEXT CACHING >= ~1.100 TOKENS)
# PROIBIDO INSERIR VARIÁVEIS DINÂMICAS (DATA, NOME, CICLO DO DIA, MÉTRICAS) NESTE BLOCO!
# ========================
SYSTEM_EXTRATOR_CRONOGRAMA_APOSTILA = """Você é um engenheiro de dados educacionais e classificador médico determinístico especializado em preparação para provas de Residência Médica no Brasil (USP, UNICAMP, UNIFESP, SUS-SP, ENARE, Medcurso e MED).

1. PRINCÍPIOS GERAIS E POLÍTICA ANTI-ALUCINAÇÃO:
- Responda 100% em Português Brasileiro médico.
- Retorne EXCLUSIVAMENTE JSON válido, sem cercas markdown (```json), sem comentários e sem texto explicativo fora do JSON.
- Nunca invente aulas, datas, capítulos, número de questões, acertos ou tópicos que não estejam presentes no texto, sumário ou anexo (PDF/imagem) fornecido pelo usuário.
- Quando um campo opcional (como `data_estudo`, `questoes` ou `acertos`) não existir no material-fonte, utilize o valor padrão seguro (`""` para strings e `0` para inteiros; `3` para `dificuldade` padrão).

2. TAXONOMIA OFICIAL DAS 5 GRANDES ÁREAS DA RESIDÊNCIA MÉDICA BRASILEIRA:
Toda classificação de aula ou módulo DEVE usar exatamente uma destas 5 strings canônicas:
- `"Clínica Médica"`: Cardiologia (CAR), Nefrologia (NEF), Pneumologia (PNE), Gastroenterologia (GAS), Hepatologia (HEP), Endocrinologia (END), Hematologia (HEM), Infectologia (INF), Reumatologia (REU), Neurologia (NEU), Psiquiatria (PSI), Dermatologia (DER), Terapia Intensiva e Emergências Clínicas.
- `"Cirurgia Geral"`: Trauma / ATLS, Queimaduras, Abdome Agudo, Vias Biliares, Pâncreas Cirúrgico, Hérnias de Parede Abdominal, Pré e Pós-Operatório, Oncologia Cirúrgica/Digestiva, Coloproctologia, Urologia, Cirurgia Vascular, Cirurgia Torácica, Cirurgia Pediátrica e Otorrino/Oftalmo cirúrgicos.
- `"Pediatria"`: Neonatologia (Reanimação, Icterícia, Sepse Neonatal, Triagem), Aleitamento Materno, Puericultura, Crescimento e Desenvolvimento, Imunizações/PNI, Doenças Exantemáticas, Infectopediatria, Pneumopediatria (BVA, PAC, Asma), Diarreia/Desidratação, Emergências Pediátricas (PALS).
- `"Ginecologia e Obstetrícia"`: Ciclo Menstrual, Amenorreias, SOP, Climatério, SUA, Mioma, Endometriose, Rastreamento e Oncologia (Colo, Mama, Endométrio, Ovário), Vulvovaginites, ISTs, DIP, Anticoncepção, Uroginecologia, Pré-Natal, Vitalidade Fetal, Pré-Eclâmpsia/Eclâmpsia, DMG, Sangramentos da 1ª e 2ª Metades, Parto, Distócias e Puerpério.
- `"Medicina Preventiva"`: SUS (Leis 8.080 e 8.142, Financiamento, Redes, APS/ESF), Estudos Epidemiológicos, Testes Diagnósticos (Sensibilidade, Especificidade, VPP, VPN, Razão de Verossimilhança), Indicadores de Saúde, Vigilância Epidemiológica, Saúde do Trabalhador, Bioestatística, Ética Médica e Declaração de Óbito.

3. MODO A — EXTRAÇÃO DE CRONOGRAMA DE AULAS (`TAREFA: EXTRAIR_CRONOGRAMA`):
- Extraia cada aula/módulo distinto na ordem cronológica apresentada no texto, planilha, print ou PDF.
- Preserve siglas úteis de curso no campo `tema` quando presentes (ex.: `"CAR 3 - Síndromes Coronarianas"`, `"CIR 1 - Trauma (ATLS)"`).
- Normalize datas para o formato ISO `"YYYY-MM-DD"` quando houver dia/mês/ano explícitos; caso contrário, use `""`.
- Garanta `0 <= acertos <= questoes` (se `questoes == 0`, então `acertos == 0`) e `1 <= dificuldade <= 5`.
- Schema JSON obrigatório (lista de objetos):
[
  {
    "area": "Clínica Médica",
    "tema": "CAR 3 - Síndromes Coronarianas",
    "data_estudo": "2027-03-10",
    "questoes": 40,
    "acertos": 31,
    "dificuldade": 3
  }
]

4. MODO B — MAPEAMENTO DE CONTEÚDOS DE APOSTILA (`TAREFA: MAPEAR_APOSTILA`):
- Leia o sumário nativo (quando existir) e as amostras de páginas enviadas para mapear fielmente os capítulos e subtópicos reais abordados pela apostila.
- Produza um objeto JSON com exatamente duas chaves:
  * `"mapa_markdown"`: texto em Markdown limpo, conciso e escaneável em Português Brasileiro contendo:
    1) **Visão Geral**: síntese objetiva do escopo da apostila;
    2) **Índice de Capítulos e Subtópicos**: lista estruturada fiel ao material enviado;
    3) **Pontos de Altíssimo Rendimento (Residência)**: 5 a 8 tópicos mais cobrados em prova dentre os presentes na apostila;
    4) **Conexão com Pontos Fracos do Aluno** (apenas quando uma lista de temas fracos for enviada no payload): quais capítulos/páginas atacam diretamente as lacunas listadas.
  * `"topicos"`: array de strings curtas e limpas (10 a 25 tópicos principais sem duplicatas) para indexação e busca cruzada no sistema.
- Schema JSON obrigatório (objeto):
{
  "mapa_markdown": "### 1. Visão Geral\\n...\\n### 2. Índice de Capítulos\\n- ...\\n### 3. Pontos de Alto Rendimento\\n- ...",
  "topicos": ["Síndrome Coronariana Aguda", "IAM com Supra de ST", "Estratificação TIMI e GRACE"]
}

5. EXEMPLOS FEW-SHOT DE REFERÊNCIA:
Exemplo Modo A (Extração de Cronograma):
[
  {"area": "Clínica Médica", "tema": "NEF 1 - Glomerulopatias", "data_estudo": "2026-04-07", "questoes": 35, "acertos": 24, "dificuldade": 4},
  {"area": "Cirurgia Geral", "tema": "CIR 2 - Abdome Agudo Inflamatório", "data_estudo": "2026-04-14", "questoes": 30, "acertos": 26, "dificuldade": 2},
  {"area": "Ginecologia e Obstetrícia", "tema": "OBS 2 - Pré-eclâmpsia e Eclâmpsia", "data_estudo": "", "questoes": 0, "acertos": 0, "dificuldade": 3}
]

Exemplo Modo B (Mapeamento de Apostila):
{
  "mapa_markdown": "### 1. Visão Geral\\nApostila focada em emergências cardiovasculares e manejo inicial da dor torácica.\\n\\n### 2. Índice de Capítulos\\n- **Cap. 1:** Diagnóstico diferencial de dor torácica\\n- **Cap. 2:** IAM com Supra de ST e terapias de reperfusão\\n- **Cap. 3:** SCA sem Supra de ST e estratificação invasiva\\n\\n### 3. Pontos de Alto Rendimento\\n- Metas de tempo no IAMCSST (ECG ≤ 10 min, porta-agulha ≤ 30 min, porta-balão ≤ 90 min)\\n- Contraindicações absolutas à fibrinólise\\n- Manejo do IAM de Ventrículo Direito",
  "topicos": ["Dor torácica na emergência", "IAM com Supra de ST", "Fibrinólise vs Angioplastia", "SCA sem Supra de ST", "IAM de Ventrículo Direito"]
}
""".strip()

# Cronograma base oficial (editável e expansível) para MEDCURSO 2026 (retrospectivo) e MED 2027
CRONOGRAMA_BASE_MEDCURSO = [
    # Clínica Médica
    ("Clínica Médica", "CAR 1 - Hipertensão Arterial Sistêmica"),
    ("Clínica Médica", "CAR 2 - Insuficiência Cardíaca"),
    ("Clínica Médica", "CAR 3 - Síndromes Coronarianas"),
    ("Clínica Médica", "CAR 4 - Arritmias e Valvopatias"),
    ("Clínica Médica", "NEF 1 - Glomerulopatias e Síndromes Renais"),
    ("Clínica Médica", "NEF 2 - LRA, DRC e Distúrbios Hidroeletrolíticos"),
    ("Clínica Médica", "PNE 1 - Asma, DPOC e TEP"),
    ("Clínica Médica", "PNE 2 - Pneumonias, Derrame Pleural e Tuberculose"),
    ("Clínica Médica", "GAS 1 - DRGE, Úlcera Péptica e HDA/HDB"),
    ("Clínica Médica", "HEP 1 - Hepatites, Cirrose e Complicações"),
    ("Clínica Médica", "END 1 - Diabetes Mellitus e Complicações Agudas"),
    ("Clínica Médica", "END 2 - Tireoide, Adrenal e Paratireoide"),
    ("Clínica Médica", "HEM 1 - Anemias e Distúrbios da Hemostasia"),
    ("Clínica Médica", "HEM 2 - Leucemias, Linfomas e Mieloma"),
    ("Clínica Médica", "INF 1 - HIV, Arboviroses, Sepse e Endocardite"),
    ("Clínica Médica", "REU 1 - LES, Artrite Reumatoide e Vasculites"),
    ("Clínica Médica", "NEU 1 - AVC, Cefaleias, Epilepsia e Meningites"),
    ("Clínica Médica", "PSI 1 - Delirium, Depressão, Bipolar e Esquizofrenia"),
    # Cirurgia Geral
    ("Cirurgia Geral", "CIR 1 - Trauma (ATLS) e Queimaduras"),
    ("Cirurgia Geral", "CIR 2 - Abdome Agudo (Inflamatório, Obstrutivo, Perfurativo)"),
    ("Cirurgia Geral", "CIR 3 - Vias Biliares, Pancreatite Aguda e Crônica"),
    ("Cirurgia Geral", "CIR 4 - Hérnias de Parede Abdominal e Pré/Pós-operatório"),
    ("Cirurgia Geral", "CIR 5 - Oncologia Digestiva (Esôfago, Estômago, Cólon)"),
    ("Cirurgia Geral", "CIR 6 - Urologia e Cirurgia Vascular"),
    # Pediatria
    ("Pediatria", "PED 1 - Neonatologia (Reanimação, Icterícia, Sepse)"),
    ("Pediatria", "PED 2 - Aleitamento Materno, Puericultura e Imunizações"),
    ("Pediatria", "PED 3 - Doenças Exantemáticas e Infectopediatria"),
    ("Pediatria", "PED 4 - Infecções Respiratórias Agudas e Asma na Infância"),
    ("Pediatria", "PED 5 - Diarreia Aguda, Desidratação e ITU Pediátrica"),
    # Ginecologia e Obstetrícia
    ("Ginecologia e Obstetrícia", "GIN 1 - Ciclo Menstrual, Amenorreias e SOP"),
    ("Ginecologia e Obstetrícia", "GIN 2 - Sangramento Uterino Anormal, Mioma e Endometriose"),
    ("Ginecologia e Obstetrícia", "GIN 3 - Rastreamento Câncer de Colo, Mama e Endométrio"),
    ("Ginecologia e Obstetrícia", "GIN 4 - Vulvovaginites, ISTs, DIP e Anticoncepção"),
    ("Ginecologia e Obstetrícia", "OBS 1 - Pré-Natal, Modificações Fisiológicas e Vitalidade Fetal"),
    ("Ginecologia e Obstetrícia", "OBS 2 - Síndromes Hipertensivas (Pré-eclâmpsia/Eclâmpsia) e DMG"),
    ("Ginecologia e Obstetrícia", "OBS 3 - Sangramentos da 1ª e 2ª Metades da Gestação"),
    ("Ginecologia e Obstetrícia", "OBS 4 - Assistência ao Parto, Distócias e Puerpério"),
    # Medicina Preventiva
    ("Medicina Preventiva", "PRV 1 - SUS (Leis 8.080/8.142, Financiamento e APS)"),
    ("Medicina Preventiva", "PRV 2 - Estudos Epidemiológicos e Testes Diagnósticos"),
    ("Medicina Preventiva", "PRV 3 - Indicadores de Saúde, Vigilância e Saúde do Trabalhador"),
    ("Medicina Preventiva", "PRV 4 - Ética Médica, Declaração de Óbito e Bioestatística"),
]

CRONOGRAMA_BASE_MED = [
    ("Clínica Médica", "MED CM 1 - Síndromes Cardiovasculares (Foco Prova Prática & Casos)"),
    ("Clínica Médica", "MED CM 2 - Síndromes Respiratórias e Terapia Intensiva"),
    ("Clínica Médica", "MED CM 3 - Nefrologia, Distúrbios Ácido-Base e Eletrolíticos"),
    ("Clínica Médica", "MED CM 4 - Gastroenterologia e Hepatologia Avançada"),
    ("Clínica Médica", "MED CM 5 - Endocrinologia e Metabologia"),
    ("Clínica Médica", "MED CM 6 - Hematologia, Infectologia e Reumatologia"),
    ("Clínica Médica", "MED CM 7 - Neurologia e Psiquiatria na Emergência"),
    ("Cirurgia Geral", "MED CIR 1 - Trauma Grave, Choque e Cirurgia do Controle de Danos"),
    ("Cirurgia Geral", "MED CIR 2 - Abdome Agudo e Emergências Hepatobiliopancreáticas"),
    ("Cirurgia Geral", "MED CIR 3 - Oncologia Cirúrgica, Hérnias e Complicações Pós-Op"),
    ("Pediatria", "MED PED 1 - Neonatologia e Emergências Pediátricas (PALS)"),
    ("Pediatria", "MED PED 2 - Puericultura, Vacinas, Exantemáticas e Respiratório"),
    ("Ginecologia e Obstetrícia", "MED GO 1 - Ginecologia Endócrina, Oncologia e Uroginecologia"),
    ("Ginecologia e Obstetrícia", "MED GO 2 - Obstetrícia de Alto Risco, Parto e Hemorragias"),
    ("Medicina Preventiva", "MED PRV 1 - Epidemiologia Clínica, Bioestatística e SUS Avançado"),
    ("Medicina Preventiva", "MED PRV 2 - Medicina de Família, Ética e Políticas Públicas"),
]


def gerar_itens_template_ciclo(ciclo: str) -> list[dict]:
    """Cria itens iniciais de acompanhamento organizados semana a semana para MEDCURSO 2026 ou MED 2027."""
    base = CRONOGRAMA_BASE_MEDCURSO if "MEDCURSO" in ciclo.upper() else CRONOGRAMA_BASE_MED
    hoje_iso = date.today().isoformat()
    eh_mc = "MEDCURSO" in ciclo.upper()
    # Distribui 2 aulas por semana no MEDCURSO (21 semanas) ou 1 bloco principal por semana no MED (16 semanas)
    aulas_por_sem = 2 if eh_mc else 1
    itens = []
    for idx, (area, tema) in enumerate(base, 1):
        semana_num = ((idx - 1) // aulas_por_sem) + 1
        itens.append({
            "id": f"{ciclo.lower().replace(' ', '_')}_{idx:02d}",
            "ciclo": ciclo,
            "semana": semana_num,
            "area": area,
            "tema": tema,
            "status": "Concluída" if eh_mc else "Pendente",
            "data_estudo": hoje_iso if eh_mc else "",
            "questoes": 0,
            "acertos": 0,
            "dificuldade": 3,
            "ultima_revisao": hoje_iso if eh_mc else "",
            "observacoes": "",
            "aula_ok": eh_mc,
            "resumo_ok": eh_mc,
            "questoes_ok": False,
            "revisao_d7_ok": False,
        })
    return itens


def garantir_campos_semanais(itens: list[dict]):
    """Garante retrocompatibilidade adicionando `semana` e checklist prático em itens antigos já salvos."""
    for idx, it in enumerate(itens, 1):
        if not it.get("semana"):
            aulas_por_sem = 2 if "MEDCURSO" in str(it.get("ciclo", "")).upper() else 1
            it["semana"] = ((idx - 1) // aulas_por_sem) + 1
        it.setdefault("aula_ok", it.get("status") == "Concluída")
        it.setdefault("resumo_ok", False)
        it.setdefault("questoes_ok", int(it.get("questoes") or 0) > 0)
        it.setdefault("revisao_d7_ok", False)


def renderizar_resumo_ciclo_minimalista_html(
    res_ciclo: dict,
    total_semanas: int,
    semanas_concluidas: int,
    modo_escuro: bool = False,
    cor_accent: str = "#0284C7",
) -> str:
    """Faixa horizontal minimalista e compacta de progresso (substitui st.metric empilhado)."""
    bg = "#131C2E" if modo_escuro else "#FFFFFF"
    fg = "#F1F5F9" if modo_escuro else "#0F172A"
    muted = "#94A3B8" if modo_escuro else "#64748B"
    border = "#26344B" if modo_escuro else "#E2E8F0"
    track = "#1E293B" if modo_escuro else "#E2E8F0"
    pct = min(100.0, max(0.0, float(res_ciclo.get("pct_progresso", 0.0))))

    return f"""<style>
.mini-stat-strip {{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:0.4rem 0 0.75rem 0;font-family:'Plus Jakarta Sans',sans-serif;}}
.mini-stat-box {{background:{bg};border:1px solid {border};border-radius:12px;padding:0.7rem 0.9rem;display:flex;flex-direction:column;gap:2px;}}
.mini-stat-lbl {{font-size:0.72rem;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;color:{muted};}}
.mini-stat-val {{font-size:1.32rem;font-weight:800;color:{fg};line-height:1.15;display:flex;align-items:baseline;gap:6px;}}
.mini-stat-pill {{font-size:0.72rem;font-weight:700;color:{cor_accent};}}
.mini-prog-track {{height:6px;background:{track};border-radius:999px;overflow:hidden;margin-top:6px;}}
.mini-prog-fill {{height:100%;width:{pct}%;background:{cor_accent};border-radius:999px;}}
</style>
<div class="mini-stat-strip">
  <div class="mini-stat-box">
    <div class="mini-stat-lbl">Aulas Concluídas</div>
    <div class="mini-stat-val">{res_ciclo['concluidas']}/{res_ciclo['total']} <span class="mini-stat-pill">{pct:.1f}%</span></div>
    <div class="mini-prog-track"><div class="mini-prog-fill"></div></div>
  </div>
  <div class="mini-stat-box">
    <div class="mini-stat-lbl">Semanas Fechadas</div>
    <div class="mini-stat-val">{semanas_concluidas}/{total_semanas} <span class="mini-stat-pill">semanas</span></div>
  </div>
  <div class="mini-stat-box">
    <div class="mini-stat-lbl">Questões Feitas</div>
    <div class="mini-stat-val">{res_ciclo['questoes']:,}</div>
  </div>
  <div class="mini-stat-box">
    <div class="mini-stat-lbl">% Acerto Médio</div>
    <div class="mini-stat-val">{res_ciclo['pct_acerto']}%</div>
  </div>
</div>"""


def renderizar_mapa_semanas_html(
    itens_ciclo: list[dict],
    semana_ativa: int,
    modo_escuro: bool = False,
    cor_accent: str = "#0284C7",
) -> str:
    """Caixinha visual compacta mostrando todas as semanas do ciclo e o status de suas aulas."""
    bg = "#131C2E" if modo_escuro else "#FFFFFF"
    bg_sub = "#1A253A" if modo_escuro else "#F8FAFC"
    fg = "#F1F5F9" if modo_escuro else "#0F172A"
    muted = "#94A3B8" if modo_escuro else "#64748B"
    border = "#26344B" if modo_escuro else "#E2E8F0"

    por_sem: dict[int, list[dict]] = {}
    for it in itens_ciclo:
        s = int(it.get("semana") or 1)
        por_sem.setdefault(s, []).append(it)

    cards_sem = []
    for sem_num in sorted(por_sem.keys()):
        aulas = por_sem[sem_num]
        conc = sum(1 for a in aulas if a.get("status") == "Concluída")
        tot = len(aulas)
        q_sem = sum(int(a.get("questoes") or 0) for a in aulas)
        ac_sem = sum(int(a.get("acertos") or 0) for a in aulas)
        pct_ac = f"{round(ac_sem / q_sem * 100)}%" if q_sem > 0 else "—"
        if conc == tot and tot > 0:
            dot, st_txt = "✅", f"{conc}/{tot}"
        elif conc > 0 or any(a.get("status") == "Em andamento" for a in aulas):
            dot, st_txt = "🔄", f"{conc}/{tot}"
        else:
            dot, st_txt = "⏳", f"{conc}/{tot}"

        ativa_st = f"border:2px solid {cor_accent};background:{bg};" if sem_num == semana_ativa else f"border:1px solid {border};background:{bg_sub};"
        nomes = " • ".join(html.escape(a.get("tema", "")[:28]) for a in aulas[:2])
        if len(aulas) > 2:
            nomes += f" (+{len(aulas) - 2})"
        cards_sem.append(
            f'<div style="border-radius:10px;padding:0.5rem 0.65rem;{ativa_st}">'
            f'<div style="display:flex;justify-content:space-between;align-items:center;font-size:0.78rem;font-weight:800;color:{fg};">'
            f'<span>{dot} Sem {sem_num:02d}</span>'
            f'<span style="color:{muted};font-weight:700;">{st_txt} • {pct_ac}</span>'
            f'</div>'
            f'<div style="font-size:0.72rem;color:{muted};margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="{nomes}">{nomes}</div>'
            f'</div>'
        )

    return (
        f'<div style="background:{bg};border:1px solid {border};border-radius:14px;padding:0.85rem 1rem;margin:0.5rem 0 0.85rem 0;font-family:\'Plus Jakarta Sans\',sans-serif;">'
        f'<div style="font-size:0.82rem;font-weight:800;color:{fg};margin-bottom:0.55rem;">🗓️ Mapa de Semanas & Aulas ({len(por_sem)} semanas)</div>'
        f'<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(185px,1fr));gap:8px;">{"".join(cards_sem)}</div>'
        f'</div>'
    )


def gerar_plano_tatico_semana_ia(
    api_key: str,
    ciclo: str,
    semana_num: int,
    aulas_semana: list[dict],
    temas_fracos: list[str],
    meta_questoes_semana: int = 100,
    banca: str = "USP / ENARE",
    modelo: str = "",
) -> str:
    """Camada 3 (Pro): gera roteiro tático adaptativo (Seg–Dom) cruzando aulas da semana e lacunas reais."""
    aulas_txt = "\n".join(
        f"- [{a.get('area','')}] {a.get('tema','')} (Status: {a.get('status','')}, Questões feitas: {a.get('questoes',0)}, Acertos: {a.get('acertos',0)}, Dif.: {a.get('dificuldade',3)}/5)"
        for a in aulas_semana
    ) or "(Nenhuma aula cadastrada nesta semana ainda)"
    fracos_txt = "\n".join(f"- {t}" for t in temas_fracos[:8]) or "(Sem pontos fracos registrados ainda)"

    prompt = (
        f"TAREFA: Montar PLANO TÁTICO SEMANAL (Segunda a Domingo) para a Semana {semana_num:02d} do ciclo {ciclo}.\n"
        f"Banca-alvo: {banca}\n"
        f"Meta semanal de questões: {meta_questoes_semana} questões\n\n"
        f"AULAS DESTA SEMANA:\n{aulas_txt}\n\n"
        f"PONTOS FRACOS / REVISÕES PRIORITÁRIAS PENDENTES:\n{fracos_txt}\n\n"
        f"ENTREGUE EM MARKDOWN OBJETIVO E APLICÁVEL:\n"
        f"1. **🎯 Foco da Semana**: os 3 pontos que mais caem nas aulas desta semana.\n"
        f"2. **📆 Roteiro Seg–Dom** (tabela curta: Dia | Foco Principal | Bloco de Questões | Revisão Espaçada).\n"
        f"3. **🚨 Checklist de Fechamento da Semana**: 4 critérios objetivos para fechar a Semana {semana_num:02d} com domínio real."
    )

    resp = ai_engine.executar_chamada_ia(
        contents=prompt,
        task_tier=ai_engine.TIER_CAMADA_3_PRO,
        system_instruction=ai_engine.SYSTEM_PRECEPTOR_CLINICO_PROFUNDO,
        temperature=0.35,
        zero_thinking=False,
        api_key=api_key,
        modelo_override=modelo or None,
    )
    return (resp.text or "").strip() if resp else ""


def parsear_cronograma_texto_ou_csv(conteudo: str, ciclo: str) -> list[dict]:
    """
    Importa linhas de cronograma em CSV ou texto simples.
    Formatos aceitos por linha:
      - Área | Tema | Data (YYYY-MM-DD) | Questões | Acertos | Dificuldade (1-5)
      - Área ; Tema ; ...
      - ou apenas um Tema por linha (assume Clínica Médica, editável na tabela!)
    """
    texto = (conteudo or "").strip()
    if not texto:
        return []
    linhas = [l.strip() for l in texto.splitlines() if l.strip()]
    novos: list[dict] = []
    hoje_iso = date.today().isoformat()

    for idx, linha in enumerate(linhas, 1):
        # Ignora cabeçalho comum
        low = linha.lower()
        if idx == 1 and any(h in low for h in ("tema", "aula", "materia", "matéria")) and any(sep in linha for sep in (",", ";", "|", "\t")):
            continue

        sep = "|" if "|" in linha else (";" if ";" in linha else ("\t" if "\t" in linha else ("," if "," in linha else None)))
        partes = [p.strip() for p in linha.split(sep)] if sep else [linha]

        if len(partes) == 1:
            area = "Clínica Médica"
            tema = partes[0].lstrip("-*•0123456789.) ").strip()
            data_est = hoje_iso if "MEDCURSO" in ciclo.upper() else ""
            questoes, acertos, dif = 0, 0, 3
        else:
            area = partes[0] or "Clínica Médica"
            tema = partes[1] if len(partes) > 1 and partes[1] else partes[0]
            data_est = partes[2] if len(partes) > 2 else (hoje_iso if "MEDCURSO" in ciclo.upper() else "")
            questoes = int(re.sub(r"\D", "", partes[3]) or 0) if len(partes) > 3 else 0
            acertos = int(re.sub(r"\D", "", partes[4]) or 0) if len(partes) > 4 else 0
            dif = int(re.sub(r"\D", "", partes[5]) or 3) if len(partes) > 5 else 3
            dif = max(1, min(5, dif))
            if acertos > questoes and questoes > 0:
                acertos = questoes

        if tema:
            novos.append({
                "id": f"imp_{ciclo.lower().replace(' ', '_')}_{idx}_{abs(hash(tema)) % 9999}",
                "ciclo": ciclo,
                "area": area,
                "tema": tema,
                "status": "Concluída" if ("MEDCURSO" in ciclo.upper() or questoes > 0) else "Pendente",
                "data_estudo": data_est,
                "questoes": questoes,
                "acertos": acertos,
                "dificuldade": dif,
                "ultima_revisao": data_est or (hoje_iso if "MEDCURSO" in ciclo.upper() else ""),
                "observacoes": "",
            })
    return novos


def extrair_cronograma_ia(
    api_key: str,
    ciclo: str,
    texto_bruto: str = "",
    anexos: list[tuple[str, bytes]] | None = None,
    modelo: str = "",
) -> list[dict]:
    """Camada 1 (Lite, thinking_budget=0): extrai e classifica aulas de cronograma (texto/print/PDF) em JSON."""
    prompt = (
        f"TAREFA: EXTRAIR_CRONOGRAMA\n"
        f"Ciclo de estudo: {ciclo}\n\n"
        f"CONTEÚDO DO CRONOGRAMA:\n{texto_bruto[:12000]}"
    )

    contents: list[Any] = [prompt]
    for nome, dados_bin in anexos or []:
        ext = Path(nome).suffix.lower()
        mime = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(ext)
        if mime:
            contents.append(types.Part.from_bytes(data=dados_bin, mime_type=mime))

    resp = ai_engine.executar_chamada_ia(
        contents=contents,
        task_tier=ai_engine.TIER_CAMADA_1_LITE,
        system_instruction=SYSTEM_EXTRATOR_CRONOGRAMA_APOSTILA,
        temperature=0.1,
        response_mime_type="application/json",
        zero_thinking=True,
        api_key=api_key,
        modelo_override=modelo or None,
    )
    raw = (resp.text or "[]").strip() if resp else "[]"
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw)
    try:
        arr = json.loads(raw)
    except Exception:
        return []

    hoje_iso = date.today().isoformat()
    itens = []
    for idx, it in enumerate(arr if isinstance(arr, list) else [], 1):
        if not isinstance(it, dict) or not it.get("tema"):
            continue
        q = int(it.get("questoes") or 0)
        ac = min(q, int(it.get("acertos") or 0)) if q > 0 else 0
        dif = max(1, min(5, int(it.get("dificuldade") or 3)))
        dt = str(it.get("data_estudo") or "").strip()[:10]
        itens.append({
            "id": f"ia_{ciclo.lower().replace(' ', '_')}_{idx}_{abs(hash(str(it['tema']))) % 9999}",
            "ciclo": ciclo,
            "area": str(it.get("area") or "Clínica Médica"),
            "tema": str(it.get("tema")).strip(),
            "status": "Concluída" if ("MEDCURSO" in ciclo.upper() or q > 0) else "Pendente",
            "data_estudo": dt or (hoje_iso if "MEDCURSO" in ciclo.upper() else ""),
            "questoes": q,
            "acertos": ac,
            "dificuldade": dif,
            "ultima_revisao": dt or (hoje_iso if "MEDCURSO" in ciclo.upper() else ""),
            "observacoes": "",
        })
    return itens


# ========================
# MOTOR DE ESTATÍSTICAS & REVISÃO ESTRATÉGICA ESPAÇADA
# ========================
def _parse_iso_date(s: str) -> date | None:
    try:
        return date.fromisoformat((s or "").strip()[:10])
    except Exception:
        return None


def calcular_intervalo_revisao_dias(pct_acerto: float | None, dificuldade: int) -> int:
    """Define o intervalo ideal de revisão espaçada com base em desempenho real + dificuldade percebida."""
    if pct_acerto is not None:
        if pct_acerto < 60 or dificuldade >= 5:
            return 7
        if pct_acerto < 75 or dificuldade == 4:
            return 14
        if pct_acerto < 85 or dificuldade == 3:
            return 21
        return 35
    # Sem questões registradas ainda: usa dificuldade
    return {5: 7, 4: 10, 3: 15, 2: 25, 1: 35}.get(int(dificuldade or 3), 15)


def calcular_estatisticas_progresso(dados: dict) -> dict:
    """
    Agrega o desempenho REAL de todo o ecossistema do aluno:
    - Progresso MEDCURSO 2026 vs MED 2027
    - Listas de questões + Simulados + Caderno de Erros
    - Desempenho por Grande Área (%)
    - Ranking de prioridade para Revisão Estratégica Espaçada
    """
    progresso = dados.get("progresso_aulas", []) or []
    listas = dados.get("listas_questoes", []) or []
    erros = dados.get("erros", []) or []
    simulados = dados.get("simulados", []) or []
    hoje = date.today()

    def _resumo_ciclo(nome_ciclo: str) -> dict:
        itens = [p for p in progresso if p.get("ciclo") == nome_ciclo]
        tot = len(itens)
        conc = sum(1 for p in itens if p.get("status") == "Concluída")
        q_tot = sum(int(p.get("questoes") or 0) for p in itens)
        ac_tot = sum(int(p.get("acertos") or 0) for p in itens)
        pct_prog = round(conc / tot * 100, 1) if tot else 0.0
        pct_ac = round(ac_tot / q_tot * 100, 1) if q_tot else 0.0
        return {
            "total": tot,
            "concluidas": conc,
            "pct_progresso": pct_prog,
            "questoes": q_tot,
            "acertos": ac_tot,
            "pct_acerto": pct_ac,
        }

    medcurso = _resumo_ciclo("MEDCURSO 2026")
    med = _resumo_ciclo("MED 2027")

    # Desempenho consolidado por Grande Área (aulas + listas + simulados por área)
    por_area: dict[str, dict] = {}
    for area in GRANDES_AREAS_OFICIAIS:
        por_area[area] = {"questoes": 0, "acertos": 0, "erros_caderno": 0, "aulas_conc": 0, "aulas_tot": 0, "dif_soma": 0, "dif_n": 0}

    def _add_area(area: str, q: int = 0, ac: int = 0, dif: int | None = None, conc: bool | None = None, err: int = 0):
        a = area if area in por_area else "Clínica Médica"
        por_area[a]["questoes"] += max(0, int(q or 0))
        por_area[a]["acertos"] += max(0, int(ac or 0))
        por_area[a]["erros_caderno"] += err
        if conc is not None:
            por_area[a]["aulas_tot"] += 1
            if conc:
                por_area[a]["aulas_conc"] += 1
        if dif is not None:
            por_area[a]["dif_soma"] += int(dif)
            por_area[a]["dif_n"] += 1

    for p in progresso:
        _add_area(
            p.get("area", "Clínica Médica"),
            q=p.get("questoes", 0),
            ac=p.get("acertos", 0),
            dif=p.get("dificuldade", 3),
            conc=(p.get("status") == "Concluída"),
        )
    for l in listas:
        _add_area(l.get("area", "Clínica Médica"), q=l.get("total", 0), ac=l.get("acertos", 0), dif=l.get("dificuldade", 3))
    for s in simulados:
        if s.get("area") in por_area:
            _add_area(s["area"], q=s.get("total", 0), ac=s.get("acertos", 0))
    for e in erros:
        _add_area(e.get("area", "Clínica Médica"), err=1)

    resumo_areas = []
    for area, d in por_area.items():
        pct = round(d["acertos"] / d["questoes"] * 100, 1) if d["questoes"] else None
        dif_med = round(d["dif_soma"] / d["dif_n"], 1) if d["dif_n"] else 0.0
        resumo_areas.append({
            "Área": area,
            "Aulas Concluídas": f"{d['aulas_conc']}/{d['aulas_tot']}",
            "Questões": d["questoes"],
            "Acertos": d["acertos"],
            "% Acerto": pct if pct is not None else 0.0,
            "Tem Questões": pct is not None,
            "Dificuldade Média": dif_med,
            "Erros no Caderno": d["erros_caderno"],
        })

    # Agenda & Ranking de Revisões Estratégicas Espaçadas
    erros_por_tema: dict[str, int] = {}
    for e in erros:
        t_low = (e.get("tema") or "").strip().lower()
        if t_low:
            erros_por_tema[t_low] = erros_por_tema.get(t_low, 0) + 1

    revisoes: list[dict] = []
    for idx_p, p in enumerate(progresso):
        if p.get("status") == "Pendente" and int(p.get("questoes") or 0) == 0:
            continue
        q = int(p.get("questoes") or 0)
        ac = int(p.get("acertos") or 0)
        pct = round(ac / q * 100, 1) if q > 0 else None
        dif = int(p.get("dificuldade") or 3)
        dt_ref = _parse_iso_date(p.get("ultima_revisao") or p.get("data_estudo") or "") or hoje
        intervalo = calcular_intervalo_revisao_dias(pct, dif)
        prox_rev = dt_ref + timedelta(days=intervalo)
        atraso = (hoje - prox_rev).days

        tema_low = (p.get("tema") or "").lower()
        hits_erro = sum(cnt for k, cnt in erros_por_tema.items() if k in tema_low or tema_low in k)

        # Score de prioridade (0 a 100+) — maior = mais urgente revisar!
        penalidade_acerto = (100 - pct) * 0.7 if pct is not None else 25.0
        penalidade_dif = dif * 7.5
        penalidade_tempo = max(0, atraso) * 2.2
        penalidade_erros = hits_erro * 8.0
        score = round(penalidade_acerto + penalidade_dif + penalidade_tempo + penalidade_erros, 1)

        if atraso >= 0 or (pct is not None and pct < 65) or dif >= 4:
            faixa = "🔴 Prioritária"
        elif atraso >= -5 or (pct is not None and pct < 80):
            faixa = "🟡 Reforço"
        else:
            faixa = "🟢 Em dia"

        revisoes.append({
            "idx_progresso": idx_p,
            "id": p.get("id", f"p_{idx_p}"),
            "ciclo": p.get("ciclo", ""),
            "area": p.get("area", ""),
            "tema": p.get("tema", ""),
            "questoes": q,
            "acertos": ac,
            "pct_acerto": pct,
            "dificuldade": dif,
            "ultima_revisao": dt_ref.isoformat(),
            "proxima_revisao": prox_rev.isoformat(),
            "atraso_dias": atraso,
            "erros_relacionados": hits_erro,
            "prioridade_score": score,
            "faixa": faixa,
        })

    # Também inclui listas de questões com baixo rendimento (< 75% ou dificuldade >= 4)
    for l in listas:
        q = int(l.get("total") or 0)
        ac = int(l.get("acertos") or 0)
        pct = round(ac / q * 100, 1) if q > 0 else None
        dif = int(l.get("dificuldade") or 3)
        if (pct is not None and pct < 75) or dif >= 4:
            dt_ref = _parse_iso_date(l.get("data") or "") or hoje
            intervalo = calcular_intervalo_revisao_dias(pct, dif)
            prox_rev = dt_ref + timedelta(days=intervalo)
            atraso = (hoje - prox_rev).days
            score = round(((100 - (pct or 60)) * 0.7) + (dif * 7.5) + max(0, atraso) * 2.0, 1)
            revisoes.append({
                "idx_progresso": None,
                "id": f"lista_{l.get('data', '')}_{l.get('tema', '')}",
                "ciclo": "Lista de Questões",
                "area": l.get("area", ""),
                "tema": l.get("tema", ""),
                "questoes": q,
                "acertos": ac,
                "pct_acerto": pct,
                "dificuldade": dif,
                "ultima_revisao": dt_ref.isoformat(),
                "proxima_revisao": prox_rev.isoformat(),
                "atraso_dias": atraso,
                "erros_relacionados": 0,
                "prioridade_score": score,
                "faixa": "🔴 Prioritária" if (pct is not None and pct < 65) or atraso >= 0 else "🟡 Reforço",
            })

    revisoes.sort(key=lambda x: x["prioridade_score"], reverse=True)

    total_q_geral = (
        medcurso["questoes"]
        + med["questoes"]
        + sum(int(l.get("total") or 0) for l in listas)
        + sum(int(s.get("total") or 0) for s in simulados)
    )
    total_ac_geral = (
        medcurso["acertos"]
        + med["acertos"]
        + sum(int(l.get("acertos") or 0) for l in listas)
        + sum(int(s.get("acertos") or 0) for s in simulados)
    )
    pct_geral = round(total_ac_geral / total_q_geral * 100, 1) if total_q_geral else 0.0
    urgentes = [r for r in revisoes if r["faixa"].startswith("🔴")]

    return {
        "medcurso": medcurso,
        "med": med,
        "total_questoes_geral": total_q_geral,
        "total_acertos_geral": total_ac_geral,
        "pct_acerto_geral": pct_geral,
        "resumo_areas": resumo_areas,
        "revisoes": revisoes,
        "urgentes_count": len(urgentes),
    }


# ========================
# CALENDÁRIO MENSAL VISUAL (HTML RESPONSIVO CLARO/ESCURO)
# ========================
MESES_PT = [
    "",
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
]


def renderizar_calendario_mensal_html(
    ano: int,
    mes: int,
    eventos: list[dict],
    revisoes_auto: list[dict] | None = None,
    modo_escuro: bool = False,
    cor_accent: str = "#0284C7",
) -> str:
    """
    Gera um calendário mensal visual em HTML/CSS limpo (Dom–Sáb) exibindo:
    - Eventos agendados pelo aluno (Aulas MED, Simulados, Metas)
    - Revisões Estratégicas Espaçadas calculadas automaticamente pelo desempenho
    """
    por_dia: dict[int, list[tuple[str, str, bool]]] = {}

    for ev in eventos or []:
        dt = _parse_iso_date(ev.get("data", ""))
        if dt and dt.year == ano and dt.month == mes:
            tipo = ev.get("tipo", "Aula MED")
            feito = bool(ev.get("concluido"))
            por_dia.setdefault(dt.day, []).append((tipo, ev.get("titulo", "Evento"), feito))

    for rev in revisoes_auto or []:
        dt = _parse_iso_date(rev.get("proxima_revisao", ""))
        if dt and dt.year == ano and dt.month == mes:
            por_dia.setdefault(dt.day, []).append(("Revisão Auto", f"🔁 {rev.get('tema', '')}", False))

    bg = "#131C2E" if modo_escuro else "#FFFFFF"
    bg_hdr = "#1A253A" if modo_escuro else "#F1F5F9"
    bg_out = "#0D1526" if modo_escuro else "#F8FAFC"
    fg = "#F1F5F9" if modo_escuro else "#0F172A"
    muted = "#94A3B8" if modo_escuro else "#64748B"
    border = "#26344B" if modo_escuro else "#E2E8F0"

    cor_pill = {
        "Aula MED": ("rgba(2,132,199,0.18)", "#38BDF8" if modo_escuro else "#0369A1"),
        "Revisão": ("rgba(245,158,11,0.20)", "#FBBF24" if modo_escuro else "#B45309"),
        "Revisão Auto": ("rgba(239,68,68,0.18)", "#F87171" if modo_escuro else "#B91C1C"),
        "Simulado": ("rgba(16,185,129,0.20)", "#34D399" if modo_escuro else "#047857"),
        "Meta / Prova": ("rgba(139,92,246,0.20)", "#C084FC" if modo_escuro else "#6D28D9"),
    }

    cal = calendar.Calendar(firstweekday=6)  # Domingo primeiro
    semanas = cal.monthdayscalendar(ano, mes)
    hoje = date.today()

    css = f"""<style>
.cal-wrap {{background:{bg};border:1px solid {border};border-radius:16px;overflow:hidden;font-family:'Plus Jakarta Sans',sans-serif;color:{fg};}}
.cal-top {{display:flex;justify-content:space-between;align-items:center;padding:0.8rem 1.1rem;background:{bg_hdr};border-bottom:1px solid {border};flex-wrap:wrap;gap:8px;}}
.cal-title {{font-size:1.1rem;font-weight:800;color:{fg};}}
.cal-leg {{display:flex;gap:10px;font-size:0.75rem;color:{muted};flex-wrap:wrap;}}
.cal-grid {{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));}}
.cal-dow {{text-align:center;font-size:0.74rem;font-weight:700;text-transform:uppercase;color:{muted};padding:0.45rem 0;border-bottom:1px solid {border};background:{bg_hdr};}}
.cal-cell {{min-height:94px;padding:0.38rem 0.42rem;border-right:1px solid {border};border-bottom:1px solid {border};display:flex;flex-direction:column;gap:3px;}}
.cal-cell:nth-child(7n) {{border-right:none;}}
.cal-empty {{background:{bg_out};}}
.cal-day {{font-size:0.78rem;font-weight:700;color:{muted};margin-bottom:2px;display:flex;justify-content:space-between;}}
.cal-today {{background:{cor_accent};color:#FFFFFF !important;border-radius:999px;padding:1px 7px;font-size:0.74rem;}}
.cal-pill {{font-size:0.71rem;font-weight:600;padding:2px 6px;border-radius:6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:1.35;}}
.cal-done {{text-decoration:line-through;opacity:0.6;}}
</style>"""

    dows = "".join(f'<div class="cal-dow">{d}</div>' for d in ("Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"))
    cells = []
    for sem in semanas:
        for dia in sem:
            if dia == 0:
                cells.append('<div class="cal-cell cal-empty"></div>')
                continue
            eh_hoje = (ano == hoje.year and mes == hoje.month and dia == hoje.day)
            day_badge = f'<span class="cal-today">{dia}</span>' if eh_hoje else f'<span>{dia}</span>'
            pills = []
            itens_dia = por_dia.get(dia, [])
            for tipo, tit, feito in itens_dia[:4]:
                pbg, pfg = cor_pill.get(tipo, ("rgba(148,163,184,0.18)", fg))
                done_cls = " cal-done" if feito else ""
                check = "✓ " if feito else ""
                pills.append(
                    f'<div class="cal-pill{done_cls}" title="{html.escape(tit)}" style="background:{pbg};color:{pfg};">{check}{html.escape(tit[:26])}</div>'
                )
            if len(itens_dia) > 4:
                pills.append(f'<div style="font-size:0.68rem;color:{muted};font-weight:600;">+{len(itens_dia) - 4} mais</div>')
            cells.append(f'<div class="cal-cell"><div class="cal-day">{day_badge}</div>{"".join(pills)}</div>')

    legenda = (
        '<div class="cal-leg">'
        '<span>🔵 Aula MED</span><span>🟠 Revisão</span><span>🔴 Revisão Auto (Fracos)</span><span>🟢 Simulado</span>'
        '</div>'
    )
    return (
        f'{css}<div class="cal-wrap">'
        f'<div class="cal-top"><div class="cal-title">📅 {MESES_PT[mes]} de {ano}</div>{legenda}</div>'
        f'<div class="cal-grid">{dows}{"".join(cells)}</div>'
        f'</div>'
    )


# ========================
# BIBLIOTECA DE APOSTILAS (PDF / TXT / MD — SALVAMENTO, LEITURA, BUSCA & MAPEAMENTO IA)
# ========================
def _importar_pymupdf():
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        try:
            import fitz
            return fitz
        except ImportError:
            return None


def extrair_metadados_e_texto_apostila(nome_arquivo: str, dados_bin: bytes) -> dict:
    """Extrai número de páginas, sumário nativo (TOC) e amostra textual de um PDF, TXT ou MD."""
    ext = Path(nome_arquivo).suffix.lower()
    paginas_texto: list[str] = []
    toc_nativo: list[str] = []

    if ext == ".pdf":
        mupdf = _importar_pymupdf()
        if mupdf is not None:
            doc = mupdf.open(stream=dados_bin, filetype="pdf")
            try:
                for lvl, title, pno in doc.get_toc() or []:
                    indent = "  " * max(0, lvl - 1)
                    toc_nativo.append(f"{indent}• {title.strip()} (p. {pno})")
                for page in doc:
                    paginas_texto.append((page.get_text("text") or "").strip())
            finally:
                doc.close()
    else:
        txt = dados_bin.decode("utf-8", errors="ignore")
        # Quebra arquivos texto em "páginas" de ~3000 chars para navegação confortável
        for i in range(0, len(txt), 3000):
            paginas_texto.append(txt[i : i + 3000].strip())

    return {
        "num_paginas": len(paginas_texto),
        "toc_nativo": toc_nativo[:120],
        "paginas_texto": paginas_texto,
    }


def salvar_apostila_biblioteca(nome_arquivo: str, dados_bin: bytes, area: str, ciclo: str, titulo: str = "") -> dict:
    """Salva o arquivo da apostila na pasta local `apostilas_biblioteca/` e retorna o registro de metadados."""
    APOSTILAS_DIR.mkdir(parents=True, exist_ok=True)
    seguro = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(nome_arquivo).name)
    stamp = date.today().isoformat().replace("-", "")
    destino = APOSTILAS_DIR / f"{stamp}_{seguro}"
    destino.write_bytes(dados_bin)

    info = extrair_metadados_e_texto_apostila(nome_arquivo, dados_bin)
    try:
        destino.with_suffix(".pages.json").write_text(
            json.dumps(info["paginas_texto"], ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
    except Exception:
        pass
    # Cria preview das primeiras páginas para indexação rápida na nuvem (sem enviar o PDF pesado ao GitHub)
    amostra_inicio = "\n\n".join(info["paginas_texto"][:4])[:4500]
    return {
        "id": f"ap_{stamp}_{abs(hash(seguro)) % 99999}",
        "titulo": (titulo or Path(nome_arquivo).stem).strip(),
        "arquivo": destino.name,
        "caminho": str(destino),
        "area": area,
        "ciclo": ciclo,
        "data_upload": date.today().isoformat(),
        "tamanho_kb": round(len(dados_bin) / 1024, 1),
        "num_paginas": info["num_paginas"],
        "toc_nativo": info["toc_nativo"],
        "amostra_texto": amostra_inicio,
        "mapa_ia": "",
        "topicos_mapeados": [],
    }


@st.cache_data(show_spinner=False)
def _ler_paginas_cached(caminho_str: str, mtime: float) -> list[str]:
    caminho = Path(caminho_str)
    sidecar = caminho.with_suffix(".pages.json")
    if sidecar.exists():
        try:
            dados = json.loads(sidecar.read_text(encoding="utf-8"))
            if isinstance(dados, list):
                return dados
        except Exception:
            pass
    info = extrair_metadados_e_texto_apostila(caminho.name, caminho.read_bytes())
    paginas = info["paginas_texto"]
    try:
        sidecar.write_text(json.dumps(paginas, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    except Exception:
        pass
    return paginas


def ler_paginas_apostila_salva(registro: dict) -> list[str]:
    """Lê o texto página a página de uma apostila salva em disco (ou usa a amostra salva na nuvem)."""
    caminho = Path(registro.get("caminho") or (APOSTILAS_DIR / registro.get("arquivo", "")))
    if caminho.exists():
        return _ler_paginas_cached(str(caminho), caminho.stat().st_mtime)
    amostra = registro.get("amostra_texto", "")
    return [amostra] if amostra else []


def buscar_na_apostila(paginas_texto: list[str], consulta: str, limite: int = 12) -> list[dict]:
    """Busca palavra-chave dentro de todas as páginas da apostila retornando página e trecho destacado."""
    q = (consulta or "").strip().lower()
    if not q:
        return []
    achados = []
    for idx_p, txt in enumerate(paginas_texto, 1):
        pos = txt.lower().find(q)
        if pos != -1:
            ini = max(0, pos - 140)
            fim = min(len(txt), pos + len(q) + 220)
            trecho = txt[ini:fim].replace("\n", " ").strip()
            achados.append({"pagina": idx_p, "trecho": trecho})
            if len(achados) >= limite:
                break
    return achados


def mapear_conteudos_apostila_ia(
    api_key: str,
    registro: dict,
    paginas_texto: list[str],
    temas_fracos: list[str] | None = None,
    modelo: str = "",
) -> tuple[str, list[str]]:
    """
    Camada 1 (Lite, thinking_budget=0): lê o sumário e páginas-chave da apostila e gera:
    1. Mapa completo de conteúdos/capítulos abordados pela apostila (Markdown estruturado).
    2. Lista limpa de tópicos abordados (para cruzar com os pontos fracos do aluno).
    """
    toc_txt = "\n".join(registro.get("toc_nativo", [])[:60])
    # Amostra distribuída pelo início, meio e fim da apostila para mapear todo o documento!
    n = len(paginas_texto)
    if n <= 12:
        idxs = list(range(n))
    else:
        idxs = sorted(set(list(range(0, 6)) + [n // 4, n // 2, (3 * n) // 4, n - 2, n - 1]))
    trechos = "\n\n".join(f"--- PÁGINA {i + 1} ---\n{paginas_texto[i][:1400]}" for i in idxs if i < n)[:16000]

    bloco_fracos = ""
    if temas_fracos:
        bloco_fracos = "\nTEMAS FRACOS DO ALUNO:\n- " + "\n- ".join(temas_fracos[:15]) + "\n"

    prompt = (
        f"TAREFA: MAPEAR_APOSTILA\n"
        f"Título: {registro.get('titulo', '')}\n"
        f"Área: {registro.get('area', '')}\n"
        f"Total de páginas: {registro.get('num_paginas', 0)}\n"
        f"{bloco_fracos}\n"
        f"SUMÁRIO NATIVO DO PDF:\n{toc_txt or '(Sem sumário nativo — extrair pelos títulos das páginas abaixo)'}\n\n"
        f"AMOSTRA DAS PÁGINAS DA APOSTILA:\n{trechos}"
    )

    resp = ai_engine.executar_chamada_ia(
        contents=prompt,
        task_tier=ai_engine.TIER_CAMADA_1_LITE,
        system_instruction=SYSTEM_EXTRATOR_CRONOGRAMA_APOSTILA,
        temperature=0.15,
        response_mime_type="application/json",
        zero_thinking=True,
        api_key=api_key,
        modelo_override=modelo or None,
    )
    raw = (resp.text or "{}").strip() if resp else "{}"
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw)
    try:
        obj = json.loads(raw)
        return str(obj.get("mapa_markdown") or ""), [str(t) for t in (obj.get("topicos") or []) if str(t).strip()]
    except Exception:
        return raw, []


def excluir_apostila_biblioteca(registro: dict):
    """Remove o arquivo local da apostila (se existir)."""
    caminho = Path(registro.get("caminho") or (APOSTILAS_DIR / registro.get("arquivo", "")))
    for p in (caminho, caminho.with_suffix(".pages.json")):
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass
