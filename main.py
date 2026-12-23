"""PRDA · Diagnóstico Quantitativo da Amazônia Legal — painel Streamlit.

Executar:  streamlit run main.py
"""
from __future__ import annotations

import html
import re
import unicodedata

from functools import partial

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src import charts, data, fmt, perfil, relatorio, theme
from src.data import AGRUPAMENTOS, AGRUPAMENTOS_SN, LEVELS, ORDEM_CLASSES, PARTE_AL, PORTES

ICON = data.ASSETS / "logos" / "emblema.png"
st.set_page_config(page_title="PRDA · Diagnóstico da Amazônia Legal",
                   page_icon=str(ICON) if ICON.exists() else "🌿", layout="wide",
                   initial_sidebar_state="expanded")
theme.inject()
D = data.load()
L, REG = D["long"], D["registry"]
NOME_UF = L[L.nivel == "Estado"][["uf", "nome"]].drop_duplicates().astype(str).set_index("uf").nome.to_dict()
PARCIAL = D["al_parcial"]  # estados só em parte na Amazônia Legal: {UF: (municípios na AL, total)}


PARTE_OPCOES = ["Parte na Amazônia Legal", "Estado inteiro"]


def modo_parcial(parte: bool, ind: str) -> str:
    """Como os estados só em parte na Amazônia Legal aparecem: 'parcela' (valor da parcela na região), 'sem_parcela'
    (queria a parcela, mas o indicador só existe para o estado inteiro) ou 'inteiro' (valor do estado inteiro).
    Numa base sem o cálculo da parcela (gerada antes dele), vale sempre o estado inteiro."""
    if not parte or not D["al_parte_ind"]:
        return "inteiro"
    return "parcela" if ind in D["al_parte_ind"] else "sem_parcela"


def al_por_estados(ind: str | None = None) -> bool:
    """O total da Amazônia Legal do indicador é a soma dos estados dela (o Maranhão entra inteiro), em vez da soma dos
    municípios: acontece quando o dado municipal é parcial (ex.: migração internacional)."""
    i = ind or globals().get("IND")
    nota = D["registry"][i].agg_note if i and i in D["registry"] else ""
    # soma ou média ponderada dos estados; sem "entra inteiro", a fonte já mede só a parte do estado na região (PRODES)
    return nota.startswith(("Soma dos estados", "Média dos estados")) and "entra inteiro" in nota


def al_media_estados() -> bool:
    """O valor da Amazônia Legal é a média ponderada dos estados dela (taxa que só existe por estado)."""
    i = globals().get("IND")
    return bool(i) and i in D["registry"] and D["registry"][i].agg_note.startswith("Média dos estados")


def al_metodo() -> str:
    """Método de cálculo da Amazônia Legal quando ele não é a soma dos municípios nem dos estados: 'recorte_brasil'
    (valor da coluna do Recorte Brasil) ou 'com_sem_municipio' (municípios mais o que as UFs registram sem município)."""
    i = globals().get("IND")
    nota = D["registry"][i].agg_note if i and i in D["registry"] else ""
    return ("recorte_brasil" if nota.startswith("Valor do Recorte Brasil")
            else "com_sem_municipio" if nota.startswith("Soma dos municípios da região mais") else "")


def nota_parcial(modo: str = "inteiro") -> str:
    """Aviso sobre estados que fazem parte da Amazônia Legal só em parte (hoje, o Maranhão). Sempre diz qual valor
    está sendo usado: o da parte que fica na região ou o do estado inteiro."""
    if not PARCIAL:
        return ""
    if al_por_estados():  # o total é a soma dos 9 estados, com o Maranhão inteiro
        onde = "no cálculo" if al_media_estados() else "no total"
        return "; ".join(f"{NOME_UF[u]}: valor do estado inteiro, que também entra inteiro {onde} da Amazônia Legal"
                         for u in PARCIAL) + "."
    if al_metodo() == "recorte_brasil":
        return "; ".join(f"{NOME_UF[u]}: valor do estado inteiro; o total da Amazônia Legal vem das rotas com as duas "
                         "pontas na região, não da soma dos estados" for u in PARCIAL) + "."
    if al_metodo() == "com_sem_municipio" and modo != "parcela":
        return "; ".join(f"{NOME_UF[u]}: valor do estado inteiro; no total da Amazônia Legal entram só os seus {a} de {t} "
                         "municípios da região, mais os registros do estado sem município identificado"
                         for u, (a, t) in PARCIAL.items()) + "."
    if modo != "parcela" and "Amazônia Legal" not in D["meta"].get(globals().get("IND"), {}).get("levels", []):
        return "; ".join(f"{NOME_UF[u]}: valor do estado inteiro; não há valor específico para sua parte na "
                         "Amazônia Legal nem índice agregado da região para este indicador" for u in PARCIAL) + "."
    texto = {
        "parcela": "{n}: só a parte do estado que está na Amazônia Legal ({a} de {t} municípios)",
        "sem_parcela": "{n}: valor do estado inteiro, pois este indicador não existe só para a parte na Amazônia Legal. "
                       "No total da Amazônia Legal, entram só {a} de {t} municípios",
        "inteiro": "{n}: valor do estado inteiro. No total da Amazônia Legal, entram só {a} de {t} municípios",
    }[modo]
    return "; ".join(texto.format(n=NOME_UF[u], a=a, t=t) for u, (a, t) in PARCIAL.items()) + "."


def nota_al() -> str:
    """Aviso para as telas que mostram o total da Amazônia Legal: estados só em parte entram só com a parte da região."""
    if not PARCIAL:
        return ""
    if "Amazônia Legal" not in D["meta"].get(globals().get("IND"), {}).get("levels", []):
        return ("Amazônia Legal: sem valor agregado para este indicador. Nos recortes estaduais, "
                + "; ".join(f"{NOME_UF[u]} usa o valor do estado inteiro" for u in PARCIAL) + ".")
    if al_por_estados():
        conta = "média dos 9 estados, ponderada" if al_media_estados() else "soma dos 9 estados"
        return f"Amazônia Legal: {conta}. " + "; ".join(f"{NOME_UF[u]} entra inteiro" for u in PARCIAL) + "."
    if al_metodo() == "recorte_brasil":
        return "Amazônia Legal: rotas com as duas pontas na região (valor do Recorte Brasil), não a soma dos estados."
    if al_metodo() == "com_sem_municipio":
        return ("Amazônia Legal: municípios da região mais os registros das UFs sem município identificado. "
                + "; ".join(f"{NOME_UF[u]} entra com {a} de {t} municípios e, na parcela sem município, inteiro"
                            for u, (a, t) in PARCIAL.items()) + ".")
    return ("Amazônia Legal: considera só os municípios da região. "
            + "; ".join(f"{NOME_UF[u]} entra com {a} de {t} municípios" for u, (a, t) in PARCIAL.items()) + ".")
BRASIL, AMZ = "Brasil:1", "Amazônia Legal:0"
# barra de ferramentas do Plotly só com o botão da câmera (aparece ao passar o mouse): baixa o gráfico em PNG, no
# dobro da resolução da tela
CFG = {"displaylogo": False, "modeBarButtons": [["toImage"]], "toImageButtonOptions": {"format": "png", "scale": 2}}


def nome_imagem(titulo: str, key: str | None) -> str:
    """Nome do arquivo da imagem: "PRDA - <título do gráfico>", sem tags e sem caracteres que os sistemas recusam."""
    t = re.sub(r"<[^>]+>", "", html.unescape(titulo or ""))
    t = re.sub(r'[\\/:*?"<>|]+', " -", t)
    t = re.sub(r"\s+", " ", t).strip(" -.")[:90].rstrip(" -.")
    return f"PRDA - {t}" if t else f"PRDA - grafico {key or ''}".rstrip()


def plot(fig: go.Figure, key: str | None = None):
    # o título é o do theme.title logo acima; é consumido aqui para não nomear um gráfico seguinte que não tenha título
    nome = nome_imagem(st.session_state.pop("_titulo_grafico", ""), key)
    cfg = {**CFG, "toImageButtonOptions": {**CFG["toImageButtonOptions"], "filename": nome}}
    st.plotly_chart(fig, width="stretch", config=cfg, key=key)


# Widgets com chave "w_*" guardam o valor no session_state: só a aba aberta é desenhada, e sem isso
# o Streamlit descartaria a escolha de um filtro ou controle que ficou oculto ao trocar de aba.
for _k in [k for k in st.session_state if str(k).startswith("w_")]:
    st.session_state[_k] = st.session_state[_k]


# Padrão de cada controle desenhado nesta execução (barra lateral + aba aberta), registrado por state(): é o que o
# botão "Voltar ao padrão" restaura. O indicador e o eixo escolhidos não entram: são o que está sendo analisado.
PADROES: dict = {}
BOTAO_PADRAO = None  # espaço do botão no topo da aba, preenchido no fim do script
MANTIDOS = {"w_ind", "w_eixo"}


def state(key: str, default, options=None) -> str:
    """Prepara o valor inicial do widget `key`, descartando escolhas que não existem mais nas opções, e registra o
    padrão dele para o botão "Voltar ao padrão"."""
    if key not in MANTIDOS:
        PADROES[key] = default
    v = st.session_state.get(key, default)
    if options is not None:
        v = [x for x in v if x in options] if isinstance(v, list) else (v if v in options else default)
    st.session_state[key] = v
    return key


# --------------------------------------------------------------------------- #
# Abas e filtros da barra lateral (só os que a aba aberta usa)
# --------------------------------------------------------------------------- #
MODOS_ANO = ["Mais recente de cada indicador", "Ano específico"]
ABAS = ["Visão Geral", "Mapa e Ranking", "Perfil do Território", "Séries Temporais", "Comparações", "Relatório",
        "Sobre o Painel"]
TERRIT = {"recorte", "uf", "porte", "grupos"}
FILTROS = {"Visão Geral": {"ind", "ano"} | TERRIT, "Mapa e Ranking": {"ind", "ano"} | TERRIT,
           "Perfil do Território": {"ind", "ano"}, "Séries Temporais": {"ind"},
           "Comparações": {"ind", "ano"} | TERRIT, "Relatório": set(), "Sobre o Painel": set()}
NOTAS = {"Perfil do Território": "O território é escolhido na própria página; o indicador e o ano valem nas seções Evolução, "
                      "Posição e Municípios do estado.",
         "Séries Temporais": "Os territórios são escolhidos na própria página; as séries mostram todos os anos.",
         "Relatório": "O relatório tem as próprias opções, na página: território, comparações, indicadores e "
                      "partes que entram.",
         "Sobre o Painel": "Esta página não usa filtros."}

theme.header()
tabs = st.tabs(ABAS, key="aba", on_change="rerun")
T = dict(zip(ABAS, tabs))
ABA = next((a for a, t in T.items() if t.open), ABAS[0])
if ABA != "Perfil do Território":  # o botão "Voltar" da aba Perfil do Território só vale logo após o clique no ranking
    st.session_state.pop("tr_origem", None)
show = set(FILTROS[ABA])
# a escala escolhida dentro da aba define quais filtros territoriais fazem efeito
escala = {"Mapa e Ranking": st.session_state.get("w_mr_lvl", "Estado")}.get(ABA)
if escala == "Estado":
    show -= {"porte", "grupos"}
elif escala == "Grande Região":
    show -= TERRIT

def grupo(n: int, nome: str, dica: str):
    """Cabeçalho numerado de um grupo de filtros da barra lateral."""
    st.markdown(f'<div class="fgroup"><span class="n">{n}</span>{nome}</div><div class="fhint">{dica}</div>',
                unsafe_allow_html=True)


def sbinfo(*linhas: str):
    """Cartão discreto na barra lateral com informações sobre a escolha logo acima."""
    st.markdown('<div class="sbinfo">' + "".join(f"<div>{x}</div>" for x in linhas if x) + "</div>",
                unsafe_allow_html=True)


RECORTES = {"Amazônia Legal": "Só Amazônia Legal", "Brasil": "Brasil inteiro"}

with st.sidebar:
    st.markdown(f'<div class="sbtopo"><div class="t">Filtros</div><span class="aba">Valem para a aba <b>{ABA}</b></span>'
                '</div>', unsafe_allow_html=True)
    if "ind" in show:
        grupo(1, "O que medir", "O indicador e o ano mostrados em todos os gráficos desta aba.")
    eixos = sorted({REG[k].axis for k in D["indicators"]})
    k = state("w_eixo", "Todas as dimensões", ["Todas as dimensões", *eixos])
    eixo = (st.selectbox("Dimensão", ["Todas as dimensões", *eixos], key=k,
                         help="Só encurta a lista de indicadores abaixo; não filtra os gráficos.")
            if "ind" in show else st.session_state[k])
    # em "Todas as dimensões" a lista segue a ordem dos eixos (1 a 9), mantendo a ordem da configuração dentro de cada um
    pool = sorted((k for k in D["indicators"] if eixo == "Todas as dimensões" or REG[k].axis == eixo),
                  key=lambda k: REG[k].axis)
    k = state("w_ind", pool[0], pool)
    IND = (st.selectbox("Indicador", pool, format_func=lambda k: REG[k].label, key=k,
                        help="Indicador mostrado nos mapas, gráficos, cartões e rankings desta aba.")
           if "ind" in show else st.session_state[k])
    I = REG[IND]
    if "ind" in show:  # ficha curta do indicador: unidade, polaridade e como a Amazônia Legal é calculada
        sem_al = I.agg_note.startswith(("Não calculada", "Sem valor"))  # a Amazônia Legal fica sem valor
        sbinfo(f"<b>Unidade:</b> {I.unit}",
               f"<b>Leitura:</b> {I.polarity_text}" if I.polarity_text else "",
               (f"<b>Amazônia Legal:</b> {I.agg_note[:1].lower() + I.agg_note[1:]}." if not sem_al else
                f"<b>Amazônia Legal:</b> sem valor ({I.agg_note.split(': ', 1)[-1]})."),
               (" ".join(f"{NOME_UF[u]} entra só com a parte na região." for u in PARCIAL) if not sem_al and not al_por_estados() else ""))
    years = data.years_with_data(D, IND)
    k = state("w_ano_modo", MODOS_ANO[0], MODOS_ANO)
    modo_ano = (st.radio("Ano de referência", MODOS_ANO, key=k,
                         help="Mais recente: cada indicador aparece no seu último ano com dado, e a evolução é "
                              "calculada desde o primeiro ano com dado. Ano específico: todos os indicadores no "
                              "ano escolhido. Gráficos de evolução mostram todos os anos nos dois modos.")
                if "ano" in show else st.session_state[k])
    RECENTE = modo_ano == MODOS_ANO[0]
    k = state("w_ano", years[-1], years)
    if "ano" in show and RECENTE:
        YEAR = years[-1]
        sbinfo(f"<b>{REG[IND].label}:</b> {YEAR}, o último ano com dado. Cada indicador usa o seu próprio último ano.")
    elif "ano" in show and len(years) > 1:
        YEAR = st.select_slider("Ano", years, key=k,
                                help="Ano dos mapas, cartões e rankings. Gráficos de evolução mostram todos os anos.")
    else:
        YEAR = years[-1] if RECENTE else st.session_state[k]
        if "ano" in show:
            sbinfo(f"<b>Ano de referência:</b> {YEAR} (único ano com dado).")

    if show & TERRIT:
        grupo(2 if "ind" in show else 1, "Quais territórios",
              "Filtram os <b>estados e municípios</b> dos mapas, rankings e distribuições. Os totais de Brasil, "
              "Amazônia Legal e Grandes Regiões não mudam.")
    k = state("w_recorte", "Amazônia Legal", list(RECORTES))
    recorte = (st.radio("Abrangência", list(RECORTES), format_func=RECORTES.get, horizontal=True, key=k,
                        help=f"Só Amazônia Legal: {len(D['al_ufs'])} estados e {D['n_mun_al']} municípios. "
                             "Brasil inteiro: todos os estados e municípios do país. " + nota_parcial("parcela")
                             + (" Com Brasil inteiro, esse estado aparece com o valor do estado todo." if PARCIAL else ""))
               if "recorte" in show else st.session_state[k])
    AL_ONLY = recorte == "Amazônia Legal"
    ufs_pool = D["al_ufs"] if AL_ONLY else D["ufs"]
    k = state("w_ufs", [], ufs_pool)
    UFS = (st.multiselect("Estados (UF)", ufs_pool, placeholder="Todos", key=k,
                          help="Mostra só esses estados e os municípios deles.") if "uf" in show else [])
    portes = [p[0] for p in PORTES]
    k = state("w_porte", [], portes)
    PORTE = (st.multiselect("Porte do município (habitantes)", portes, placeholder="Todos", key=k,
                            help="Só para municípios: faixa de população (mediana dos anos com dado). "
                                 "Não altera estados.") if "porte" in show else [])
    GRUPOS = {}
    carac = D["carac"]
    if "grupos" in show and carac is not None:
        base = carac[carac.al] if AL_ONLY else carac
        if UFS:
            base = base[base.uf.isin(UFS)]
        with st.expander("Mais filtros de municípios", expanded=bool(st.session_state.get("w_grupos_aberto"))):
            st.caption("Só para municípios. Combinam entre si (e com UF e porte): sobram os que atendem a todos.")
            for col, nome in AGRUPAMENTOS.items():
                pool = sorted(base[col].dropna().unique())
                if col == "rg_imediata" and GRUPOS.get("rg_intermediaria"):
                    pool = sorted(base[base.rg_intermediaria.isin(GRUPOS["rg_intermediaria"])][col].dropna().unique())
                if col == "idhm":
                    pool = [c for c in ORDEM_CLASSES if c in pool]
                k = state(f"w_g_{col}", [], pool)
                sel = st.multiselect(nome, pool, placeholder="Todos", key=k)
                if sel:
                    GRUPOS[col] = sel
            for col, nome in AGRUPAMENTOS_SN.items():  # marcado: só esses municípios; desmarcado: todos
                rotulo = {"fronteira": "Só municípios de fronteira", "sede_imediata": "Só sedes de região imediata"}.get(
                    col, f"Só: {nome.lower()}")
                if st.checkbox(rotulo, key=state(f"w_g2_{col}", False)):
                    GRUPOS[col] = [True]
            st.session_state["w_grupos_aberto"] = bool(GRUPOS)
    if ABA in NOTAS:
        sbinfo(NOTAS[ABA])
    elif escala == "Grande Região":
        st.caption("Grandes Regiões não têm recorte por UF ou porte.")
    st.markdown("---")
    st.caption("SUDAM · PNUD · Instituto Publix\n\nProjeto BRA/21/005")


def year_for(ind: str) -> int:
    """Ano usado para um indicador: o último com dado (modo recente) ou o ano escolhido na barra lateral."""
    return D["latest"].get(ind, YEAR) if RECENTE else YEAR


ANO_TXT = "no ano mais recente de cada indicador" if RECENTE else f"em {YEAR}"


def nome_grupo(col: str) -> str:
    return {**AGRUPAMENTOS, **AGRUPAMENTOS_SN}[col]


def _sn(v):
    return ("sim" if v else "não") if isinstance(v, (bool, np.bool_)) else str(v)


def escopo(level: str, n: int | None = None) -> str:
    """Descreve os territórios que sobram depois dos filtros (ex.: '773 municípios da Amazônia Legal · UF: PA')."""
    plural = {"Município": "municípios", "Estado": "estados", "Grande Região": "Grandes Regiões"}[level]
    if n == 1:
        plural = {"Município": "município", "Estado": "estado", "Grande Região": "Grande Região"}[level]
    qtd = f"{n:,} ".replace(",", ".") if n is not None else ""
    if level == "Grande Região":
        return f"{qtd}{plural}"
    out = f"{qtd}{plural} " + ("da Amazônia Legal" if AL_ONLY else "do Brasil")
    if UFS:
        out += " · UF: " + ", ".join(UFS)
    if PORTE and level == "Município":
        out += " · porte: " + ", ".join(PORTE)
    if level == "Município":
        out += "".join(f" · {nome_grupo(c)}: {', '.join(map(_sn, v))}" for c, v in GRUPOS.items())
    return out


FILTROS_LIMPAVEIS = ("w_recorte", "w_ufs", "w_porte", "w_ano_modo", "w_ano", "w_grupos_aberto")


def limpar_filtros():
    """Volta ao padrão os filtros da barra lateral e os controles da aba aberta (os padrões registrados na execução
    anterior, que desenhou essa aba). O eixo e o indicador escolhidos ficam. Roda antes da nova execução da página."""
    for k in list(st.session_state):
        if k in FILTROS_LIMPAVEIS or str(k).startswith(("w_g_", "w_g2_")):
            del st.session_state[k]
    for k, v in st.session_state.get("_padroes", {}).items():
        st.session_state[k] = list(v) if isinstance(v, list) else v
        st.session_state[f"_pv_{k}"] = st.session_state.get(f"_pv_{k}", 0) + 1  # controles de período: voltam ao padrão


def alterados() -> list[str]:
    """Controles fora do padrão nesta execução: filtros da barra lateral e opções da aba aberta."""
    s = st.session_state
    fora = [k for k, v in PADROES.items() if k in s and s[k] != v]
    if any(v for k, v in s.items() if str(k).startswith(("w_g_", "w_g2_"))):
        fora.append("agrupamentos")
    return fora


def barra_filtros():
    """Topo da aba: cartões com os filtros da barra lateral que valem nela e a ficha resumida do indicador e, abaixo,
    o título da aba com o botão para voltar os filtros ao padrão."""
    global BOTAO_PADRAO
    if not show:
        theme.pagina(ABA)
        return
    itens = [f"Indicador: <b>{I.label}</b>"]
    if "ano" in show:
        itens.append(f"Ano: <b>{YEAR}</b>" + (" (mais recente do indicador)" if RECENTE else ""))
    if "recorte" in show:
        itens.append(f"Abrangência: <b>{RECORTES[recorte]}</b>")
    if "uf" in show:
        itens.append("UF: <b>" + (", ".join(UFS) if UFS else "todas") + "</b>")
    if "porte" in show:
        itens.append("Porte: <b>" + (", ".join(PORTE) if PORTE else "todos") + "</b>")
    if "grupos" in show:
        itens += [f"{nome_grupo(c)}: <b>{', '.join(map(_sn, v))}</b>" for c, v in GRUPOS.items()]
    if PARCIAL and ABA != "Perfil do Território":  # a aba Perfil do Território traz a sua própria nota, conforme a escolha feita nela
        itens.append("◐ " + nota_parcial(modo_parcial(AL_ONLY and "recorte" in show, IND)))
    # dois cartões lado a lado, iguais em todas as abas: filtros aplicados e, quando a aba usa o indicador, a ficha
    # resumida dele
    esc = lambda t: html.escape(str(t).strip())  # noqa: E731
    fixos = [x for x in itens if not x.startswith("◐")]
    notas = [x for x in itens if x.startswith("◐")]
    linhas = ['<div class="ctx"><div class="t">Filtros aplicados</div><div class="it">'
              + "".join(f'<span class="c">{x.replace(": ", " · ", 1)}</span>' for x in fixos)
              + "".join(f'<span class="tx">{x}</span>' for x in notas) + "</div></div>"]
    if "ind" in show:  # unidade, fonte e fórmula, como constam na planilha
        m = D["meta"].get(IND, {})
        sobre = [f'<span class="c">Unidade · <b>{esc(I.unit)}</b></span>']
        if m.get("source"):
            sobre.append(f'<span class="c">Fonte · <b>{esc(m["source"])}</b></span>')
        if m.get("formula"):
            fx = str(m["formula"]).strip()
            if len(fx) > 220:  # fórmulas muito longas: o começo aqui, o texto inteiro na ficha do Sobre o Painel
                fx = fx[:220].rsplit(" ", 1)[0] + "… (texto completo em Sobre o Painel)"
            sobre.append(f'<span class="tx"><b>Fórmula:</b> {esc(fx)}</span>')
        if m.get("note") and m["note"] != "—":  # avisos da planilha (quebra de série, anos ausentes etc.)
            sobre.append(f'<span class="alerta"><b>Atenção:</b> {esc(m["note"])}</span>')
        if I.caveat:  # o que o número conta (ex.: a mesma pessoa em mais de um registro)
            sobre.append(f'<span class="alerta"><b>Atenção:</b> {esc(I.caveat)}.</span>')
        linhas.append('<div class="ctx"><div class="t">Sobre o indicador</div><div class="it">' + "".join(sobre)
                      + "</div></div>")
    st.markdown('<div class="ctxrow">' + "".join(linhas) + "</div>", unsafe_allow_html=True)
    # botão na linha do título; só é desenhado no fim da página (ver o final do script), quando os controles da aba
    # já registraram o padrão deles e dá para saber se algo mudou
    c_tit, c_botao = st.columns([5, 1.25], vertical_alignment="center")
    with c_tit:
        theme.pagina(ABA)
    BOTAO_PADRAO = c_botao.empty()


def snap(level: str, ind: str = IND, year: int | None = None, filt: bool = True, parte: bool | None = None) -> pd.DataFrame:
    """Territórios de um nível com os filtros da barra lateral (filt=False: sem eles). `parte`: usa, nos estados só em
    parte na Amazônia Legal, o valor da parcela na região; por padrão, só quando a abrangência é Amazônia Legal."""
    year = year_for(ind) if year is None else year
    parte = (AL_ONLY and filt) if parte is None else parte
    if not filt:
        return data.snapshot(D, level, ind, year, parte_al=parte)
    return data.snapshot(D, level, ind, year, al_only=AL_ONLY, ufs=UFS or None, portes=PORTE or None,
                         grupos=GRUPOS or None, parte_al=parte)


def value_of(tid: str, ind: str = IND, year: int | None = None) -> float:
    year = year_for(ind) if year is None else year
    s = data.series(D, [tid], ind)
    v = s.loc[s.ano == year, "valor"]
    return float(v.iloc[0]) if len(v) and pd.notna(v.iloc[0]) else float("nan")


def first_valid(tid: str, ind: str = IND, upto: int | None = None):
    upto = year_for(ind) if upto is None else upto
    s = data.series(D, [tid], ind).dropna(subset=["valor"])
    s = s[(s.ano <= upto) & (s.ano >= (data.inicio_comparavel(ind, upto) or 0))]  # quebra de método: só o mesmo trecho
    return (int(s.ano.iloc[0]), float(s.valor.iloc[0])) if len(s) else (None, float("nan"))


def change_since_start(level: str, ind: str = IND, year: int | None = None) -> pd.Series:
    year = year_for(ind) if year is None else year
    d = L[(L.nivel == level) & (L.ind == ind) & L.valor.notna() & (L.ano <= year)].sort_values("ano")
    g = d.groupby("cod", observed=True).valor.agg(["first", "last"])
    return ((g["last"] / g["first"].replace(0, np.nan) - 1) * 100).rename("var")  # base zero: sem variação


def change(v: float, v0: float, ik=None) -> float:
    """Diferença de v0 até v na medida do indicador: p.p. para proporções, pontos para índices, % nos demais
    (indefinida quando falta dado ou, na variação %, quando o valor inicial é zero)."""
    return (ik or I).diff(v, v0)


def base_quase_nula(v0: float, valores, ik=None) -> bool:
    """Variação % que só infla: o valor inicial é quase nulo perto do resto da série (menos de 10% da mediana), como
    a despesa em P&D de 2015, quando um só município declarava gasto. O cartão mostra o motivo no lugar do número."""
    vs = pd.Series(valores, dtype=float).dropna()
    med = vs.median() if len(vs) > 2 else float("nan")
    return (ik or I).delta == "pct" and not fmt.isna(v0) and med > 0 and 0 < v0 < 0.1 * med


def aviso_base(y0) -> str:
    return f"valor de {y0} quase nulo perto do resto da série: a variação % não diz nada"


SIT_CSS = {1: "up", -1: "down", 0: "neutro"}  # verde = melhora, vermelho = piora, sem cor = sem polaridade


def arrow(v: float, ik=None) -> str:
    """Seta com a direção da mudança e cor da situação, conforme a polaridade do indicador."""
    ik = ik or I
    if fmt.isna(v):
        return "—"
    r = round(v, ik.diff_decimals)
    seta = "▲" if r > 0 else "▼" if r < 0 else "="
    return f'<span class="{SIT_CSS[ik.situacao(v)]}">{seta} <span class="nw">{ik.fmt_diff(v)}</span></span>'


def grid(keys: list[str], n: int = 4):
    """Distribui itens em linhas de n colunas."""
    for i in range(0, len(keys), n):
        yield from zip(st.columns(n), keys[i:i + n])


def escolhe_eixo(key: str, rotulo: str = "Dimensão", todos: bool = False, container=st) -> str:
    """Seletor de eixo para as seções que listam vários indicadores (com mais de 200 indicadores, mostrar todos de
    uma vez fica lento e longo demais). Começa no eixo do indicador escolhido na barra lateral."""
    ops = (["Todas as dimensões"] if todos else []) + eixos
    # acompanha o indicador da barra lateral: quando ele muda, o seletor volta para o eixo dele
    marca = f"_ind_de_{key}"
    if st.session_state.get(marca) != IND:
        st.session_state[key] = REG[IND].axis
        st.session_state[marca] = IND
    return container.selectbox(rotulo, ops, key=state(key, REG[IND].axis, ops),
                               format_func=lambda e: e if e == "Todas as dimensões" else
                               f"{e} ({sum(REG[k].axis == e for k in D['indicators'])})")


def do_eixo(eixo_nome: str) -> list[str]:
    return [k for k in D["indicators"] if eixo_nome == "Todas as dimensões" or REG[k].axis == eixo_nome]


def extremos_txt(df: pd.DataFrame, ik=None, nome: str = "") -> str:
    """'Maior: X (v) · menor: Y (v)' para a leitura automática dos gráficos."""
    ik = ik or I
    d = df.dropna(subset=["valor"])
    if len(d) < 2:
        return ""
    mx, mn = d.loc[d.valor.idxmax()], d.loc[d.valor.idxmin()]
    v_mx, v_mn = ik.fmt_col([mx.valor, mn.valor])  # os dois na mesma escala
    return f"Maior valor{nome}: <b>{mx.label}</b> ({v_mx}); menor: <b>{mn.label}</b> ({v_mn})."


COR_TXT = {1: "", -1: " Aqui, valor mais alto é situação pior: o verde mais escuro indica o pior resultado.", 0: ""}


def cor_estados(n: int) -> str:
    """Legenda das cores no subtítulo do mapa de estados: faixas com 5 ou mais; com menos, um tom por estado."""
    if n >= 5:
        return "cor = faixa do estado (grupos de tamanho parecido, do menor ao maior valor)"
    return "cor = um tom por estado, do menor ao maior valor" if n > 1 else "o estado filtrado no mapa"


class _SecaoAusente:
    """Seção de abas que não se aplica ao território escolhido: o bloco dela não roda e nada aparece."""
    open = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


SECAO_AUSENTE = _SecaoAusente()


def auto_padrao(key: str, default, *contexto) -> str:
    """Controle cujo padrão depende do indicador (ou de outro contexto): volta ao padrão quando o contexto muda, e o
    valor padrão fica registrado para o botão "Voltar ao padrão"."""
    marca = f"_auto_{key}"
    ctx = (IND, *contexto)
    if st.session_state.get(marca) != ctx:
        st.session_state[key] = default
        st.session_state[marca] = ctx
    return state(key, default)


def periodo(sr: pd.DataFrame, chave: str, container=None) -> pd.DataFrame:
    """Controle "Período": faixa de anos que os gráficos de evolução mostram (o índice base 100 e as variações passam
    a contar a partir do primeiro ano escolhido). Começa no período todo; volta a ele quando o indicador muda ou quando
    o período guardado não existe mais nos anos com dado.
    A escolha fica guardada em st.session_state[chave] (uma tupla); o controle em si usa a chave "wp_<chave>_<versão>" e recebe a
    escolha como `value`, porque uma faixa de anos precisa de um `value` em tupla para ser uma faixa."""
    container = container or st
    anos = sorted(int(a) for a in sr.dropna(subset=["valor"]).ano.unique())
    if len(anos) == 1:
        container.caption(f"Único ano disponível: {anos[0]}. Não há evolução temporal para comparar.")
    if len(anos) < 3:
        return sr
    padrao = (anos[0], anos[-1])
    # a chave do controle muda a cada reinício (_pv_): o navegador guarda o valor de um controle com a mesma chave e as
    # mesmas opções, e apagar o estado no servidor não o faz voltar ao período todo; com chave nova ele nasce no padrão
    ver = f"_pv_{chave}"
    if st.session_state.get(f"_per_{chave}") != IND:  # outro indicador: volta ao período todo
        st.session_state[chave] = padrao
        st.session_state[ver] = st.session_state.get(ver, 0) + 1
        st.session_state[f"_per_{chave}"] = IND
    v = st.session_state.get(chave, padrao)
    if not (isinstance(v, (tuple, list)) and len(v) == 2 and v[0] in anos and v[1] in anos and v[0] < v[1]):
        v = padrao
        st.session_state[ver] = st.session_state.get(ver, 0) + 1
    wkey = f"wp_{chave}_{st.session_state.get(ver, 0)}"
    PADROES[chave] = padrao
    ini, fim = container.select_slider("Período", options=anos, value=tuple(v), key=wkey,
                                       help="Escolha os anos que o gráfico mostra. O índice (base 100) e as variações "
                                            "passam a contar a partir do primeiro ano escolhido.")
    st.session_state[chave] = (ini, fim)
    return sr[(sr.ano >= ini) & (sr.ano <= fim)]


def sem_latex(t) -> str:
    """Texto para markdown do Streamlit, que lê o trecho entre dois "$" como fórmula: "US$ 6,85 ... US$ 2,15" virava
    LaTeX. Com o "$" escapado, aparece como está."""
    return str(t).replace("$", r"\$")


def junta_nomes(nomes: list[str]) -> str:
    """'A', 'A e B', 'A, B e C'."""
    return nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1] if nomes else ""


def faixas_anos(anos, ik: data.Indicator) -> str:
    """Anos em faixas contínuas: '2015 a 2021 e 2024 a 2026' (ano parcial com o seu rótulo, ex.: 'set./2026')."""
    ys = sorted({int(a) for a in anos})
    faixas, ini = [], 0
    for k in range(1, len(ys) + 1):
        if k == len(ys) or ys[k] != ys[k - 1] + 1:
            faixas.append(ik.ano(ys[ini]) if k - ini == 1 else f"{ik.ano(ys[ini])} a {ik.ano(ys[k - 1])}")
            ini = k
    return junta_nomes(faixas) or "—"


URL_RE = re.compile(r"(?:https?|ftp)://[^\s;|()]+[^\s;|().,]")


def _rotulo_link(u: str) -> str:
    """Nome curto de um link: o endereço sem 'https://' e 'www.' e, se for longo, o site e o fim do caminho."""
    s = re.sub(r"^\w+://(www\.)?", "", u).rstrip("/")
    if len(s) <= 40:
        return s
    site, _, resto = s.partition("/")
    fim = resto.rsplit("/", 1)[-1].split("?")[0]
    return f"{site}/…/{fim[:24]}" if fim else site


def fonte_md(fonte: str, tabela: str, link: str) -> str:
    """A linha 'Fonte' da ficha, em markdown, com os links clicáveis. Um link: o nome da tabela é o link (como sempre
    foi). Vários links, um por tabela e na mesma ordem (ex.: "Tabela 6579; Tabela 4709"): cada tabela vira o seu link.
    Nos demais casos (links com comentários, ordem diferente da das tabelas), as tabelas vão como texto e cada link
    aparece com um nome curto, mantendo os comentários da planilha."""
    urls = URL_RE.findall(link or "")
    extra = re.sub(r"[\s;,|]+", "", URL_RE.sub("", link or ""))  # texto além dos links e separadores
    tabelas = [t.strip() for t in (tabela or "").split(";") if t.strip()]
    if not urls:
        return f"{fonte} ({tabela})" if tabela and tabela != "—" else fonte
    if not extra and len(urls) == 1:
        return f"{fonte} ([{tabela or _rotulo_link(urls[0])}]({urls[0]}))"
    if not extra and len(tabelas) == len(urls):
        return f"{fonte} (" + "; ".join(f"[{t}]({u})" for t, u in zip(tabelas, urls)) + ")"
    texto = re.sub(r"\s*\n\s*", "; ", (link or "").strip())
    texto = URL_RE.sub(lambda r: f"[{_rotulo_link(r.group(0))}]({r.group(0)})", texto)
    return f"{fonte} ({tabela}: {texto})" if tabela and tabela != "—" else f"{fonte} ({texto})"


def aviso_lacunas(anos: set) -> str:
    """Nota sob o gráfico de linhas: com só 2 anos com dado, o eixo mostra apenas eles; com mais, explica o pontilhado."""
    if len(anos) == 2:
        return "Só 2 anos com dado: " + junta_nomes([str(a) for a in sorted(anos)]) + "."
    falt = sorted(set(range(min(anos), max(anos) + 1)) - anos) if anos else []
    return "Trecho pontilhado: sem dado em " + junta_nomes([str(a) for a in falt]) + "." if falt else ""


def notas_linha(anos: set, valor: bool, ind: str = IND) -> list[str]:
    """Notas sob um gráfico de linhas: os anos sem dado (trecho pontilhado) e, no modo valor, o ano de outra fonte
    (ex.: Censo 2022 entre estimativas), que o gráfico desenha à parte, fora da linha (ver charts.lines)."""
    anos = set(anos)
    f = REG[ind].year_source
    fonte = f if valor and f and f[0] in anos else ()
    if fonte:  # fora da linha: para ela, é um ano sem dado
        anos.discard(fonte[0])
    notas = [aviso_lacunas(anos)]
    if fonte:
        notas.append(f"◆ Em {fonte[0]}, o ponto em tom mais claro é {fonte[2]}. Por ser de outra fonte, fica fora da "
                     "linha e não entra no índice nem nas variações.")
    return [n for n in notas if n]


def sem_evolucao(ind: str = IND) -> bool:
    """Quebra de método sem dois anos comparáveis (ex.: favelas, só 2022): não há índice nem variação para mostrar."""
    anos = [int(a) for a in data.years_with_data(D, ind)]
    ini = data.inicio_comparavel(ind, anos[-1]) if anos else None
    return bool(ini) and sum(a >= ini for a in anos) < 2


def trecho_comparavel(sr: pd.DataFrame, ind: str = IND) -> tuple[pd.DataFrame, str]:
    """Para o índice e as variações de uma série: só os anos comparáveis com o último ano com dado (quebra de método,
    ver data.QUEBRAS), e o aviso para pôr sob o gráfico ("" quando a série inteira se compara)."""
    anos = sr.dropna(subset=["valor"]).ano
    ini = data.inicio_comparavel(ind, int(anos.max())) if len(anos) else None
    if not ini or not (anos < ini).any():
        return sr, ""
    sc = sr[sr.ano >= ini]
    anos_c = sc.dropna(subset=["valor"]).ano
    return sc, (f"⚠ Quebra de método em {ini}: {data.motivo_quebra(ind, ini)}. "
                + ("Por isso, não há índice nem variação para este indicador." if anos_c.nunique() < 2 else
                   f"O valor mostra a série inteira; o índice e as variações usam só {int(anos_c.min())} em diante."))


def so_estadual(ind: str) -> bool:
    """Indicador sem dado municipal (vem só por estado, região e Brasil)."""
    return "Município" not in D["meta"].get(ind, {}).get("levels", ["Município"])


def map_view(level: str, height: int = 640, width: int = 650):
    """Centro e zoom que enquadram o recorte inteiro no quadro do mapa (altura e largura em pixels, aproximadas):
    a Amazônia Legal (de -74° a -44° de longitude) ou o Brasil todo (de -74° a -34°)."""
    graus_px = 1.5125  # pixels por grau de latitude/longitude em zoom 0 (vezes 2^zoom)
    if AL_ONLY and level != "Grande Região":  # as Grandes Regiões cobrem o país todo: enquadram o Brasil inteiro
        lon, lat, centro, teto, nome = 31, 24, (-8.0, -59.0), 3.4, (-12.5, -42.5)
    else:
        # a latitude pesa mais (projeção Mercator); o nome fica no meio do país, com contorno branco
        lon, lat, centro, teto, nome = 41, 42, (-15.3, -54.0), 3.4, (-17.8, -50.5)
    zoom = min(teto, np.log2(.95 * width / (lon * graus_px)), np.log2(.95 * height / (lat * graus_px)))
    return dict(zoom=round(float(zoom), 2), center=centro, brasil=nome)


# =========================================================================== #
# 1. VISÃO GERAL
# =========================================================================== #
with T["Visão Geral"]:
    if T["Visão Geral"].open:
        barra_filtros()

        v_br, v_al = value_of(BRASIL), value_of(AMZ)
        y0, b0 = first_valid(AMZ)
        var_al = change(v_al, b0) if y0 and y0 < YEAR else float("nan")
        s_amz = data.series(D, [AMZ], IND).dropna(subset=["valor"])
        base_nula = bool(y0) and base_quase_nula(b0, s_amz[s_amz.ano.between(y0, YEAR)].valor)
        if base_nula or I.no_change:
            var_al = float("nan")
        muni = snap("Município")
        SO_UF = so_estadual(IND)  # sem municípios: os cartões, o mapa e o ranking usam os estados
        share = v_al / v_br * 100 if I.additive and v_br else float("nan")
        ratio = v_al / v_br * 100 if not I.additive and v_br else float("nan")
        dif_br = I.diff(v_al, v_br)  # proporções e índices: diferença em p.p. ou pontos

        if SO_UF:
            est_vg = snap("Estado")
            theme.title(f"{I.label} em {YEAR}: Brasil, Amazônia Legal e estados extremos",
                        "Este indicador só existe por estado (não há dado por município). Os quatro primeiros cartões "
                        f"são totais fixos; maior e menor estado saem dos {escopo('Estado', len(est_vg))}.")
        elif len(muni) and charts.binario(muni):  # sim/não: os dois últimos cartões contam quem tem e quem não tem
            theme.title(f"{I.label} em {YEAR}: Brasil, Amazônia Legal e municípios com e sem o item",
                        f"Os quatro primeiros cartões são totais fixos; os dois últimos contam os "
                        f"{escopo('Município', len(muni))}.")
        else:
            theme.title(f"{I.label} em {YEAR}: Brasil, Amazônia Legal e municípios extremos",
                        f"Os quatro primeiros cartões são totais fixos; maior e menor município saem dos "
                        f"{escopo('Município', len(muni))}.")
        c = st.columns(6)
        # maior e menor coloridos pela polaridade: destaque = melhor situação, vermelho = pior, neutro sem polaridade
        COR_MAIOR = {1: "hi", -1: "lo"}.get(I.polarity, "")
        COR_MENOR = {1: "lo", -1: "hi"}.get(I.polarity, "")
        sem_br = fmt.isna(v_br)  # alguns indicadores não têm total nacional
        c[0].markdown(theme.kpi("Brasil", I.fmt(v_br), "sem dado nacional para este indicador" if sem_br
                                else f"{I.label} · {I.ano(YEAR)}", "BR"), unsafe_allow_html=True)
        c[1].markdown(theme.kpi("Amazônia Legal", I.fmt(v_al), f"{I.label} · {I.ano(YEAR)}", "AL", "hi"),
                      unsafe_allow_html=True)
        if not I.additive and I.delta != "pct":
            c[2].markdown(theme.kpi("Diferença para o Brasil", arrow(dif_br),
                                    "sem total nacional para comparar" if sem_br
                                    else f"Amazônia Legal menos Brasil, em {I.delta_unit}", "Δ"), unsafe_allow_html=True)
        else:
            c[2].markdown(theme.kpi("Participação no Brasil" if I.additive else "Relação com o Brasil",
                                    fmt.pct(share if I.additive else ratio),
                                    "sem total nacional para comparar" if sem_br
                                    else "da Amazônia Legal no total nacional" if I.additive else "AL ÷ Brasil", "%"),
                          unsafe_allow_html=True)
        ini_cmp = data.inicio_comparavel(IND, YEAR)  # quebra de método: a variação só parte do mesmo trecho
        if y0 == YEAR or base_nula or I.no_change:  # nada antes do ano exibido, base ~zero ou série que não se compara
            c[3].markdown(theme.kpi("Variação no período", "—", f"não comparável: {I.no_change}" if I.no_change
                                    else aviso_base(y0) if base_nula
                                    else data.motivo_quebra(IND, YEAR) if ini_cmp else "sem ano anterior para comparar", "Δ"),
                          unsafe_allow_html=True)
        else:
            sub_var = f"Amazônia Legal, de {y0} a {YEAR}" if y0 else "Amazônia Legal"
            if y0 and ini_cmp:
                sub_var += f" ({data.trecho_quebra(IND)})"
            c[3].markdown(theme.kpi("Variação desde " + (str(y0) if y0 else "—"), arrow(var_al), sub_var, "Δ"),
                          unsafe_allow_html=True)
        if len(muni):
            top, bot = muni.loc[muni.valor.idxmax()], muni.loc[muni.valor.idxmin()]
            # posição entre todos os municípios da abrangência (Amazônia Legal ou Brasil), mesmo com UF, porte ou
            # agrupamentos filtrados: 1º = maior valor
            uni = data.snapshot(D, "Município", IND, year_for(IND), al_only=AL_ONLY)
            onde = "da Amazônia Legal" if AL_ONLY else "do Brasil"

            def posicao(v: float) -> str:
                p, emp = data.position(uni.valor, v, 0)
                return f"{'=' if emp > 1 else ''}{p}º entre os {len(uni):,} municípios {onde}".replace(",", ".")

            n0 = int((muni.valor == 0).sum())
            if not charts.binario(muni):  # no sim/não, "maior município" é um entre centenas empatados
                c[4].markdown(theme.kpi("Maior município", I.fmt(top.valor), f"{top.label} · {posicao(top.valor)}", "▲",
                                        COR_MAIOR), unsafe_allow_html=True)
            if charts.binario(muni):  # sim/não por município: o que importa é quantos têm o item
                n1 = len(muni) - n0
                c[4].markdown(theme.kpi("Municípios com o item", f"{n1:,}".replace(",", "."),
                                        f"{fmt.pct(n1 / len(muni) * 100)} dos " + f"{len(muni):,}".replace(",", ".")
                                        + " municípios filtrados", "▲", COR_MAIOR), unsafe_allow_html=True)
                c[5].markdown(theme.kpi("Municípios sem o item", f"{n0:,}".replace(",", "."),
                                        f"{fmt.pct(n0 / len(muni) * 100)} dos municípios filtrados", "▼", COR_MENOR),
                              unsafe_allow_html=True)
            elif charts.esparso(muni):  # a maioria tem zero: o "menor" seria um entre milhares empatados
                c[5].markdown(theme.kpi("Municípios com zero", f"{n0:,}".replace(",", "."),
                                        f"de {len(muni):,}".replace(",", ".")
                                        + f" · {fmt.pct(n0 / len(muni) * 100)} dos municípios filtrados", "0", COR_MENOR),
                              unsafe_allow_html=True)
            else:
                c[5].markdown(theme.kpi("Menor município", I.fmt(bot.valor), f"{bot.label} · {posicao(bot.valor)}", "▼", COR_MENOR),
                              unsafe_allow_html=True)
            if 0 < n0 <= .05 * len(muni) and not charts.binario(muni):  # zero em muitos municípios é padrão do indicador (ex.: sim/não), não lacuna
                st.caption(f"⚠ {n0:,} município(s) com valor zero entre os {len(muni):,}".replace(",", ".")
                           + ". Pode ser ausência de registro e não valor real; confira na fonte antes de interpretar.")
        elif SO_UF and len(est_vg):
            top, bot = est_vg.loc[est_vg.valor.idxmax()], est_vg.loc[est_vg.valor.idxmin()]
            uni_e = data.snapshot(D, "Estado", IND, year_for(IND), al_only=AL_ONLY)
            onde_e = "da Amazônia Legal" if AL_ONLY else "do Brasil"

            def posicao_e(v: float) -> str:
                p, emp = data.position(uni_e.valor, v, 0)
                return f"{'=' if emp > 1 else ''}{p}º entre os {len(uni_e)} estados {onde_e}"

            c[4].markdown(theme.kpi("Maior estado", I.fmt(top.valor), f"{top.label} · {posicao_e(top.valor)}", "▲", COR_MAIOR),
                          unsafe_allow_html=True)
            c[5].markdown(theme.kpi("Menor estado", I.fmt(bot.valor), f"{bot.label} · {posicao_e(bot.valor)}", "▼", COR_MENOR),
                          unsafe_allow_html=True)
        if fmt.isna(v_al):  # sempre diz por que o cartão da Amazônia Legal está vazio
            nota = I.agg_note if I.agg_note.startswith(("Não calculada", "Sem valor")) else (
                f"Amazônia Legal sem valor em {YEAR}: poucos municípios com dado neste ano")
            st.caption(f"ℹ {nota}.")
        if PARCIAL:
            st.caption(nota_al())
        # leitura dos cartões: Amazônia Legal frente ao Brasil e mudança no período
        partes = []
        if not fmt.isna(v_al) and not sem_br:
            if I.additive:
                partes.append(f"A Amazônia Legal reúne <b>{fmt.pct(share)}</b> do total do Brasil")
            elif I.delta != "pct":
                d_br = I.diff(v_al, v_br)
                sit = {1: ", situação melhor que a do país", -1: ", situação pior que a do país"}.get(I.situacao(d_br), "")
                partes.append(f"A Amazônia Legal está <b>{I.fmt_diff(abs(d_br)).lstrip('+')}"
                              f" {'acima' if d_br > 0 else 'abaixo'}</b> do Brasil{sit}" if round(d_br, I.diff_decimals)
                              else "A Amazônia Legal está praticamente igual ao Brasil")
            else:
                sit = {1: ", situação melhor que a do país", -1: ", situação pior que a do país"}.get(
                    I.situacao(v_al - v_br), "")
                partes.append(f"O valor da Amazônia Legal equivale a <b>{fmt.pct(ratio)}</b> do valor do Brasil{sit}")
        if not fmt.isna(var_al):
            partes.append(f"desde {y0}, ela variou {arrow(var_al)}")
        theme.como_ler("os cartões de Brasil e Amazônia Legal mostram os totais; o terceiro compara os dois; o quarto, "
                       "quanto a Amazônia Legal mudou no período; os dois últimos, "
                       + ("os extremos entre os estados filtrados." if SO_UF else
                          "quantos municípios filtrados têm e quantos não têm o item." if len(muni) and charts.binario(muni)
                          else "os extremos entre os municípios filtrados (passe o mouse para ver a posição)."),
                       (" e ".join(partes) + ".") if partes else "")

        if SO_UF:
            if est_vg.empty:
                st.warning("Sem estados com dado para os filtros selecionados.")
            else:
                a, b = st.columns([1.15, 1])
                with a:
                    theme.title(f"{I.label} por estado", f"{YEAR} · {escopo('Estado', len(est_vg))} · "
                                + cor_estados(len(est_vg)))
                    plot(charts.choropleth(est_vg, I, "Estado", **map_view("Estado", 440, 520), height=440,
                                           al_parcial=tuple(PARCIAL) if AL_ONLY else (), legenda=0.82), "ov_map")
                with b:
                    theme.title(f"{I.label} por estado, do maior para o menor",
                                f"{YEAR} · " + (f"15 maiores entre os {escopo('Estado', len(est_vg))}" if len(est_vg) > 15
                                                else escopo("Estado", len(est_vg))))
                    plot(charts.hbar(est_vg, I, 15, height=420), "ov_states")
                if PARCIAL and set(PARCIAL) & set(est_vg.uf):
                    st.caption("◐ " + nota_parcial("inteiro"))
                theme.como_ler("este indicador só existe por estado. No mapa, "
                               + ("estados da mesma cor estão na mesma faixa (mais escura = valor maior)"
                                  if len(est_vg) >= 5 else "quanto mais escura a cor, maior o valor")
                               + COR_TXT[I.polarity].replace(" Aqui", "; aqui")
                               + "; nas barras, os estados em ordem de valor.", extremos_txt(est_vg))
        elif muni.empty:
            st.warning("Sem municípios com dado para os filtros selecionados.")
        else:
            a, b, c3 = st.columns([1.15, 1, 1])
            with a:
                st_df = snap("Estado")
                theme.title(f"{I.label} por estado", f"{YEAR} · {escopo('Estado', len(st_df))} · "
                            + cor_estados(len(st_df)))
                if st_df.empty:
                    st.info("Os estados filtrados não têm valor estadual neste ano.")
                else:
                    plot(charts.choropleth(st_df, I, "Estado", **map_view("Estado", 440, 430), height=440,
                                           al_parcial=tuple(PARCIAL) if AL_ONLY else (), legenda=0.78), "ov_map")
                    if PARCIAL and set(PARCIAL) & set(st_df.uf):
                        st.caption("◐ " + nota_parcial(modo_parcial(AL_ONLY, IND)))
                    theme.como_ler(("estados da mesma cor estão na mesma faixa de valores; quanto mais escura, maior o "
                                    "valor." if len(st_df) >= 5 else "quanto mais escura a cor, maior o valor.")
                                   + COR_TXT[I.polarity], extremos_txt(st_df))
            with b:
                # maioria com zero (ex.: garimpo, açaí): o gráfico mostra só quem tem valor; os zeros viram uma nota
                zeros = muni.valor == 0
                so_pos = charts.esparso(muni) and (~zeros).sum() >= 5 and not charts.binario(muni)
                hist = muni[~zeros] if so_pos else muni
                theme.title((f"{I.label}: municípios com e sem o item" if charts.binario(muni) else
                             f"Distribuição dos municípios por {charts.low(I.label)}")
                            + (" (só os que têm valor acima de zero)" if so_pos else ""),
                            f"{YEAR} · {escopo('Município', len(hist))} · cada barra conta os municípios de um "
                            "intervalo de valores; tracejado = mediana" + ("" if I.additive or sem_br else " e Brasil"))
                if charts.binario(muni):  # sim/não: duas barras não dizem nada além da contagem
                    n1 = int((~zeros).sum())
                    st.markdown(theme.kpi("Têm o item", fmt.pct(n1 / len(muni) * 100),
                                          f"{n1:,} de {len(muni):,} municípios".replace(",", "."), "✓", "hi")
                                + theme.kpi("Não têm", fmt.pct((len(muni) - n1) / len(muni) * 100),
                                            f"{len(muni) - n1:,} municípios".replace(",", "."), "✗", "lo"),
                                unsafe_allow_html=True)
                    st.caption("Indicador do tipo sim/não por município: no lugar da distribuição, a proporção de "
                               "municípios com e sem o item. Veja quais são no Mapa e Ranking.")
                else:
                    pode_h = bool((hist.valor > 0).all())
                    log_h = st.checkbox("Escala logarítmica", disabled=not pode_h, key=auto_padrao("w_vg_hlog", bool(I.log)),
                                        help="Com poucos municípios muito grandes e a maioria pequena, a escala logarítmica "
                                             "separa melhor as barras. Só vale com valores acima de zero.") and pode_h
                    plot(charts.histogram(hist, I, log_h, None if I.additive or sem_br else ("Brasil", v_br), height=420), "ov_hist")
                    acima = ("" if I.additive or sem_br else
                             f" {fmt.pct((hist.valor > v_br).mean() * 100)} deles estão acima do valor do Brasil.")
                    theme.como_ler("cada barra conta quantos municípios têm valores naquele intervalo: barras altas são "
                                   "os valores mais comuns. A linha tracejada é a mediana, o município do meio.",
                                   f"Metade dos municípios tem até <b>{I.fmt(hist.valor.median())}</b>.{acima}")
                if so_pos:
                    st.caption(f"{int(zeros.sum()):,} dos {len(muni):,} municípios têm zero e ficaram fora do gráfico."
                               .replace(",", "."))
            with c3:
                if charts.binario(muni):  # todos os que têm o item empatam: não há "5 maiores"
                    theme.title(f"{I.label}: quais municípios têm", f"{YEAR} · entre os {escopo('Município', len(muni))}")
                    st.info("Indicador sim/não: todos os municípios que têm o item empatam, então não há \"5 maiores\". "
                            "O mapa da aba Mapa e Ranking mostra quais são, e o gráfico por UF abaixo mostra quantos há "
                            "em cada estado.")
                else:
                    tops = ["5 maiores", "5 menores", "10 maiores", "10 menores"]
                    top_sel = st.selectbox("Mostrar", tops, key=state("w_vg_top", tops[0], tops),
                                           help="Os municípios com os maiores ou os menores valores, entre os filtrados.")
                    n_top, maiores = int(top_sel.split()[0]), "maiores" in top_sel
                    theme.title(f"{n_top} municípios com {'maior' if maiores else 'menor'} valor de {charts.low(I.label)}",
                                f"{YEAR} · entre os {escopo('Município', len(muni))}")
                    t5 = muni.nlargest(n_top, "valor") if maiores else muni.nsmallest(n_top, "valor")
                    plot(charts.hbar(t5, I, n_top, ascending=not maiores, height=360 if n_top == 5 else 440), "ov_top5")
                    if not I.additive and D["pop_col"]:  # taxa: município muito pequeno tem valor extremo por poucos casos
                        pops = data.snapshot(D, "Município", D["pop_col"], D["latest"][D["pop_col"]]).set_index("cod").valor
                        pequenos = int((t5.cod.map(pops) < 10_000).sum())
                        if pequenos >= .6 * n_top:
                            st.caption(f"⚠ {pequenos} dos {n_top} têm menos de 10 mil habitantes. Em taxas, municípios "
                                       "pequenos mudam muito de um ano para outro (poucos casos pesam muito); veja também "
                                       "a mediana e o mapa.")
                    tot = muni.valor.sum() if I.additive else None
                    if tot and maiores:
                        st.caption(f"Os {n_top} maiores concentram **{fmt.pct(t5.valor.sum() / tot * 100)}** do total dos "
                                   f"{fmt.num(len(muni), 0)} municípios filtrados.")

        if SO_UF or not muni.empty:
            st.markdown("---")
            left, right = st.columns([1.3, 1])
            with left:
                regs = data.territories(D, "Grande Região")
                sr = data.series(D, [BRASIL, AMZ, *regs.tid], IND)
                tem = set(sr.loc[sr.valor.notna(), "tid"])  # só o que existe para este indicador
                nome_de = {BRASIL: "Brasil", AMZ: "Amazônia Legal", **dict(zip(regs.tid, regs.label))}
                opcoes = [nome_de[t] for t in (BRASIL, AMZ, *regs.tid) if t in tem]
                padrao = [n for n in ("Amazônia Legal", "Brasil") if n in opcoes][:1]
                # chips clicáveis: só a Amazônia Legal já vem marcada (o Brasil, se não houver AL); as Grandes Regiões entram com um clique.
                # Quando as opções mudam (outro indicador), mantém o que ainda existe ou volta ao padrão.
                if st.session_state.get("w_vg_opcoes") != opcoes:
                    st.session_state["w_vg_recortes"] = [x for x in st.session_state.get("w_vg_recortes", padrao)
                                                         if x in opcoes] or padrao
                    st.session_state["w_vg_opcoes"] = opcoes
                PADROES["w_vg_recortes"] = padrao  # "Voltar ao padrão" volta só à Amazônia Legal
                escolha = st.pills("Clique para incluir ou tirar recortes do gráfico", opcoes, selection_mode="multi",
                                   key="w_vg_recortes") if opcoes else []
                # medida do gráfico (índice ou valor) e rótulos nos pontos
                c_med, c_rot = st.columns([1.6, 1], vertical_alignment="center")
                medidas_vg = ["Valor"] if len(years) == 1 or sem_evolucao() else ["Valor", "Índice (base 100)"]
                med_vg = c_med.radio("Medida", medidas_vg, horizontal=True, key=state("w_vg_med", medidas_vg[0], medidas_vg),
                                     help="Índice: todas as linhas começam em 100, para comparar o ritmo de territórios de "
                                          "tamanhos diferentes. Valor: o número publicado (unidade: " + charts.low(I.unit) + ").")
                rot_vg = c_rot.checkbox("Mostrar valores nos pontos", key=state("w_vg_rot", True),
                                        help="Escreve o valor de cada ponto no gráfico (com 3 recortes ou mais, só o primeiro e "
                                             "o último ano de cada linha). Passar o mouse mostra o valor de qualquer ano.")
                valor_vg = med_vg == "Valor"
                sr = periodo(sr, "w_per_vg")
                sr_idx, aviso_q = trecho_comparavel(sr)  # o índice só usa anos comparáveis
                quem = ("sem série" if not opcoes else "nenhum recorte escolhido" if not escolha
                        else escolha[0] if len(escolha) == 1 else ", ".join(escolha[:-1]) + " e " + escolha[-1])
                theme.title(f"{'Valores' if len(years) == 1 else 'Evolução'} de {charts.low(I.label)}: {quem}",
                            ("O valor de cada recorte ano a ano (unidade: " + charts.low(I.unit) + ")." if valor_vg else
                             "Índice: base 100 = primeiro ano com valor diferente de zero. Mostra quem cresceu mais, não o tamanho."),
                            fixo=True)
                if not escolha:
                    st.info("Escolha ao menos um recorte acima para ver a evolução.")
                else:
                    sr_v = sr[sr.tid.map(nome_de).isin(escolha)]
                    sr_vi = sr_idx[sr_idx.tid.map(nome_de).isin(escolha)]
                    ult_v = sr_v.dropna(subset=["valor"]).groupby("tid").valor.last()
                    log_vg = bool(valor_vg and len(ult_v) > 1 and (sr_v.valor.dropna() > 0).all()
                                  and ult_v.max() > 20 * ult_v.min())  # tamanhos muito diferentes: escala logarítmica
                    plot(charts.lines(sr_v if valor_vg else sr_vi, I, "valor" if valor_vg else "indice", log=log_vg, height=380 if rot_vg else 360,
                                      rotulos=rot_vg,
                                      # os dois recortes principais em verdes bem distintos; as regiões, em outras cores
                                      cores={"Amazônia Legal": theme.INK, "Brasil": "#6CC24A",
                                             **{n: c for n, c in zip(regs.label, [theme.ORANGE, theme.BLUE, "#D49A12",
                                                                                   theme.BROWN, "#8E9A93"])}},
                                      tracejado=("Brasil",), grossas=("Amazônia Legal", "Brasil")), "ov_line")
                    for nota in notas_linha(set(sr_v.dropna(subset=["valor"]).ano.astype(int)), valor_vg):
                        st.caption(nota)
                    if aviso_q:
                        st.caption(aviso_q)
                    if valor_vg:
                        tr_v = sr_v.dropna(subset=["valor"]).sort_values("ano")
                        fim_v, ini_v = tr_v.groupby("tid").tail(1), tr_v.groupby("tid").first()
                        frases = [f"{nome_de[r.tid]}: <b>{I.fmt(r.valor)}</b> em {int(r.ano)} "
                                  f"(<b>{I.fmt(ini_v.loc[r.tid, 'valor'])}</b> em {int(ini_v.loc[r.tid, 'ano'])})"
                                  for r in fim_v.itertuples()
                                  if nome_de[r.tid] in ("Amazônia Legal", "Brasil") or len(fim_v) <= 3]
                        theme.como_ler(f"cada linha é o valor publicado ano a ano (unidade: {charts.low(I.unit)}); quanto mais "
                                       "alta, maior o valor."
                                       + (" A escala é logarítmica porque os tamanhos são muito diferentes: cada faixa do "
                                          "eixo multiplica o valor." if log_vg else ""),
                                       " · ".join(frases) + "." if frases else "")
                    else:
                        tr_v = charts.transform(sr_vi, "indice", I).dropna(subset=["y"])
                        fim_v = tr_v.sort_values("ano").groupby("tid").tail(1)
                        ini_v = tr_v.sort_values("ano").groupby("tid").ano.first()
                        frases = [f"{nome_de[r.tid]}: <b>{'+' if r.y >= 100 else '−'}{fmt.num(abs(r.y - 100), 1)}%</b> "
                                  f"de {int(ini_v[r.tid])} a {int(r.ano)}" for r in fim_v.itertuples()
                                  if nome_de[r.tid] in ("Amazônia Legal", "Brasil") or len(fim_v) <= 3]
                        theme.como_ler("todas as linhas começam em 100; 110 quer dizer 10% a mais que no primeiro ano. A "
                                       "linha mais inclinada é a que mudou mais, independentemente do tamanho.",
                                       " · ".join(frases) + "." if frases else "")
            with right:
                if SO_UF:  # o ranking por estado já está acima: aqui, quanto cada estado mudou
                    d = L[(L.nivel == "Estado") & (L.ind == IND)
                          & L.ano.between(data.inicio_comparavel(IND, YEAR) or 0, YEAR)].sort_values("ano")
                    g = d.groupby("cod", observed=True).agg(v0=("valor", "first"), v1=("valor", "last"),
                                                            ano0=("ano", "first"))
                    g = g[g.index.isin(est_vg.cod) & (g.ano0 < YEAR)]
                    var = (g.v1 / g.v0.replace(0, np.nan) - 1) * 100 if I.delta == "pct" else (g.v1 - g.v0) * I.scale
                    tab = (est_vg.set_index("cod")[["label", "valor"]].join(var.rename("var")).join(g.ano0)
                           .sort_values("valor", ascending=I.polarity < 0))
                    theme.title(f"{I.label}: valor em {YEAR} e mudança desde o primeiro ano",
                                f"{escopo('Estado', len(tab))} · " + ("melhor situação primeiro" if I.polarity
                                                                       else "maior valor primeiro"))
                    if tab["var"].notna().any():
                        cor_sit = {1: f"color:{theme.MELHOR}; font-weight:700", -1: f"color:{theme.PIOR}; font-weight:700"}
                        anos0 = tab.ano0.dropna().unique()
                        nome_var = f"Desde {int(anos0[0])}" if len(anos0) == 1 else "Variação"
                        show = pd.DataFrame({"Estado": tab.label.values, "Valor": I.fmt_col(tab.valor),
                                             nome_var: tab["var"].map(I.fmt_diff).values})
                        sty = show.style.apply(lambda _: [cor_sit.get(I.situacao(v), "") for v in tab["var"]],
                                               subset=[nome_var])
                        st.dataframe(sty, hide_index=True, width="stretch", height=min(420, 35 * (len(show) + 1) + 3))
                        melhoraram = int(sum(I.situacao(v) == 1 for v in tab["var"]))
                        theme.como_ler("a última coluna é quanto cada estado mudou desde o primeiro ano com dado"
                                       + (" (verde = melhorou, vermelho = piorou)." if I.polarity else "."),
                                       f"{melhoraram} de {int(tab['var'].notna().sum())} estados melhoraram no período."
                                       if I.polarity else "")
                    elif len(tab):
                        st.info("O indicador tem um ano só: não há mudança para mostrar.")
                    else:
                        st.info("Este indicador não tem dado por estado: a série é só do Brasil.")
                elif len(muni) > 10 and muni.uf.nunique() > 1 and not (I.sparse and not I.additive):
                    medida_uf = charts.tipico_por_uf(muni, I)
                    theme.title({"mediana": f"{I.label}: município típico de cada UF",
                                 "media": f"{I.label}: % dos municípios de cada UF",
                                 "soma": f"{I.label}: total de cada UF"}[medida_uf],
                                f"{YEAR} · " + {"media": "percentual dos municípios da UF com o item",
                                                "mediana": "valor do município do meio em cada UF (metade tem mais, "
                                                           "metade tem menos)",
                                                "soma": "soma dos municípios filtrados da UF (a maioria dos municípios "
                                                        "tem zero, então o município do meio não diria nada)"}[medida_uf]
                                + " · passe o mouse para ver o maior e o menor")
                    muni_uf, poucos = muni, []
                    if medida_uf == "mediana":  # UF com 1 ou 2 municípios (o DF tem só Brasília): o "do meio" é a capital
                        n_uf = muni.groupby("uf").size()
                        poucos = sorted(n_uf[n_uf < 3].index)
                        if poucos and len(n_uf) - len(poucos) > 1:
                            muni_uf = muni[~muni.uf.isin(poucos)]
                        else:
                            poucos = []
                    plot(charts.bars_by_uf(muni_uf, I), "ov_uf")
                    g_uf = muni_uf.groupby("uf").valor
                    r_uf = {"mediana": g_uf.median, "media": g_uf.mean, "soma": g_uf.sum}[medida_uf]().sort_values()
                    if len(r_uf) > 1:
                        theme.como_ler({"mediana": "cada barra é o município do meio de cada UF, um retrato do "
                                                   "município comum, sem o peso das capitais.",
                                        "media": "cada barra é o percentual de municípios da UF que têm o item.",
                                        "soma": "cada barra é o total da UF, somando os municípios filtrados."}[medida_uf],
                                       f"Maior: <b>{r_uf.index[-1]}</b> ({I.fmt(r_uf.iloc[-1]) if medida_uf != 'media' else fmt.pct(r_uf.iloc[-1])}); "
                                       f"menor: <b>{r_uf.index[0]}</b> ({I.fmt(r_uf.iloc[0]) if medida_uf != 'media' else fmt.pct(r_uf.iloc[0])}).")
                    if poucos:
                        st.caption(f"{', '.join(poucos)} fica{'m' if len(poucos) > 1 else ''} de fora: com menos de 3 "
                                   "municípios, o \"município típico\" seria praticamente a capital e distorceria a "
                                   "comparação (o DF tem um município só, Brasília).")
                else:  # poucos municípios ou uma só UF: a comparação entre UFs perde o sentido
                    st_df = snap("Estado")
                    theme.title(f"{I.label} por estado, do maior para o menor",
                                f"{YEAR} · " + (f"15 maiores entre os {escopo('Estado', len(st_df))}" if len(st_df) > 15
                                                else escopo("Estado", len(st_df))))
                    plot(charts.hbar(st_df, I, 15, height=360), "ov_states")
                    if I.sparse and not I.additive and len(muni) > 10:
                        st.caption("Comparação pelo valor de cada estado: a fonte só registra os municípios com ocorrência, "
                                   "e na maioria deles o valor é zero, então o \"município típico\" de cada UF seria "
                                   "zero e não diferenciaria os estados.")

        st.markdown("---")
        theme.title("Indicadores na Amazônia Legal, por dimensão",
                    "Clique em uma dimensão para ver o valor de cada indicador no último ano com dado e a evolução desde o "
                    "primeiro ano. A dimensão do indicador escolhido já vem aberta e o cartão dele tem borda; com três anos ou "
                    "mais com dado o cartão mostra a linha, com dois mostra duas barras.", fixo=True)
        for n, eixo_nome in enumerate(eixos):
            ks = do_eixo(eixo_nome)
            # a chave leva o eixo do indicador escolhido: ao trocar para outro eixo, as caixas voltam ao padrão
            caixa = st.expander(f"**{eixo_nome}** · {len(ks)} indicador" + ("es" if len(ks) != 1 else ""),
                                expanded=eixo_nome == I.axis, key=f"vg_ex_{n}_{eixos.index(I.axis)}",
                                on_change="rerun")
            with caixa:
                if not caixa.open:  # só monta as caixas abertas
                    continue
                com_al, sem_al = [], []
                for k in ks:
                    s_al = data.series(D, [AMZ], k).dropna(subset=["valor"])
                    # quebra de método: o cartão mostra só o trecho do último ano (o resto não se compara)
                    ini = data.inicio_comparavel(k, int(s_al.ano.iloc[-1])) if len(s_al) else None
                    quebra = bool(ini) and bool((s_al.ano < ini).any())
                    (com_al if len(s_al) else sem_al).append((k, s_al[s_al.ano >= (ini or 0)], quebra))
                for col, (k, s_al, quebra) in grid(com_al):
                    ik = REG[k]
                    ult, pri = s_al.iloc[-1], s_al.iloc[0]
                    n_anos = len(s_al)
                    dv = change(ult.valor, pri.valor, ik) if n_anos > 1 else float("nan")
                    base_nula = n_anos > 1 and base_quase_nula(pri.valor, s_al.valor, ik)
                    sem_var = f"Variação não comparável: {ik.no_change}." if ik.no_change else ""
                    # ressalva sobre o que o número conta: fica no lugar da variação (que, nesses casos, não se compara)
                    delta = (f'<span class="rs" title="{html.escape(ik.caveat)}. {html.escape(sem_var)}">⚠ '
                             f'{html.escape(ik.caveat)}</span>' if ik.caveat
                             else f'<span title="{html.escape(sem_var)}">— variação não comparável</span>'
                             if ik.no_change and n_anos > 1
                             else f'<span title="{aviso_base(int(pri.ano))}">— valor de {int(pri.ano)} quase nulo</span>'
                             if base_nula else "" if fmt.isna(dv)  # sem variação (ex.: base zero)
                             else f"{arrow(dv, ik)} desde {int(pri.ano)}")
                    nota = (data.motivo_quebra(k, int(ult.ano))[:1].upper() + data.motivo_quebra(k, int(ult.ano))[1:]
                            if n_anos == 1 and quebra
                            else f"Único ano com dado: {int(ult.ano)}" if n_anos == 1
                            else f"Dois anos com dado: {int(pri.ano)} e {int(ult.ano)}" if n_anos == 2 else "")
                    col.markdown(theme.mini(ik.label, ik.fmt(ult.valor), f"{ik.ano(ult.ano)} · {ik.unit}", delta,
                                            s_al.ano.tolist(), s_al.valor.tolist(), nota, sel=k == IND, fmt_valor=ik.fmt,
                                            fmt_ano=ik.ano),
                                 unsafe_allow_html=True)
                if sem_al:
                    st.caption(f"Sem valor para a Amazônia Legal ({len(sem_al)}): "
                               + ", ".join(("**" + sem_latex(REG[k].label) + "**") if k == IND
                                           else sem_latex(REG[k].label) for k, _, _ in sem_al)
                               + ". Só existem por estado ou não podem ser somados a partir dos municípios; veja-os "
                                 "nas abas Mapa e Ranking e Perfil do Território.")

# =========================================================================== #
# 2. TERRITÓRIO: funções de apoio
# =========================================================================== #
def _pontos(c):
    if isinstance(c[0], (int, float)):
        yield c
    else:
        for x in c:
            yield from _pontos(x)


def uf_view(cod_uf: int, width: int = 700, height: int = 480) -> dict:
    """Centro e zoom do mapa para enquadrar uma UF inteira."""
    f = next(f for f in charts.geojson("Estado")["features"] if f["id"] == f"{cod_uf:02d}")
    p = np.array(list(_pontos(f["geometry"]["coordinates"])))
    (x0, y0), (x1, y1) = p.min(axis=0), p.max(axis=0)
    zoom = min(np.log2(width * 360 / (256 * max(x1 - x0, .1))), np.log2(height * 360 / (256 * max(y1 - y0, .1))))
    return dict(zoom=float(np.clip(zoom - .25, 2.5, 9)), center=((y0 + y1) / 2, (x0 + x1) / 2))


def tabela_longa(d: pd.DataFrame) -> pd.DataFrame:
    """Linhas com valor, na unidade exibida no painel, prontas para download."""
    d = d[d.valor.notna()]
    ind = d.ind.astype(str)
    return pd.DataFrame({
        "nivel": d.nivel.astype(str), "codigo_ibge": d.cod.astype(int), "territorio": d.nome.astype(str),
        "uf": d.uf.astype(str).replace("nan", ""), "ano": d.ano.astype(int), "id_indicador": ind,
        "indicador": ind.map(lambda k: REG[k].label), "unidade": ind.map(lambda k: REG[k].unit),
        "fonte": ind.map(lambda k: D["meta"][k]["source"]),
        "valor": d.valor * ind.map(lambda k: REG[k].scale).astype(float)})


def csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig")


# =========================================================================== #
# 2. TERRITÓRIO: aba
# =========================================================================== #
@st.cache_data(show_spinner="Montando o comparativo…", max_entries=64)
def comparativo(tid: str, plvl: str, uf: str | None, ref_tids: tuple, versao: str, parte: bool = False,
                inds: tuple = ()):
    """Todos os indicadores de um território no último ano com dado dele, ao lado das referências (nível acima,
    Amazônia Legal, Brasil) e da posição entre os pares. Devolve a tabela e a cor da última coluna.
    parte: num estado só em parte na Amazônia Legal, usa o valor da parcela na região (os indicadores que só existem
    para o estado inteiro mantêm esse valor e ganham a marca 'estado inteiro')."""
    # os números vêm de src/perfil.py, os mesmos do relatório em PDF; aqui só a formatação da tabela
    comp_tid, comp_nome = perfil.referencia_principal(ref_tids)
    col_comp = f"{plvl} × {comp_nome}" if comp_tid else ""
    rows, cores = [], []
    for ln in perfil.linhas(D, tid, plvl, uf, ref_tids, parte, inds):
        ik = REG[ln.k]
        row = {"Indicador": charts.axis_label(ik)}
        if not ln.tem_dado:
            rows.append(row | {"Ano": "—"})
            cores.append("")
            continue
        row |= {"Ano": str(ln.ano), "Valor": ik.fmt(ln.valor) + (" (estado inteiro)" if ln.estado_inteiro else "")}
        for col, pos in (("Posição na Amazônia Legal", ln.pos_al), ("Posição no estado", ln.pos_uf),
                         ("Posição no Brasil", ln.pos_br)):
            if pos:
                row[col] = perfil.pos_txt(pos)
        for n, t in ref_tids:
            row[n] = ik.fmt(ln.refs.get(t, float("nan")))
        cor = ""
        if comp_tid:
            if ln.comp_tipo == "participacao":
                row[col_comp] = f"{fmt.pct(ln.comp)} do total{ln.comp_sufixo}" if ln.comp is not None else "—"
            else:
                row[col_comp] = ik.fmt_diff(ln.comp)
                cor = {1: theme.MELHOR, -1: theme.PIOR}.get(ln.situacao, "")
        rows.append(row)
        cores.append(cor)
    return pd.DataFrame(rows).fillna("—"), cores, col_comp, comp_nome


def voltar_origem():
    st.session_state["aba"] = st.session_state.pop("tr_origem", "Mapa e Ranking")



with T["Perfil do Território"]:
    if T["Perfil do Território"].open:
        barra_filtros()
        if st.session_state.get("tr_origem"):  # chegou aqui clicando numa linha do ranking
            ao = {"Séries Temporais": "às Séries Temporais"}.get(st.session_state["tr_origem"], f"ao {st.session_state['tr_origem']}")
            st.button(f"← Voltar {ao}", on_click=voltar_origem, key="tr_voltar")
        st.caption("Escolha um território, de estado a município, e veja tudo sobre ele: indicadores, evolução, posição "
                   "entre os pares e, para estados, o mapa dos municípios.")
        AGG = L[L.nivel != "Município"]
        niveis_t = ["Estado", "Município", "Grande Região", "Amazônia Legal", "Brasil"]
        # o campo do meio (UF) só existe para municípios e estados; nos demais, o território ocupa o espaço
        com_uf = st.session_state[state("w_tr_lvl", "Estado", niveis_t)] in ("Estado", "Município")
        p1, p2, p3 = st.columns([1, 1, 2]) if com_uf else (*st.columns([1, 3]), None)
        if p3 is None:
            p2, p3 = None, p2
        plvl = p1.selectbox("Tipo de território", niveis_t, key="w_tr_lvl")
        terr = data.territories(D, plvl)
        if plvl == "Município":
            puf = p2.selectbox("UF", D["ufs"], key=state("w_tr_uf", "PA" if "PA" in D["ufs"] else D["ufs"][0], D["ufs"]))
            terr = terr[terr.uf == puf]
        elif plvl == "Estado":
            fora = p2.checkbox("Incluir estados fora da Amazônia Legal", key=state("w_tr_fora", False),
                               help=f"Por padrão a lista traz só os {len(D['al_ufs'])} estados da Amazônia Legal.")
            terr = terr if fora else terr[terr.uf.isin(D["al_ufs"])]
        labels = terr.label.tolist()
        pref = {"Município": "Belém", "Estado": "Pará"}.get(plvl, "")
        padrao = next((l for l in labels if l.startswith(pref)), labels[0]) if pref else labels[0]
        sel = p3.selectbox("Território", labels, key=state("w_tr_terr", padrao, labels))
        row = terr[terr.label == sel].iloc[0]
        tid, cod = row.tid, int(row.cod)
        uf_t = str(row.uf) if plvl in ("Estado", "Município") else None
        nome_curto = sel.split(" (")[0]

        # estado só em parte na Amazônia Legal: a parcela que fica na região ou o estado inteiro
        PARTE = False
        if plvl == "Estado" and uf_t in PARCIAL and D["al_parte_ind"]:
            esc = st.radio(f"{nome_curto} considerado como", PARTE_OPCOES, horizontal=True,
                           key=state("w_tr_parte", PARTE_OPCOES[0], PARTE_OPCOES),
                           help="Só uma parte do estado faz parte da Amazônia Legal. Parte na Amazônia Legal: valores só dos "
                                "municípios da região. Estado inteiro: o valor do estado todo.")
            PARTE = esc == PARTE_OPCOES[0]

        def tid_de(k: str) -> str:
            """Território cujos valores valem para o indicador k: a parcela na região, quando escolhida e calculada."""
            return f"{PARTE_AL}:{cod}" if PARTE and k in D["al_parte_ind"] else tid

        # referências: níveis acima do território, usadas na evolução, no comparativo e nos downloads
        refs = []
        if plvl == "Município":
            refs.append((str(L.loc[L.tid == f"Estado:{cod // 100000}", "nome"].iloc[0]), f"Estado:{cod // 100000}"))
        if plvl == "Estado":
            reg_tid = f"Grande Região:{cod // 10}"
            refs.append((f"Região {AGG.loc[AGG.tid == reg_tid, 'nome'].iloc[0]}", reg_tid))
        if plvl in ("Município", "Estado", "Grande Região"):
            refs.append(("Amazônia Legal", AMZ))
        if plvl != "Brasil":
            refs.append(("Brasil", BRASIL))
        refs = tuple(refs)
        ref_txt = ", ".join(n for n, _ in refs[:-1]) + (" e " if len(refs) > 1 else "") + refs[-1][0] if refs else ""

        chips = [plvl]
        if plvl == "Estado":
            n_mun = int(L[(L.nivel == "Município") & (L.uf == uf_t)].cod.nunique())
            if uf_t in PARCIAL:
                al_chip = (f"Parte na Amazônia Legal: {PARCIAL[uf_t][0]} de {PARCIAL[uf_t][1]} municípios" if PARTE else
                           f"Amazônia Legal só em parte: {PARCIAL[uf_t][0]} de {PARCIAL[uf_t][1]} municípios")
            else:
                al_chip = "Amazônia Legal" if uf_t in D["al_ufs"] else "Fora da Amazônia Legal"
            chips += [uf_t, refs[0][0], al_chip, f"{n_mun} municípios"]
        if plvl == "Município":
            mrow = L[(L.tid == tid)].iloc[0]
            chips += [str(mrow.uf), str(mrow.regiao), "Amazônia Legal" if bool(mrow.al) else "Fora da Amazônia Legal"]
            if D["porte"] is not None:
                chips.append("Porte: " + str(D["porte"].get(cod, "—")))
            if D["carac"] is not None and cod in D["carac"].index:
                cr = D["carac"].loc[cod]
                chips += [f"Região imediata: {cr.rg_imediata}", f"Região intermediária: {cr.rg_intermediaria}"]
                chips += [f"PNDR: {cr.pndr}"] if pd.notna(cr.pndr) else []
                chips += ["Município de fronteira"] * bool(cr.fronteira) + ["Sede de região imediata"] * bool(cr.sede_imediata)
                chips += [f"IDHM: {cr.idhm}"] if pd.notna(cr.idhm) else []
        st.markdown(f"<h2 style='margin:.2rem 0 .3rem'>{sel + ' (parte na Amazônia Legal)' if PARTE else sel}</h2>"
                    + "".join(f'<span class="chip">{c}</span>' for c in chips), unsafe_allow_html=True)
        if plvl == "Estado" and uf_t in PARCIAL:  # sempre diz qual valor do estado está em uso
            if PARTE:
                sem = [REG[k].label for k in D["indicators"] if k not in D["al_parte_ind"]]
                st.info("◐ " + nota_parcial("parcela") + (" " + ", ".join(sem) + (" não existe" if len(sem) == 1 else " não existem")
                        + " só para essa parte e mostra" + ("" if len(sem) == 1 else "m") + " o estado inteiro, com a marca "
                        "\"estado inteiro\"." if sem else "") + " Em alguns anos pode faltar valor da parte por falta de "
                        "dados nos municípios.")
            else:
                st.info("◐ " + nota_parcial("inteiro"))

        if PARCIAL and plvl == "Amazônia Legal":
            st.info(nota_al())

        # só as seções que fazem sentido para o tipo de território: posição precisa de pares (estados, municípios,
        # Grandes Regiões) e o mapa dos municípios, de um estado
        niveis_ind = D["meta"].get(IND, {}).get("levels", [])
        tem_dado = plvl in niveis_ind
        if not tem_dado:
            st.info(f"{I.label} não tem dados neste nível territorial. Disponível para: {', '.join(niveis_ind)}. "
                    "O resumo abaixo mostra os indicadores disponíveis para o território escolhido.")
        secoes = (["Resumo"] + (["Evolução"] if tem_dado else [])
                  + (["Posição"] if tem_dado and plvl in ("Estado", "Município", "Grande Região") else [])
                  + (["Municípios do estado"] if plvl == "Estado" and "Município" in niveis_ind else []) + ["Dados"])
        st.markdown('<div class="secoes-tit">Seções do perfil · clique para trocar</div>', unsafe_allow_html=True)
        S = dict(zip(secoes, st.tabs(secoes, key="terr_sec", on_change="rerun")))
        for ausente in {"Evolução", "Posição", "Municípios do estado"} - set(secoes):
            S[ausente] = SECAO_AUSENTE
        rank_grp = {"Município": "municípios do Brasil", "Estado": "estados", "Grande Região": "Grandes Regiões"}

        # ---- Resumo: todos os indicadores, um eixo por caixa -------------------------------
        def cartoes_resumo(ks: list[str]):
            """Cartão de cada indicador do eixo: valor do território, posição entre os pares e variação."""
            for col, k in grid(ks):
                ik = REG[k]
                ano = year_for(k)
                tv = tid_de(k)
                v = value_of(tv, k, ano)
                antigo = False
                if RECENTE and fmt.isna(v):  # sem dado no último ano do indicador: usa o último dado do território
                    sk = data.series(D, [tv], k).dropna(subset=["valor"])
                    if len(sk):
                        ano, v, antigo = int(sk.ano.iloc[-1]), float(sk.valor.iloc[-1]), True
                yr0, v0 = first_valid(tv, k, ano)
                peers = (snap(plvl, k, ano, filt=False, parte=PARTE)
                         if plvl in ("Município", "Estado", "Grande Região") and not antigo else None)
                rk = ""
                if peers is not None and len(peers) and tid in set(peers.tid) and not fmt.isna(v):
                    pos, empate = data.position(peers.valor, v, ik.polarity)
                    if empate > 1 and empate / len(peers) > 0.01:  # empate que torna a posição pouco informativa
                        rk = f"empatado em {pos}º · {empate:,} de {len(peers):,} com o mesmo valor · ".replace(",", ".")
                    else:
                        rk = ("=" if empate > 1 else "") + f"{pos}º de {len(peers)} · "
                ref = (f"{ik.ano(ano)} (último dado do território; indicador vai até {ik.ano(year_for(k))})" if antigo
                       else ik.ano(ano))
                if PARTE and tv == tid:
                    ref += " · estado inteiro"
                if yr0 and yr0 < ano and ik.no_change:
                    sub = f"{rk}{ref} · variação não comparável"
                elif yr0 and yr0 < ano and v0 == 0 and ik.delta == "pct":
                    sub = f"{rk}{ref} · era zero em {yr0}"
                elif yr0 and yr0 < ano:
                    sub = f"{rk}{ref} · {arrow(change(v, v0, ik), ik)} desde {yr0}"
                elif yr0:  # sem ponto anterior: a base inteira tem um ano só, ou só este território
                    sub = f"{rk}{ref} · " + ("único ano com dado na base" if len(data.years_with_data(D, k)) == 1
                                             else data.motivo_quebra(k, ano) if data.inicio_comparavel(k, ano)
                                             else "sem ano anterior para comparar")
                else:
                    sub = ref
                with col:
                    st.markdown(theme.kpi(ik.label, ik.fmt(v), sub, ik.icon, "sel" if k == IND else ""),
                                unsafe_allow_html=True)

        def tabela_resumo(ks: list[str], n: int):
            """Os mesmos indicadores ao lado das referências (nível acima, Amazônia Legal, Brasil)."""
            tab, cores, col_comp, comp_nome = comparativo(tid, plvl, uf_t, refs, D["manifest"]["versao"], PARTE,
                                                          tuple(ks))
            st.markdown(f'<div class="secoes-tit">{sel} comparado com {ref_txt}</div>', unsafe_allow_html=True)
            sty = (tab.style.apply(lambda s: [f"color:{c}; font-weight:700" if c else "" for c in cores],
                                   subset=[col_comp]) if col_comp else tab)
            cfg = {"Ano": st.column_config.TextColumn(help="Último ano com dado do indicador para o território."),
                   "Posição na Amazônia Legal": st.column_config.TextColumn(
                       help=f"Entre os {len(D['al_ufs'])} estados da Amazônia Legal."),
                   "Posição no estado": st.column_config.TextColumn(help="Entre os municípios do mesmo estado."),
                   "Posição no Brasil": st.column_config.TextColumn(help="Entre os territórios do mesmo tipo no Brasil.")}
            if col_comp:
                cfg[col_comp] = st.column_config.TextColumn(
                    help=f"Totais (somas): participação do território no total de {comp_nome}. Taxas e médias: quanto "
                         f"está acima (+) ou abaixo (−) de {comp_nome}; verde = situação melhor, vermelho = pior, "
                         "conforme a polaridade do indicador.")
            st.dataframe(sty, hide_index=True, width="stretch", column_config=cfg,
                         height=min(420, 35 * (len(tab) + 1) + 3), key=f"pf_tab_{n}")
            return comp_nome

        with S["Resumo"]:
            if S["Resumo"].open:
                theme.title(f"{sel}: todos os indicadores {ANO_TXT}, por dimensão",
                            "Clique em uma dimensão para abrir os indicadores dela: os cartões mostram o valor, "
                            + (f"a posição entre os {rank_grp[plvl]} no mesmo ano (1º = melhor situação; '=' indica "
                               "empate) " if plvl in rank_grp else "")
                            + "e a variação desde o primeiro ano com dado (verde = melhora, vermelho = piora); a tabela "
                              "logo abaixo compara com as referências. A dimensão do indicador escolhido já vem aberta e o "
                              "cartão dele tem borda.")
                comp_nome = None
                for n, eixo_nome in enumerate(eixos):
                    ks = [k for k in do_eixo(eixo_nome) if plvl in D["meta"][k]["levels"]]
                    if not ks:
                        continue
                    caixa = st.expander(f"**{eixo_nome}** · {len(ks)} indicador" + ("es" if len(ks) != 1 else ""),
                                        expanded=eixo_nome == I.axis, key=f"pf_ex_{n}_{eixos.index(I.axis)}",
                                        on_change="rerun")
                    with caixa:
                        if caixa.open:  # só monta o conteúdo das caixas abertas: o painel continua leve
                            cartoes_resumo(ks)
                            if refs:
                                comp_nome = tabela_resumo(ks, n)
                if comp_nome:
                    st.caption(f"Tabelas: a última coluna mostra, para totais, a participação do território em {comp_nome}; "
                               "para taxas e médias, a diferença em relação a ela (verde = melhor, vermelho = pior, sem "
                               "cor quando o indicador não tem polaridade). — indica ausência de dado.")
                if RECENTE:
                    st.caption("Se o território não tem dado no último ano do indicador, o cartão mostra o último dado "
                               "dele, sem posição, pois não seria comparável com os demais.")
                if PARCIAL and plvl in ("Município", "Estado", "Grande Região"):
                    st.caption(nota_al())  # a coluna "Amazônia Legal" soma só os municípios da região
                if plvl == "Estado" and uf_t in PARCIAL:
                    st.caption("◐ " + nota_parcial("parcela" if PARTE else "inteiro")
                               + ("" if al_por_estados()  # Amazônia Legal pelos estados: o estado entra inteiro em tudo
                                  else " A participação e as comparações usam só essa parte."
                                  if PARTE else
                                  " Na participação dos totais, o estado entra só com a parte que está na Amazônia Legal; "
                                  "nas taxas e médias, a comparação usa o estado inteiro."))

        # ---- Evolução --------------------------------------------------------------------
        with S["Evolução"]:
            if S["Evolução"].open:
                medidas = ["Valor"] if len(years) == 1 or sem_evolucao() else ["Valor", "Índice (base 100)"]
                c_med, c_rot = st.columns([1.6, 1], vertical_alignment="center")
                med = c_med.radio("Medida", medidas, horizontal=True,
                                  key=state("w_tr_med", medidas[-1] if I.additive else "Valor", medidas),
                                  captions=[f"{I.unit[:1].upper() + I.unit[1:]}."]
                                          + (["Ritmo: todos começam em 100; 110 = 10% a mais."] if len(medidas) > 1 else []),
                                  help="Índice: crescimento relativo, bom para totais de tamanhos diferentes. "
                                       "Valor: o número publicado, bom para taxas e médias.")
                rot_tr = c_rot.checkbox("Mostrar valores nos pontos", key=state("w_tr_rot", True),
                                        help="Escreve o valor de cada ponto no gráfico (com 3 linhas ou mais, só o primeiro "
                                             "e o último ano de cada uma). Passar o mouse mostra o valor de qualquer ano.")
                refs_sel = list(refs)
                if refs:  # escolhe com quais referências comparar (todas, no começo)
                    nomes_refs = [n for n, _ in refs]
                    esc_refs = st.multiselect("Comparar com", nomes_refs, placeholder="Escolha as referências",
                                              key=auto_padrao("w_tr_refs", nomes_refs, tuple(nomes_refs), plvl),
                                              help="O território escolhido sempre aparece. Tire ou ponha referências para "
                                                   "limpar o gráfico ou ampliar a comparação.")
                    refs_sel = [(n, t) for n, t in refs if n in esc_refs]
                txt_refs = junta_nomes([n for n, _ in refs_sel])
                sr = data.series(D, list(dict.fromkeys([tid_de(IND), *[t for _, t in refs_sel]])), IND)
                sr = periodo(sr, "w_per_tr")
                sr_idx, aviso_q = trecho_comparavel(sr)  # o índice e a mudança no período só usam anos comparáveis
                st.caption(f"Como **{I.label}** mudou ao longo do tempo em {nome_curto}"
                           + (f", comparado com {txt_refs}." if refs_sel else "."))
                theme.title(f"{'Valores' if len(years) == 1 else 'Evolução'} de {charts.low(I.label)}: {nome_curto}"
                            + (f", {txt_refs}" if refs_sel else ""),
                            "Todos os anos do período" + ("; base 100 = primeiro ano com valor diferente de zero"
                                                          if med.startswith("Índice") else ""))
                if PARTE:
                    st.caption("◐ " + nota_parcial(modo_parcial(True, IND)))
                plot(charts.lines(sr_idx if med.startswith("Índice") else sr, I, "indice" if med.startswith("Índice")
                                  else "valor", height=430 if rot_tr else 400,
                                  rotulos=rot_tr), "tr_line")
                for nota in notas_linha(set(sr.dropna(subset=["valor"]).ano.astype(int)), not med.startswith("Índice")):
                    st.caption(nota)
                if aviso_q:
                    st.caption(aviso_q)
                tr_p = charts.transform(sr_idx, "indice", I).dropna(subset=["y"]).sort_values("ano")
                fim_p = tr_p.groupby("label").tail(1)
                ini_p = tr_p.groupby("label").ano.first()
                frases_p = [f"{r.label}: <b>{'+' if r.y >= 100 else '−'}{fmt.num(abs(r.y - 100), 1)}%</b> de "
                            f"{int(ini_p[r.label])} a {int(r.ano)}" for r in fim_p.itertuples()
                            if int(ini_p[r.label]) < int(r.ano)]
                theme.como_ler(("todas as linhas começam em 100 no primeiro ano com dado; a mais inclinada é a que mudou "
                                "mais, independentemente do tamanho." if med.startswith("Índice") else
                                f"cada linha mostra o valor ano a ano (unidade: {charts.low(I.unit)}); compare a linha do território com as das "
                                "referências.")
                               + {1: " Neste indicador, maior é melhor.", -1: " Neste indicador, menor é melhor."}.get(
                                   I.polarity, ""),
                               "Mudança no período · " + " · ".join(frases_p) + "." if frases_p else "")

        # ---- Posição ---------------------------------------------------------------------
        with S["Posição"]:
            if S["Posição"].open:
                if plvl in ("Estado", "Grande Região"):
                    # entre os estados da região, o Maranhão entra com a parcela (menos quando se olha o estado inteiro)
                    na_regiao = plvl == "Estado" and uf_t in D["al_ufs"]
                    pares = snap(plvl, filt=False, parte=PARTE or (na_regiao and uf_t not in PARCIAL))
                    if na_regiao:
                        pares = pares[pares.al.fillna(False).astype(bool)]
                    grupo_txt = "estados da Amazônia Legal" if plvl == "Estado" and uf_t in D["al_ufs"] else rank_grp[plvl]
                    theme.title(f"{nome_curto} entre os {grupo_txt}", f"{charts.axis_label(I)} em {YEAR}")
                    if na_regiao and PARCIAL:
                        st.caption("◐ " + nota_parcial(modo_parcial(PARTE or uf_t not in PARCIAL, IND)))
                    if pares.empty:
                        st.info(f"Sem dado de {charts.low(I.label)} em {YEAR} para comparar.")
                    else:
                        plot(charts.hbar(pares, I, len(pares), highlight=sel, height=max(300, 30 * len(pares) + 40)), "tr_rank")
                        v_sel = pares.loc[pares.label == sel, "valor"]
                        if len(v_sel):
                            pos, emp = data.position(pares.valor, float(v_sel.iloc[0]), I.polarity)
                            theme.como_ler("as barras vão do maior para o menor valor; a barra destacada é o território "
                                           "escolhido.",
                                           f"<b>{nome_curto}</b> está em <b>{'=' if emp > 1 else ''}{pos}º de {len(pares)}</b> "
                                           f"({data.rank_rule(I.polarity).lower()}).")
                elif plvl == "Município":
                    peers = snap("Município", IND, YEAR, filt=False)
                    v = value_of(tid)
                    theme.title(f"Onde {nome_curto} fica entre os {rank_grp[plvl]}",
                                f"Quantos municípios têm cada valor de {charts.low(I.label)} em {YEAR}; "
                                f"a linha vermelha é {nome_curto}")
                    if len(peers) > 3 and not fmt.isna(v):
                        pct = float((peers.valor < v).mean() * 100)
                        plot(charts.histogram(peers, I, I.log, (nome_curto, v), height=320), "tr_hist")
                        st.markdown(f"**{sel}** está acima de **{fmt.num(pct, 0)}%** dos {len(peers)} municípios com dado em "
                                    f"{YEAR}" + (" (escala logarítmica)." if I.log else "."))
                    else:
                        st.info(f"Sem dado de {charts.low(I.label)} em {YEAR} para este município.")
                    if D["carac"] is not None and cod in D["carac"].index:
                        cr = D["carac"].loc[cod]
                        grupos_cmp = {"Mesmo porte populacional": (D["porte"], D["porte"].get(cod) if D["porte"] is not None else None),
                                      "Mesma tipologia PNDR": (D["carac"].pndr, cr.pndr),
                                      "Mesma região imediata": (D["carac"].rg_imediata, cr.rg_imediata),
                                      "Mesma classe de IDHM": (D["carac"].idhm, cr.idhm)}
                        grupos_cmp = {k: v for k, v in grupos_cmp.items() if v[0] is not None and pd.notna(v[1])}
                        if grupos_cmp:
                            st.markdown("---")
                            theme.title(f"{nome_curto} comparado a municípios parecidos",
                                        f"{charts.axis_label(I)} em {YEAR} · compara com os municípios do Brasil que têm a "
                                        "mesma característica, e não com todos")
                            escolha = st.radio("Parecidos por", list(grupos_cmp), horizontal=True,
                                               key=state("w_tr_par", next(iter(grupos_cmp)), list(grupos_cmp)))
                            serie, valor_grupo = grupos_cmp[escolha]
                            par = peers[peers.cod.map(serie) == valor_grupo]
                            vm = value_of(tid)
                            if fmt.isna(vm):
                                st.info(f"{sel} não tem dado de {charts.low(I.label)} em {YEAR}.")
                            elif len(par) < 5:
                                st.info("Poucos municípios com dado neste grupo para comparar.")
                            else:
                                m1, m2, m3 = st.columns(3)
                                m1.metric(nome_curto, I.fmt(vm))
                                m2.metric(f"Mediana do grupo ({len(par):,})".replace(",", "."), I.fmt(par.valor.median()))
                                m3.metric("Posição no grupo", data.position_txt(par.valor, vm, I.polarity))
                                st.caption(f"Grupo: {valor_grupo}. Posição: {data.rank_rule(I.polarity)}; '=' indica "
                                           "posição dividida com outro município.")
                                plot(charts.histogram(par, I, I.log, (nome_curto, vm), height=300), "tr_par")

        # ---- Municípios do estado ---------------------------------------------------------
        with S["Municípios do estado"]:
            if S["Municípios do estado"].open:
                md = data.snapshot(D, "Município", IND, YEAR, ufs=[uf_t])
                sn_md = charts.sim_nao(I, "Município")  # sim/não: cor e cartões dizem quem tem e quem não tem
                theme.title(f"{I.label} nos municípios de {sel}",
                            f"{YEAR} · {len(md)} de {n_mun} municípios com dado · "
                            + ("cor = Sim ou Não" if sn_md else "cor = faixa do município dentro do estado (grupos de "
                                                                "tamanho parecido, do menor ao maior valor)"))
                if len(md) < 5:
                    st.info(f"{I.label} não tem dado municipal suficiente para {sel} em {YEAR}"
                            + (" (indicador só tem dado estadual)." if md.empty else "."))
                else:
                    mc, side = st.columns([2, 1])
                    with mc:
                        cores_m = ["Faixas (quintis)", "Contínua (log)" if I.log else "Contínua"]
                        modo = (cores_m[0] if sn_md else  # sim/não: só duas cores, sem escala a escolher
                                st.radio("Escala de cores", cores_m, horizontal=True, key=state("w_tr_mode", cores_m[0], cores_m)))
                        plot(charts.choropleth(md, I, "Município", "faixas" if modo.startswith("Faixas") else "continua",
                                               **uf_view(cod), height=520), "tr_map")
                        if modo.startswith("Faixas"):
                            st.markdown(charts.legend_html(md, I), unsafe_allow_html=True)
                    with side:
                        s1, s2 = st.columns(2)
                        if sn_md:  # sim/não: quantos têm e quantos não têm, no lugar de mediana, média e extremos
                            n1 = int((md.valor > 0).sum())
                            s1.metric("Com o item", f"{n1:,}".replace(",", "."))
                            s2.metric("Sem o item", f"{len(md) - n1:,}".replace(",", "."))
                            st.caption(f"{fmt.pct(n1 / len(md) * 100)} dos municípios de {sel} com dado têm o item. A "
                                       "lista de quem tem e quem não tem está na aba Mapa e Ranking.")
                        else:
                            s1.metric("Mediana", I.fmt(md.valor.median()))
                            s2.metric("Média", I.fmt(md.valor.mean()))
                            s1.metric("Máximo", I.fmt(md.valor.max()))
                            s2.metric("Mínimo", I.fmt(md.valor.min()))
                            if I.additive and md.valor.sum():
                                t5 = md.nlargest(5, "valor")
                                st.caption(f"Os 5 maiores municípios concentram **{fmt.pct(t5.valor.sum() / md.valor.sum() * 100)}** "
                                           "do total do estado.")
                            acima = int((md.valor > md.valor.median()).sum())
                            st.caption(f"{acima} municípios estão acima da mediana estadual.")
                    if not sn_md:  # no sim/não, os "10 maiores" seriam municípios empatados
                        b1, b2 = st.columns(2)
                        with b1:
                            theme.title("10 municípios com maior valor", f"{charts.axis_label(I)} em {YEAR}")
                            plot(charts.hbar(md, I, 10, height=320), "tr_top")
                        with b2:
                            theme.title("10 municípios com menor valor", f"{charts.axis_label(I)} em {YEAR}")
                            plot(charts.hbar(md, I, 10, ascending=True, height=320, color=theme.TEAL), "tr_bot")
                if I.kind == "moeda":
                    st.markdown('<div class="note">Valores a preços correntes (nominais): comparações entre anos incluem '
                                'inflação.</div>', unsafe_allow_html=True)

        # ---- Dados ------------------------------------------------------------------------
        with S["Dados"]:
            if S["Dados"].open:
                theme.title(f"{sel}: tabela com todos os indicadores, ano a ano")
                wide = (L[(L.tid == tid)].pivot_table(index="ano", columns="ind", values="valor", observed=True)
                        .reindex(columns=[k for k in D["indicators"] if plvl in D["meta"][k]["levels"]]))
                if PARTE:  # valores da parcela na região onde existem; os demais indicadores ficam com o estado inteiro
                    wp = L[L.tid == f"{PARTE_AL}:{cod}"].pivot_table(index="ano", columns="ind", values="valor", observed=True)
                    for k in wp.columns:
                        wide[k] = wp[k].reindex(wide.index)
                    st.caption("◐ " + nota_parcial("parcela"))
                tabela = wide.apply(lambda s: s.map(REG[s.name].fmt) if s.name in REG else s)
                st.dataframe(tabela.rename(columns={k: charts.axis_label(REG[k]) for k in tabela.columns}), width="stretch")
                st.caption("— indica ano sem dado na base de origem.")
                st.markdown("---")
                theme.title(f"Baixar os dados de {sel}",
                            "Arquivos CSV (separador ;, decimal ,) com todos os indicadores e anos, na unidade mostrada no painel")
                slug = re.sub(r"[^a-z0-9]+", "_", nome_curto.lower()).strip("_")
                dl = st.columns(3)
                if refs:
                    tab_dl = comparativo(tid, plvl, uf_t, refs, D["manifest"]["versao"], PARTE)[0]
                    dl[0].download_button("Tabela comparativa", csv_bytes(tab_dl), f"comparativo_{slug}.csv", "text/csv",
                                          help="A tabela comparativa da seção Resumo.", width="stretch")
                tids_s = [tid, *([f"{PARTE_AL}:{cod}"] if PARTE else []), *[t for _, t in refs]]
                dl[1].download_button(f"Séries: {nome_curto}" + (f", {ref_txt}" if refs else ""),
                                      csv_bytes(tabela_longa(L[L.tid.isin(tids_s)])), f"series_{slug}.csv", "text/csv",
                                      width="stretch", help="Uma linha por território, indicador e ano.")
                if plvl == "Estado":
                    mun_uf = L[(L.nivel == "Município") & (L.uf == uf_t)]
                    dl[2].download_button(f"Municípios de {uf_t} ({n_mun})", csv_bytes(tabela_longa(mun_uf)),
                                          f"municipios_{slug}.csv", "text/csv", width="stretch",
                                          help="Uma linha por município, indicador e ano.")

# =========================================================================== #
# 3. MAPA E RANKING
# =========================================================================== #
def sem_acento(t: str) -> str:
    """Minúsculas e sem acentos, para buscar 'belem' e achar 'Belém'."""
    return "".join(c for c in unicodedata.normalize("NFD", str(t).strip().lower()) if unicodedata.category(c) != "Mn")


def abrir_territorio(nivel: str, label: str, uf: str, origem: str = "Mapa e Ranking"):
    """Leva o território escolhido no ranking (ou em outra aba) para a aba Perfil do Território (roda antes da nova
    execução da página). `origem` é a aba para a qual o botão "Voltar" do Perfil retorna."""
    st.session_state["w_tr_lvl"] = nivel
    if nivel == "Município":
        st.session_state["w_tr_uf"] = uf
    if nivel == "Estado" and uf not in D["al_ufs"]:
        st.session_state["w_tr_fora"] = True
    if nivel == "Estado" and uf in PARCIAL:
        st.session_state["w_tr_parte"] = PARTE_OPCOES[0] if AL_ONLY else PARTE_OPCOES[1]
    st.session_state["w_tr_terr"] = label
    st.session_state["tr_origem"] = origem  # a aba Perfil do Território mostra o botão de volta
    st.session_state["aba"] = "Perfil do Território"


def abrir_por_tid(tid: str, origem: str):
    """Abre no Perfil do Território o território identificado por `tid` ('Estado:15', 'Município:1501402', 'Brasil:1'…)."""
    nivel = tid.split(":")[0]
    t = data.territories(D, nivel)
    t = t[t.tid == tid]
    if len(t):
        r = t.iloc[0]
        abrir_territorio(nivel, str(r.label), "" if str(r.uf) in ("nan", "None") else str(r.uf), origem)


def clique_ranking(key: str, nivel: str, linhas: list[tuple[str, str]]):
    """Clique numa linha do ranking: abre o território na aba Perfil do Território. A tabela ganha uma chave nova, para a
    linha não continuar marcada quando o usuário voltar ao ranking."""
    sel = st.session_state[key].selection.rows
    st.session_state["mr_tabela_n"] = st.session_state.get("mr_tabela_n", 0) + 1
    if sel and sel[0] < len(linhas):
        abrir_territorio(nivel, *linhas[sel[0]])


def variacao_desde(level: str, ind: str = IND, year: int | None = None, parte: bool = False) -> pd.DataFrame:
    """Por território: variação do primeiro ano com dado até `year`, na medida do indicador (p.p. para proporções,
    pontos para índices, % nos demais), e o ano de partida, que pode diferir entre territórios."""
    year = year_for(ind) if year is None else year
    ik = REG[ind]
    ini = data.inicio_comparavel(ind, year) or 0  # quebra de método: só anos do mesmo trecho
    d = L[(L.nivel == level) & (L.ind == ind) & L.valor.notna() & L.ano.between(ini, year)].sort_values("ano")
    g = d.groupby("cod", observed=True).agg(v0=("valor", "first"), v1=("valor", "last"), ano0=("ano", "first"))
    if level == "Estado" and parte and PARCIAL:  # estado só em parte na região: variação da parcela que fica nela
        dp = L[(L.nivel == PARTE_AL) & (L.ind == ind) & L.valor.notna() & L.ano.between(ini, year)].sort_values("ano")
        gp = dp.groupby("cod", observed=True).agg(v0=("valor", "first"), v1=("valor", "last"), ano0=("ano", "first"))
        g.loc[gp.index, ["v0", "v1", "ano0"]] = gp
    if ik.delta == "pct":
        var = (g.v1 / g.v0.replace(0, np.nan) - 1) * 100  # base zero: sem variação
    else:
        var = (g.v1 - g.v0) * ik.scale
    return pd.DataFrame({"var": var.where(g.ano0 < year), "ano0": g.ano0.where(g.ano0 < year),
                         "v0": g.v0.where(g.ano0 < year)})  # valor de partida: no sim/não, diz se passou a ter ou deixou de ter


def cheia(cor: str) -> str:
    """Célula com a mesma cor do mapa (faixa ou escala contínua) e texto legível sobre ela."""
    return f"background-color:{cor}; color:{theme.text_on(cor)}; font-weight:600"


with T["Mapa e Ranking"]:
    if T["Mapa e Ranking"].open:
        barra_filtros()
        # só os níveis que o indicador tem (ex.: indicadores só por estado não oferecem Municípios)
        tem_niveis = D["meta"].get(IND, {}).get("levels", [])
        niveis = [n for n in ["Estado", "Município", "Grande Região"] if n in tem_niveis] or ["Estado"]
        # barra de controles numa linha: o que mostrar e como colorir, cada um com uma frase curta embaixo
        r1, r2, _ = st.columns([1.15, 1.15, 1.2])
        lvl = r1.radio("Territórios", niveis, horizontal=True,
                       key=state("w_mr_lvl", "Estado" if "Estado" in niveis else niveis[0], niveis),
                       format_func=lambda x: {"Estado": "Estados", "Município": "Municípios",
                                              "Grande Região": "Grandes Regiões"}[x])
        r1.caption({"Estado": "Cada estado com o valor publicado.", "Município": "Cada município, com o detalhe local.",
                    "Grande Região": "As cinco regiões do país."}[lvl])
        tem_mapa = True
        sim_nao = charts.sim_nao(I, lvl)  # sim/não por município: duas cores, sem faixas, mediana nem posição
        cores = ["Faixas (quintis)", "Contínua (log)" if I.log else "Contínua"]
        if sim_nao:
            mode_lbl = cores[0]
            r2.radio("Escala de cores", ["Sim ou Não"], horizontal=True, disabled=True,
                     help="Indicador sim/não por município: cada município tem uma de duas cores, sem faixas de valor.")
            r2.caption("Duas cores: quem tem e quem não tem.")
        else:
            mode_lbl = r2.radio("Escala de cores", cores, horizontal=True, key=state("w_mr_mode", cores[0], cores),
                                help="Faixas: grupos de tamanho parecido (5, ou 3 quando há poucos territórios; com menos de 5, um tom "
                                     "por território), bom para ver "
                                     "posição relativa. Contínua: a cor acompanha o valor"
                                     + (" (em escala logarítmica)." if I.log else "."))
            r2.caption("Grupos de mesmo tamanho: mostra quem está no topo ou no fim." if mode_lbl.startswith("Faixas")
                       else "A cor segue o valor: mostra as distâncias entre territórios.")
        rk = snap(lvl)
        if len(rk) < (5 if lvl != "Grande Região" else 1):
            st.warning("Poucos territórios com dado nesta combinação de filtros.")
        else:
            # posição pela polaridade da ficha: 1º = melhor situação (sem polaridade, 1º = maior valor);
            # empatados dividem a posição. A ordem da tabela só muda a leitura, não a posição.
            rk["pos"] = data.ranks(rk.valor, I.polarity)
            rk = rk.sort_values(["pos", "label"]).reset_index(drop=True)
            vd = variacao_desde(lvl, parte=AL_ONLY)
            rk["var"] = rk.cod.map(vd["var"])
            rk["ano0"] = rk.cod.map(vd["ano0"])
            rk["v0"] = rk.cod.map(vd["v0"])
            rk["share"] = rk.valor / rk.valor.sum() * 100 if I.additive else np.nan
            rk["faixa"] = (data.bands(rk.valor).astype(int) + 1).map(lambda i: f"Faixa {i}")
            em_faixas = mode_lbl.startswith("Faixas")
            cor_faixa = charts.band_colors(I, rk.faixa.nunique())  # as mesmas cores da legenda do mapa
            rk["cor"] = None if em_faixas else charts.continuous_colors(rk.valor, I)  # escala contínua do mapa
            marca_al = not AL_ONLY and lvl != "Grande Região" and rk.al.fillna(False).astype(bool).any()
            parciais = sorted(u for u in rk.uf.unique() if u in PARCIAL) if lvl == "Estado" else []
            # valor usado nos estados só em parte: o da parcela que fica na região (se calculado) ou o do estado inteiro
            aplicada = lvl == "Estado" and bool(rk.parcela.any())
            modo_mr = "parcela" if aplicada else ("sem_parcela" if (AL_ONLY and lvl == "Estado" and D["al_parte_ind"]) else "inteiro")
            sentido = {1: "↑ maior é melhor", -1: "↓ menor é melhor"}.get(I.polarity, "sem polaridade")

            def resumo():
                """Faixa de resumo na largura toda: mediana, média, maior e menor, no mesmo estilo dos cartões do
                painel; maior e menor coloridos pela polaridade (destaque = melhor situação, vermelho = pior)."""
                lo, hi = rk.loc[rk.valor.idxmin()], rk.loc[rk.valor.idxmax()]
                cor_hi, cor_lo = {1: ("hi", "lo"), -1: ("lo", "hi")}.get(I.polarity, ("", ""))
                if sim_nao:  # quantos têm e quantos não têm; nos estados, a maior e a menor parte de municípios com o item
                    n1 = int((rk.valor > 0).sum())
                    tot = f"{len(rk):,}".replace(",", ".")
                    cards = [theme.kpi("Com o item", f"{n1:,}".replace(",", "."),
                                       f"{fmt.pct(n1 / len(rk) * 100)} dos {tot} municípios", "✓", cor_hi),
                             theme.kpi("Sem o item", f"{len(rk) - n1:,}".replace(",", "."),
                                       f"{fmt.pct((len(rk) - n1) / len(rk) * 100)} dos {tot} municípios", "✗", cor_lo)]
                    uf_ = rk.assign(tem=rk.valor > 0, uf=rk.uf.astype(str)).groupby("uf").tem.agg(["mean", "sum", "count"])
                    if len(uf_) > 1:
                        def estado(v: float, titulo: str, icone: str, cor: str) -> str:
                            ufs_v = list(uf_.index[uf_["mean"] == v])  # estados empatados nessa parte
                            sub = (f"{NOME_UF[ufs_v[0]]}: {int(uf_.loc[ufs_v[0], 'sum'])} de {int(uf_.loc[ufs_v[0], 'count'])} "
                                   "municípios" if len(ufs_v) == 1 else "empatados: " + ", ".join(ufs_v))
                            return theme.kpi(titulo, fmt.pct(v * 100), sub, icone, cor)
                        cards += [estado(uf_["mean"].max(), "Estado com a maior parte", "▲", cor_hi),
                                  estado(uf_["mean"].min(), "Estado com a menor parte", "▼", cor_lo)]
                    for c, html_card in zip(st.columns(4), cards):
                        c.markdown(html_card, unsafe_allow_html=True)
                    st.caption(f"{YEAR} · {escopo(lvl, len(rk))}. Indicador sim/não por município: no lugar de mediana e "
                               "média, quantos municípios têm o item e, por estado, a parte dos municípios que têm.")
                    return
                v_med, v_mean, v_hi, v_lo = I.fmt_col([rk.valor.median(), rk.valor.mean(), hi.valor, lo.valor])  # mesma escala
                cards = [theme.kpi("Mediana", v_med, "o valor do meio", "½"),
                         theme.kpi("Média", v_mean, "soma ÷ nº de territórios", "x̄"),
                         theme.kpi("Maior valor", v_hi, hi.label, "▲", cor_hi),
                         theme.kpi("Menor valor", v_lo, lo.label, "▼", cor_lo)]
                for c, html_card in zip(st.columns(4), cards):
                    c.markdown(html_card, unsafe_allow_html=True)
                st.caption(f"{YEAR} · {escopo(lvl, len(rk))} · {I.unit}. **Mediana**: metade dos territórios fica acima e "
                           "metade abaixo. **Média**: puxada para cima por valores muito altos, por isso as duas podem "
                           "ser bem diferentes.")

            def tabela():
                ordens = (["Melhores primeiro", "Piores primeiro"] if I.polarity
                          else ["Maiores primeiro", "Menores primeiro"])
                topo = st.container()  # o título vai no topo da coluna, mas depende da busca feita logo abaixo
                t1, t2 = st.columns([1.5, 1])
                # muitos empatados no 1º lugar (ex.: 155 municípios sem desmatamento): a tabela abre pelo outro lado,
                # onde está a informação; a escolha volta ao padrão quando muda o indicador ou o nível
                padrao_ordem = ordens[1] if int((rk.pos == 1).sum()) > max(10, .05 * len(rk)) else ordens[0]
                if st.session_state.get("_mr_ordem_de") != (IND, lvl):
                    st.session_state["w_mr_ordem"] = padrao_ordem
                    st.session_state["_mr_ordem_de"] = (IND, lvl)
                ordem = t1.radio("Ordem da tabela", ordens, horizontal=True, key=state("w_mr_ordem", padrao_ordem, ordens))
                busca = t2.text_input("Buscar na tabela", placeholder="ex.: belem", key=state("w_mr_busca", ""),
                                      help="Só filtra as linhas da tabela, sem diferenciar acentos nem maiúsculas; as "
                                           "posições continuam as do ranking completo.")
                view = rk[rk.label.map(sem_acento).str.contains(sem_acento(busca), regex=False)] if busca else rk
                if ordem == ordens[1]:
                    view = view.iloc[::-1]
                # ano de partida da variação: no título quando é o mesmo para todos, numa coluna quando varia
                anos0 = rk.ano0.dropna().unique()
                VAR = f"Variação desde {int(anos0[0])}" if len(anos0) == 1 else "Variação"
                tbl = pd.DataFrame({
                    "Posição": view.pos, "Território": view.label,  # o rótulo de município já traz a UF
                    f"{I.label}": pd.Series(I.fmt_col(rk.valor), index=rk.index).loc[view.index],  # mesma escala em todas
                    VAR: view["var"].map(I.fmt_diff),
                    **({"Desde": view.ano0.astype("Int64").astype(str).replace("<NA>", "—")} if len(anos0) > 1 else {}),
                    "Participação (%)": view.share.map(lambda v: fmt.pct(v, 2)), "Faixa": view.faixa.str[-1]})
                if not em_faixas:  # na escala contínua não há faixas: a cor do mapa vai no próprio valor
                    tbl = tbl.drop(columns=["Faixa"])
                if not I.additive:
                    tbl = tbl.drop(columns=["Participação (%)"])
                # larguras em pixels somando cerca de 600, para a tabela caber ao lado do mapa sem rolagem lateral;
                # o título do valor é "Valor" (o nome do indicador já está no título e a unidade, na ajuda)
                cfg = {"Posição": st.column_config.NumberColumn(
                           width=58, help=data.rank_rule(I.polarity) + ". Territórios com o mesmo valor dividem a "
                                          "posição."),
                       "Território": st.column_config.TextColumn(width=135),
                       f"{I.label}": st.column_config.TextColumn("Valor", width=90, help=f"{I.label} · {I.unit}, em {YEAR}"),
                       VAR: st.column_config.TextColumn(
                           width=155 if len(anos0) == 1 else 90,
                           help={"pct": "Variação relativa (%)", "pp": "Diferença em pontos percentuais (p.p.)",
                                 "pts": "Diferença em pontos do índice"}[I.delta]
                                + f" do primeiro ano com dado até {YEAR}"
                                + (", em azul quando a situação melhorou e em vermelho quando piorou." if I.polarity
                                   else " (indicador sem polaridade: sem cor de melhor ou pior).")),
                       "Desde": st.column_config.TextColumn(width=52, help="Ano de partida da variação, que difere "
                                                                           "entre territórios conforme os dados."),
                       "Participação (%)": st.column_config.TextColumn(
                           "Parte (%)", width=84, help="Parte do total somado de todos os territórios do ranking."),
                       "Faixa": st.column_config.TextColumn(
                           width=48, help="1 = faixa dos menores valores … última = maiores valores. Mesmas faixas e "
                                          "cores do mapa.")}

                cor_sit = {1: f"color:{theme.MELHOR}; font-weight:700", -1: f"color:{theme.PIOR}; font-weight:700"}
                css_var = [cor_sit.get(I.situacao(d), "") for d in view["var"]]
                sty = tbl.style.apply(lambda _: css_var, subset=[VAR])
                if em_faixas:
                    sty = sty.map(lambda v: cheia(cor_faixa[int(v) - 1]), subset=["Faixa"])
                else:
                    cores_v = view.cor.values
                    sty = sty.apply(lambda _: [cheia(c) for c in cores_v], subset=[f"{I.label}"])

                with topo:
                    theme.title(f"Ranking de {charts.low(I.label)}: {escopo(lvl)}",
                                f"{YEAR} · {len(rk):,} no ranking".replace(",", ".")
                                + (f" · {len(view)} encontrados para '{busca}'" if busca else "")
                                + f" · {data.rank_rule(I.polarity)}" + f'<span class="sentido">{sentido}</span>')
                st.markdown('<div class="hint"><div class="i">↗</div><div><b>Clique em uma linha</b> para abrir o '
                            "perfil completo do território na aba <b>Perfil do Território</b>.</div></div>",
                            unsafe_allow_html=True)
                key = f"mr_tabela_{st.session_state.get('mr_tabela_n', 0)}"
                linhas = [(str(r.label), str(r.uf)) for r in view.itertuples()]
                st.dataframe(sty, width="stretch", hide_index=True, height=min(520, 35 * (len(tbl) + 1) + 3),
                             column_config=cfg, on_select=partial(clique_ranking, key, lvl, linhas),
                             selection_mode="single-row", key=key)
                if parciais:
                    st.caption(nota_parcial(modo_mr))
                theme.como_ler(f"<b>Posição</b>: {data.rank_rule(I.polarity).lower()}; empatados dividem a posição. "
                               "<b>Variação</b>: quanto o território mudou desde o primeiro ano com dado"
                               + (" (verde = melhorou, vermelho = piorou)" if I.polarity else "")
                               + (". <b>Parte (%)</b>: fatia do território no total somado de todos do ranking" if I.additive else "")
                               + ". Clique numa linha para ver o perfil completo do território.")
                nome_var = {"pct": "variacao_pct", "pp": "variacao_pp", "pts": "variacao_pontos"}[I.delta]
                st.download_button("Baixar ranking (CSV)",
                                   rk[["pos", "label", "uf", "valor", "var", "ano0", "share", "faixa"]]
                                   .rename(columns={"pos": "posicao", "label": "territorio", "var": nome_var,
                                                    "ano0": "variacao_desde", "share": "participacao_pct"})
                                   .assign(id_indicador=IND, indicador=I.label, fonte=D["meta"][IND]["source"])
                                   .to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig"),
                                   f"ranking_{lvl}_{YEAR}.csv", "text/csv")

            def tabela_sim_nao():
                """Sim/não por município: lista de quem tem e quem não tem, sem posição (os que têm empatam todos),
                com o que mudou desde o primeiro ano com dado (passou a ter, deixou de ter ou igual)."""
                n1 = int((rk.valor > 0).sum())
                ordens = ["Sem o item primeiro", "Com o item primeiro"]
                padrao_ordem = ordens[0] if n1 >= len(rk) - n1 else ordens[1]  # abre pelo grupo menor, onde está a informação
                topo = st.container()
                t1, t2 = st.columns([1.5, 1])
                if st.session_state.get("_mr_ordem_sn_de") != (IND, lvl):
                    st.session_state["w_mr_ordem_sn"] = padrao_ordem
                    st.session_state["_mr_ordem_sn_de"] = (IND, lvl)
                ordem = t1.radio("Ordem da tabela", ordens, horizontal=True, key=state("w_mr_ordem_sn", padrao_ordem, ordens))
                busca = t2.text_input("Buscar na tabela", placeholder="ex.: belem", key=state("w_mr_busca", ""),
                                      help="Só filtra as linhas da tabela, sem diferenciar acentos nem maiúsculas.")

                def mudou(r) -> str:
                    if fmt.isna(r.ano0):
                        return "—"
                    antes, agora = r.v0 > 0, r.valor > 0
                    return "igual" if antes == agora else "passou a ter" if agora else "deixou de ter"
                mud = pd.Series([mudou(r) for r in rk.itertuples()], index=rk.index)
                base = rk.sort_values(["valor", "label"], ascending=[ordem == ordens[0], True])
                view = base[base.label.map(sem_acento).str.contains(sem_acento(busca), regex=False)] if busca else base
                anos0 = rk.ano0.dropna().unique()
                MUD = f"Mudança desde {int(anos0[0])}" if len(anos0) == 1 else "Mudança"
                tbl = pd.DataFrame({
                    "Território": view.label, "Valor": view.valor.map(charts.sim_nao_txt), MUD: mud.loc[view.index],
                    **({"Desde": view.ano0.astype("Int64").astype(str).replace("<NA>", "—")} if len(anos0) > 1 else {})})
                cfg = {"Território": st.column_config.TextColumn(width=220),
                       "Valor": st.column_config.TextColumn(width=70, help=f"{I.label}: Sim ou Não em {YEAR}. Mesmas cores "
                                                                            "do mapa."),
                       MUD: st.column_config.TextColumn(width=160 if len(anos0) == 1 else 110,
                                                        help=f"O que mudou do primeiro ano com dado até {YEAR}"
                                                             + (", em verde quando a situação melhorou e em vermelho quando "
                                                                "piorou." if I.polarity else ".")),
                       "Desde": st.column_config.TextColumn(width=52, help="Ano de partida da comparação, que difere "
                                                                           "entre municípios conforme os dados.")}
                cor_sit = {1: f"color:{theme.MELHOR}; font-weight:700", -1: f"color:{theme.PIOR}; font-weight:700"}
                sinal = {"passou a ter": 1, "deixou de ter": -1}
                css_mud = [cor_sit.get(I.situacao(sinal.get(m, 0)), "") for m in tbl[MUD]]
                cores_v = [cor_faixa[int(f[-1]) - 1] for f in view.faixa]
                sty = (tbl.style.apply(lambda _: [cheia(c) for c in cores_v], subset=["Valor"])
                       .apply(lambda _: css_mud, subset=[MUD]))
                with topo:
                    theme.title(f"{I.label}: quem tem e quem não tem",
                                f"{YEAR} · {escopo(lvl, len(rk))} · {n1:,} com o item e {len(rk) - n1:,} sem".replace(",", ".")
                                + (f" · {len(view)} encontrados para '{busca}'" if busca else ""))
                st.markdown('<div class="hint"><div class="i">↗</div><div><b>Clique em uma linha</b> para abrir o '
                            "perfil completo do território na aba <b>Perfil do Território</b>.</div></div>",
                            unsafe_allow_html=True)
                key = f"mr_tabela_{st.session_state.get('mr_tabela_n', 0)}"
                linhas = [(str(r.label), str(r.uf)) for r in view.itertuples()]
                st.dataframe(sty, width="stretch", hide_index=True, height=min(520, 35 * (len(tbl) + 1) + 3),
                             column_config=cfg, on_select=partial(clique_ranking, key, lvl, linhas),
                             selection_mode="single-row", key=key)
                theme.como_ler(f"<b>Valor</b>: Sim ou Não em {YEAR}, com a mesma cor do mapa. <b>Mudança</b>: o que mudou "
                               "desde o primeiro ano com dado: passou a ter, deixou de ter ou ficou igual"
                               + (" (verde = melhorou, vermelho = piorou)" if I.polarity else "")
                               + ". Clique numa linha para ver o perfil completo do município.")
                st.download_button("Baixar lista (CSV)",
                                   rk.sort_values(["valor", "label"], ascending=[False, True])
                                   .assign(tem_item=rk.valor.map(charts.sim_nao_txt), mudanca=mud)
                                   [["label", "uf", "valor", "tem_item", "mudanca", "ano0"]]
                                   .rename(columns={"label": "territorio", "ano0": "mudanca_desde"})
                                   .assign(id_indicador=IND, indicador=I.label, fonte=D["meta"][IND]["source"])
                                   .to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig"),
                                   f"lista_{lvl}_{YEAR}.csv", "text/csv")

            resumo()
            if tem_mapa:
                mc, side = st.columns([1.05, 1], gap="large")
                with mc:
                    destaque = " · contorno forte = Amazônia Legal" if marca_al else ""
                    if parciais:
                        nomes = ", ".join(NOME_UF[u] for u in parciais)
                        destaque += (f" · {nomes}: só a parte na Amazônia Legal (contorno forte)" if aplicada
                                     else f" · {nomes}: estado inteiro; o contorno forte marca só a parte na região")
                    theme.title(f"{I.label} por {lvl.lower()}", f"{YEAR} · {escopo(lvl, len(rk))}{destaque}")
                    plot(charts.choropleth(rk, I, lvl, "faixas" if mode_lbl.startswith("Faixas") else "continua",
                                           **map_view(lvl, 640 if lvl != "Grande Região" else 560), height=640 if lvl != "Grande Região" else 560, destaque_al=marca_al,
                                           al_parcial=tuple(PARCIAL), legenda=True), "map_main")
                    plural_lv = {"Município": "municípios", "Estado": "estados", "Grande Região": "regiões"}[lvl]
                    explica = ((f"os {plural_lv} são divididos em grupos de tamanho parecido, do menor ao maior valor; "
                                "mais escuro = valor maior. Serve para ver quem está no topo ou no fim." if len(rk) >= 5 else
                                f"com poucos {plural_lv}, cada um tem o seu tom, do menor ao maior valor; mais escuro = "
                                "valor maior.")
                               if mode_lbl.startswith("Faixas") else
                               "a cor acompanha o valor: quanto mais escura, maior. Diferenças grandes de cor = distâncias "
                               "grandes de valor." + (" A escala é logarítmica (cada tom multiplica o valor)." if I.log else ""))
                    if lvl == "Município" and charts.esparso(rk) and not sim_nao:
                        explica += f" Mais da metade dos {plural_lv} tem zero e fica na cor mais clara."
                    if sim_nao:
                        n1 = int((rk.valor > 0).sum())
                        theme.como_ler("cada município aparece em uma de duas cores: a mais escura marca quem tem o item "
                                       "(Sim), e a mais clara, quem não tem (Não)."
                                       + (" Aqui, ter o item é a situação pior." if I.polarity < 0 else ""),
                                       f"<b>{n1:,}</b> de {len(rk):,} municípios têm o item ".replace(",", ".")
                                       + f"({fmt.pct(n1 / len(rk) * 100)}).")
                    else:
                        theme.como_ler(explica + COR_TXT[I.polarity], extremos_txt(rk))
                with side:
                    (tabela_sim_nao if sim_nao else tabela)()
            else:
                (tabela_sim_nao if sim_nao else tabela)()
        if I.kind == "moeda":
            st.markdown('<div class="note">Valores a preços correntes (nominais): comparações entre anos incluem '
                        'inflação.</div>', unsafe_allow_html=True)

# =========================================================================== #
# 5. SÉRIES TEMPORAIS
# =========================================================================== #
with T["Séries Temporais"]:
    if T["Séries Temporais"].open:
        barra_filtros()
        st.markdown("Compare como o indicador evoluiu em territórios de qualquer nível: primeiro escolha **quais "
                    "territórios**, depois **como mostrar**.")
        niveis_ts = D["meta"].get(IND, {}).get("levels", [])
        ano_unico = len(years) == 1
        sem_evol = sem_evolucao()  # quebra de método (ex.: favelas): sem índice, variação nem ritmo para mostrar
        tem_br, tem_al = "Brasil" in niveis_ts, "Amazônia Legal" in niveis_ts
        # série do Brasil por ano: base da medida "em relação ao Brasil" (existe só se o indicador tem Brasil e mais de um ano)
        ref_br = (data.series(D, [BRASIL], IND).dropna(subset=["valor"]).set_index("ano").valor if tem_br
                  else pd.Series(dtype=float))
        tem_ref = (not ano_unico) and len(ref_br) > 1
        REL_LBL = "Participação no Brasil (%)" if I.additive else "Em relação ao Brasil (Brasil = 100)"

        st.markdown('<div class="secoes-tit">1 · Quais territórios</div>', unsafe_allow_html=True)
        # linha 1: três campos; linha 2: três campos (mesma divisão, tudo alinhado); linha 3: o campo de municípios
        q0, q1, q2 = st.columns(3, gap="medium")
        with q0:
            use_br = st.checkbox("Brasil", disabled=not tem_br,
                                 key=state("w_ts_br", tem_br, [True, False] if tem_br else [False]))
            use_al = st.checkbox("Amazônia Legal", disabled=not tem_al,
                                 key=state("w_ts_al", tem_al, [True, False] if tem_al else [False]))
        regs = data.territories(D, "Grande Região")
        ests = data.territories(D, "Estado")
        muns = data.territories(D, "Município")
        reg_ops = regs.label.tolist() if "Grande Região" in niveis_ts else []
        est_ops = ests.label.tolist() if "Estado" in niveis_ts else []
        tem_mun = "Município" in niveis_ts
        with q1:
            r_sel = st.multiselect("Grandes Regiões", reg_ops, disabled=not reg_ops,
                                   placeholder="Escolha as regiões" if reg_ops else "Sem dados nesta série",
                                   key=state("w_ts_reg", [], reg_ops))
        with q2:
            e_sel = st.multiselect("Estados", est_ops, disabled=not est_ops,
                                   placeholder="Escolha os estados" if est_ops else "Sem dados nesta série",
                                   key=state("w_ts_est", [], est_ops))

        # municípios: três filtros que só encurtam a lista de escolha (abrangência, critério e valores) e, abaixo, o
        # campo de municípios, que é o que vai para o gráfico. Um critério por vez, com a contagem de cada opção, para
        # a lista nunca ficar vazia por combinações.
        carac = D["carac"]
        cods = muns.cod.astype(int)
        criterios = {"Sem filtro": None}  # rótulo -> (série por município, ordem dos valores ou None, é Sim/Não)
        if carac is not None:
            sn = lambda c: cods.map(carac[c]).fillna(False).astype(bool)  # noqa: E731
            criterios |= {"Município de fronteira": (sn("fronteira"), None, True),
                          "Sede de região imediata": (sn("sede_imediata"), None, True)}
        criterios["UF"] = (muns.uf, None, False)
        if D["porte"] is not None:
            criterios["Porte (habitantes)"] = (cods.map(D["porte"]), [p[0] for p in PORTES], False)
        if carac is not None:
            criterios |= {"Tipologia PNDR": (cods.map(carac.pndr), None, False),
                          "Classe do IDHM (2010)": (cods.map(carac.idhm), ORDEM_CLASSES, False),
                          "Região Geográfica Intermediária": (cods.map(carac.rg_intermediaria), None, False),
                          "Região Geográfica Imediata": (cods.map(carac.rg_imediata), None, False)}
        f0, f1, f2 = st.columns(3, gap="medium")
        rec_m = f0.radio("Abrangência dos municípios", list(RECORTES), format_func=RECORTES.get, horizontal=True,
                         disabled=not tem_mun, key=state("w_ts_rec", "Amazônia Legal", list(RECORTES)),
                         help="De onde vêm os municípios da lista. Só encurta a lista: o gráfico mostra os que você "
                              "escolher nela.")
        base = (cods.map(carac.al).fillna(False).astype(bool)
                if rec_m == "Amazônia Legal" and carac is not None else pd.Series(True, index=muns.index))
        crit = f1.selectbox("Filtrar a lista por", list(criterios), disabled=not tem_mun,
                            key=state("w_ts_crit", "Sem filtro", list(criterios)),
                            help="Mostra na lista só os municípios de um grupo: fronteira, estado, porte, tipologia "
                                 "PNDR, IDHM, região geográfica…")
        lista = base
        if crit != "Sem filtro":
            serie, ordem, bool_ = criterios[crit]
            if bool_:
                lista = base & serie
                f2.caption(f"{int(lista.sum()):,} municípios nesta abrangência.".replace(",", "."))
            else:
                cont = serie[base].value_counts()
                pool = [v for v in (ordem or sorted(cont.index)) if v in cont.index]
                vals = f2.multiselect("Valores", pool, placeholder="Todos", key=state(f"w_ts_val_{crit}", [], pool),
                                      format_func=lambda v: f"{v} ({int(cont[v]):,})".replace(",", "."))
                lista = base & serie.isin(vals) if vals else base
        escolhidos = set(st.session_state.get("w_ts_mun", []))  # o que já foi escolhido fica, mesmo fora da lista
        mun_ops = muns[lista | muns.label.isin(escolhidos)].label.tolist() if tem_mun else []
        m_sel = st.multiselect("Municípios", mun_ops, disabled=not mun_ops,
                               placeholder=(f"Digite o nome · {int(lista.sum()):,} município"
                                            f"{'s' * (int(lista.sum()) != 1)} na lista".replace(",", ".")
                                            if mun_ops else "Sem dados nesta série"),
                               help="Digite para buscar; para os de um estado, digite a sigla entre parênteses, "
                                    "ex.: (PA). Com muitos territórios o gráfico fica difícil de ler: até 8 costuma "
                                    "funcionar bem.",
                               key=state("w_ts_mun", [], mun_ops))

        st.markdown('<div class="secoes-tit" style="margin-top:18px">2 · Como mostrar</div>', unsafe_allow_html=True)
        medidas = ["Valor"] if ano_unico or sem_evol else ["Valor", "Índice (base 100)", "Variação anual"]
        if tem_ref:
            medidas.append(REL_LBL)
        un_var = "%" if I.delta == "pct" else I.delta_unit
        legendas = {"Valor": f"{I.unit[:1].upper() + I.unit[1:]}.",
                    "Índice (base 100)": "Ritmo de crescimento: todos começam em 100; 110 = 10% a mais.",
                    "Variação anual": f"Quanto mudou de um ano para o outro, em {un_var}.",
                    REL_LBL: ("Que parte do total do Brasil o território tem, em %." if I.additive else
                              "Compara com o Brasil no mesmo ano: 120 = 20% acima do Brasil.")}
        mode_lbl = st.radio("Medida", medidas, horizontal=True,
                            key=state("w_ts_mode", "Valor" if ano_unico or sem_evol or not I.additive
                                      else "Índice (base 100)", medidas),
                            help="Use **Valor** para ver o tamanho de cada território; **Índice** para comparar o "
                                 "ritmo de territórios de tamanhos muito diferentes (ex.: Brasil e um município); "
                                 "**Variação anual** para achar anos de alta ou queda forte"
                                 + ("; **em relação ao Brasil**, para ver se o território se aproxima ou se afasta da "
                                    "média nacional." if tem_ref else "."))
        st.caption(legendas[mode_lbl])
        c_per, c_rot, c_log = st.columns([2, 1, 1], gap="medium", vertical_alignment="bottom")
        slot_per = c_per.container()  # período e escala são preenchidos depois, quando já há dados escolhidos
        rot_ts = c_rot.checkbox("Mostrar valores nos pontos", key=state("w_ts_rot", True),
                                help="Escreve o valor de cada ponto (ou barra) no gráfico. Com 3 territórios ou mais, só o "
                                     "primeiro e o último ano de cada um; passar o mouse mostra o valor de qualquer ano.")
        slot_log = c_log.container()
        mode = {"Valor": "valor", "Índice (base 100)": "indice", "Variação anual": "var", REL_LBL: "rel"}[mode_lbl]
        if PARCIAL and use_al:
            st.caption(nota_al())
        tids = ([BRASIL] if use_br else []) + ([AMZ] if use_al else [])
        tids += regs[regs.label.isin(r_sel)].tid.tolist() + ests[ests.label.isin(e_sel)].tid.tolist()
        tids += muns[muns.label.isin(m_sel)].tid.tolist()
        sr = data.series(D, tids, IND) if tids else None
        if not tids:
            st.info("Selecione ao menos um território.")
        elif sr.valor.dropna().empty:  # ex.: indicador só municipal com só Brasil e Amazônia Legal marcados
            niveis_ind = [n.lower() for n in D["meta"].get(IND, {}).get("levels", [])]
            st.info(f"Nenhum dos territórios escolhidos tem dado de {charts.low(I.label)}. Este indicador existe para: "
                    f"{', '.join(niveis_ind)}. Escolha territórios desses níveis acima.")
        else:
            sr = periodo(sr, "w_per_ts", slot_per)  # faixa de anos de todos os gráficos de evolução desta aba
            # quebra de método: o valor mostra a série toda; índice, variação anual e ritmo médio, só o trecho
            # comparável com o último ano do período (ex.: população em 2026, de 2024 em diante)
            sr_cmp, aviso_q = trecho_comparavel(sr)
            # escala log: vem ligada quando um território é muito maior que os outros (ex.: Brasil ao lado de
            # municípios), senão as linhas menores ficam achatadas no pé do gráfico; volta ao padrão quando muda o
            # indicador ou a seleção
            ult = sr.dropna(subset=["valor"]).groupby("tid").valor.last()
            pode_log = bool(len(ult) and (sr.valor.dropna() > 0).all())
            assim = pode_log and len(ult) > 1 and ult.max() > 20 * ult.min()
            if st.session_state.get("_ts_log_de") != (IND, tuple(tids)):
                st.session_state["w_ts_log"] = assim
                st.session_state["_ts_log_de"] = (IND, tuple(tids))
            log = False
            if mode == "valor":  # a escala só vale para o valor; nas outras medidas o controle nem aparece
                with slot_log:
                    log = st.checkbox("Escala logarítmica", disabled=not pode_log, key=state("w_ts_log", assim),
                                      help="Mostra crescimentos iguais com a mesma inclinação, mesmo entre territórios de "
                                           "tamanhos muito diferentes. Liga sozinha quando o maior território vale mais "
                                           "de 20 vezes o menor.") and pode_log
            titulo = {"valor": charts.axis_label(I), "indice": f"Crescimento de {charts.low(I.label)} (índice)",
                      "var": f"Variação anual de {charts.low(I.label)}",
                      "rel": (f"Participação no Brasil: {charts.low(I.label)}" if I.additive
                              else f"{I.label} em relação ao Brasil")}[mode]
            # na medida "em relação ao Brasil" o Brasil seria sempre 100: sai do gráfico, salvo se for o único escolhido
            sr_main = sr_cmp if mode in ("indice", "var") else sr
            sr_main = sr_main[sr_main.tid != BRASIL] if mode == "rel" and (sr.tid != BRASIL).any() else sr_main
            theme.title(f"{titulo} nos {sr_main.tid.nunique()} territórios escolhidos",
                        (f"Valores de {int(sr.ano.iloc[0])}; único ano disponível nesta série" if ano_unico else
                         "Cada barra é a variação em relação ao ano anterior com dado; anos sem dado ficam sem barra"
                         if mode == "var" else
                         "Linhas ligam os anos com dado; trechos pontilhados atravessam anos sem dado")
                        + ("; base 100 = primeiro ano com valor diferente de zero" if mode == "indice" else "")
                        + ("; em cada ano, o Brasil vale 100" if mode == "rel" and not I.additive else ""))
            if mode == "rel" and not (sr.tid != BRASIL).any():
                st.info("Só o Brasil foi escolhido, e ele é a referência (sempre 100). Escolha também outro território acima.")
            plot(charts.lines(sr_main, I, mode, log and mode == "valor", rotulos=rot_ts, height=470 if rot_ts else 430,
                              ref=ref_br), "ts_main")
            if mode == "var" and (charts.transform(sr_cmp, "var", I).get("dy", pd.Series(dtype=float)) > 1).any():
                st.caption("Valores com \\*: depois de anos sem dado, é a média por ano desde o último ano com dado.")
            if aviso_q:
                st.caption(aviso_q)
            # como ler + o que a seleção mostra agora
            tr = charts.transform(sr_main, mode, I, ref_br).dropna(subset=["y"])
            fim = tr.sort_values("ano").groupby("label").tail(1)
            pol = {1: " Neste indicador, maior é melhor.", -1: " Neste indicador, menor é melhor."}.get(I.polarity, "")
            leitura = ""
            if mode == "valor":
                explica = (f"cada linha mostra o valor ano a ano (unidade: {charts.low(I.unit)}); quanto mais alta, maior."
                           + (" Na escala logarítmica, linhas paralelas crescem no mesmo ritmo." if log else "") + pol)
                if len(fim) > 1:
                    mx, mn = fim.loc[fim.y.idxmax()], fim.loc[fim.y.idxmin()]
                    leitura = (f"No último ano com dado, o maior valor é de <b>{mx.label}</b> ({I.fmt(mx.y)}, {int(mx.ano)}) "
                               f"e o menor, de <b>{mn.label}</b> ({I.fmt(mn.y)}, {int(mn.ano)}).")
            elif mode == "indice":
                explica = ("todas as linhas partem de 100 no primeiro ano com dado. 110 quer dizer 10% a mais que no "
                           "início; 95, 5% a menos. Assim dá para comparar o ritmo de territórios de tamanhos muito "
                           "diferentes: a linha mais inclinada é a que mudou mais." + pol)
                if len(fim) > 1:
                    ini = tr.sort_values("ano").groupby("label").ano.first()
                    mx, mn = fim.loc[fim.y.idxmax()], fim.loc[fim.y.idxmin()]
                    pct = lambda r: ("+" if r.y >= 100 else "−") + fmt.num(abs(r.y - 100), 1) + "%"  # noqa: E731
                    leitura = (f"O índice termina mais alto em <b>{mx.label}</b> ({pct(mx)} de {int(ini[mx.label])} a "
                               f"{int(mx.ano)}) e mais baixo em <b>{mn.label}</b> ({pct(mn)} de {int(ini[mn.label])} a "
                               f"{int(mn.ano)}).")
                    if I.polarity:  # quem evoluiu melhor depende de o indicador ser "maior" ou "menor é melhor"
                        melhor = mx if I.polarity > 0 else mn
                        leitura += f" Como {'maior' if I.polarity > 0 else 'menor'} é melhor, <b>{melhor.label}</b> teve a melhor evolução."
            elif mode == "rel":
                pri = tr.sort_values("ano").groupby("label").head(1).set_index("label")
                partes = []
                for r in fim.itertuples():
                    if r.label == "Brasil":
                        continue
                    y0 = float(pri.loc[r.label, "y"]); a0 = int(pri.loc[r.label, "ano"])
                    if I.additive:
                        partes.append(f"<b>{r.label}</b>: {fmt.num(r.y, 1)}% do Brasil em {int(r.ano)} "
                                      f"(era {fmt.num(y0, 1)}% em {a0})")
                    else:
                        d1, d0 = abs(r.y - 100), abs(y0 - 100)
                        if abs(r.y - y0) <= 0.5:
                            mov = "manteve a distância do Brasil"
                        elif I.polarity:  # com polaridade, o que importa é se a situação relativa melhorou ou piorou
                            mov = ("melhorou em relação ao Brasil" if (r.y - y0) * I.polarity > 0
                                   else "piorou em relação ao Brasil")
                        else:
                            mov = "aproximou-se do Brasil" if d1 < d0 else "afastou-se do Brasil"
                        partes.append(f"<b>{r.label}</b>: {fmt.num(d1, 1)}% {'acima' if r.y > 100 else 'abaixo'} do Brasil "
                                      f"em {int(r.ano)} (em {a0}: {fmt.num(d0, 1)}% {'acima' if y0 > 100 else 'abaixo'}), "
                                      f"{mov}")
                if I.additive:
                    explica = ("cada linha mostra que parte do total do Brasil o território tem, em %, ano a ano. Linha "
                               "subindo: o território ganha peso no país.")
                else:
                    explica = ("cada linha compara o valor do território com o do Brasil no mesmo ano: 100 = igual ao "
                               "Brasil; 120 = 20% acima; 80 = 20% abaixo."
                               + {1: " Como maior é melhor, acima de 100 é situação melhor que a do Brasil.",
                                  -1: " Como menor é melhor, abaixo de 100 é situação melhor que a do Brasil."}.get(
                                      I.polarity, ""))
                leitura = " · ".join(partes)
            else:
                explica = (f"cada ponto é quanto o valor mudou em relação ao ano anterior com dado, em {un_var}. Acima "
                           "da linha do zero, aumentou; abaixo, diminuiu. Picos isolados costumam indicar mudança de "
                           "método ou um ano atípico." + pol)
                if len(fim) > 1:
                    mx, mn = fim.loc[fim.y.idxmax()], fim.loc[fim.y.idxmin()]
                    leitura = (f"Na última variação disponível, a maior foi a de <b>{mx.label}</b> ({I.fmt_diff(mx.y)} em "
                               f"{int(mx.ano)}) e a menor, a de <b>{mn.label}</b> ({I.fmt_diff(mn.y)} em {int(mn.ano)}).")
            theme.como_ler(explica, leitura)
            if sr.valor.isna().any():
                miss = sorted(sr[sr.valor.isna()].ano.unique())
                st.caption("Anos sem dado nas bases para este indicador: " + ", ".join(map(str, miss)) + "."
                           + ("" if sr.dropna(subset=["valor"]).ano.nunique() == 2
                              else " Os trechos pontilhados do gráfico atravessam esses anos."))

            if sr_cmp.dropna(subset=["valor"]).ano.nunique() > 1:
                st.markdown("---")
                h1, h2 = st.columns([1, 1.25])
                with h1:
                    medida = ("taxa composta (TCMA, % ao ano)" if I.delta == "pct"
                              else f"diferença média anual ({I.delta_unit} ao ano)")
                    theme.title(f"Variação média por ano de {charts.low(I.label)}",
                                f"{medida[0].upper() + medida[1:]}, do primeiro ao último ano com dado de cada território; "
                                "cor = nível do território")
                    rows = []
                    for t, g in sr_cmp.dropna(subset=["valor"]).groupby("tid", sort=False):
                        g = g.sort_values("ano")
                        rows.append(dict(label=g.label.iloc[0], nivel=g.nivel.iloc[0], tcma=I.rate(
                            g.valor.iloc[0], g.valor.iloc[-1], int(g.ano.iloc[-1] - g.ano.iloc[0])),
                            de=int(g.ano.iloc[0]), ate=int(g.ano.iloc[-1])))
                    cg = pd.DataFrame(rows, columns=["label", "nivel", "tcma", "de", "ate"]).dropna(subset=["tcma"])
                    cg = cg.sort_values("tcma")
                    un_a = "% ao ano" if I.delta == "pct" else f"{I.delta_unit} ao ano"
                    rot = [f"{I.fmt_diff(v)} ao ano ({a}–{b})".replace("% ao ano", "% a.a.") for v, a, b in
                           zip(cg.tcma, cg.de, cg.ate)]
                    fig = go.Figure(go.Bar(
                        x=cg.tcma, y=cg.label, orientation="h",
                        marker=dict(color=[theme.LEVEL_COLOR.get(n, theme.ACCENT) for n in cg.nivel], cornerradius=4),
                        customdata=rot,
                        hovertemplate="%{y}<br>%{customdata}<extra></extra>"))
                    # rótulos sempre à direita do zero, para não cobrir o nome quando a barra é negativa
                    fig.add_trace(go.Scatter(
                        x=cg.tcma.clip(lower=0), y=cg.label, mode="text", textposition="middle right", hoverinfo="skip",
                        text=[" " + r for r in rot],
                        textfont=dict(size=11), showlegend=False, cliponaxis=False))
                    lo, hi = min(0.0, cg.tcma.min()), max(0.0, cg.tcma.max())
                    fig.update_layout(height=max(260, 34 * len(cg) + 60), margin=dict(r=10), showlegend=False)
                    fig.update_xaxes(ticksuffix="%" if I.delta == "pct" else "", title=un_a,
                                     range=[lo - (hi - lo or 1) * 0.05 if lo < 0 else 0, hi + (hi - lo or 1) * 0.6])
                    plot(fig, "ts_cagr")
                    if len(cg):
                        top = cg.iloc[-1]
                        theme.como_ler(
                            ("é o crescimento médio por ano, como se o território tivesse crescido no mesmo ritmo todos os "
                             "anos do período (taxa composta). Ajuda a comparar períodos de tamanhos diferentes."
                             if I.delta == "pct" else
                             f"é a mudança média por ano, em {I.delta_unit}, do primeiro ao último ano com dado.")
                            + " Barra para a direita: aumentou; para a esquerda: diminuiu.",
                            f"<b>{top.label}</b> teve o maior ritmo: {I.fmt_diff(top.tcma)} por ano ({int(top.de)}–{int(top.ate)}).")
                with h2:
                    leg = ("verde: melhora · vermelho: piora" if I.polarity
                           else "azul: cresceu · marrom: caiu (indicador sem polaridade)")
                    theme.title(f"Variação de {charts.low(I.label)} a cada ano, por território",
                                f"{'% ao ano' if I.delta == 'pct' else I.delta_unit + ' ao ano'} em relação ao ano anterior "
                                f"com dado · {leg}")
                    plot(charts.growth_heatmap(sr_cmp, I), "ts_heat")
                    theme.como_ler("cada linha é um território e cada coluna, um ano. A cor mostra quanto mudou em relação "
                                   "ao ano anterior: " + ("verde quando a situação melhorou e vermelho quando piorou; "
                                                         if I.polarity else "azul quando aumentou e marrom quando diminuiu; ")
                                   + "quanto mais forte, maior a mudança. Uma coluna inteira da mesma cor indica um ano que "
                                     "afetou todos os territórios.")
                    if mode != "var" and (charts.transform(sr_cmp, "var", I).get("dy", pd.Series(dtype=float)) > 1).any():
                        st.caption("Valores com \\*: depois de anos sem dado, é a média por ano desde o último ano com dado.")

            st.markdown("---")
            # os demais indicadores de um território ficam no Perfil do Território: aqui só o atalho
            nomes = dict(zip(sr.tid, sr.label))
            opts_t = list(dict.fromkeys(sr.dropna(subset=["valor"]).tid))
            c_t, c_b = st.columns([2, 1], vertical_alignment="bottom", gap="medium")
            alvo = c_t.selectbox("Ver todos os indicadores de", opts_t, format_func=nomes.get,
                                 key=state("w_ts_perfil", AMZ if AMZ in opts_t else opts_t[0], opts_t),
                                 help="Abre o Perfil do Território com os indicadores de todas as dimensões, a posição entre os "
                                      "pares e a evolução do território escolhido.")
            c_b.button("Abrir no Perfil do Território →", on_click=abrir_por_tid, args=(alvo, "Séries Temporais"),
                       key="ts_abrir_perfil", width="stretch")

            with st.expander("Dados da seleção (tabela e download)"):
                # territórios nas linhas e anos nas colunas, já formatados; o CSV leva os números sem formatação
                tab = (sr.dropna(subset=["valor"]).pivot_table(index="label", columns="ano", values="valor", sort=False)
                       .reindex(columns=sorted(sr.ano.unique())))
                txt_tab = pd.DataFrame(np.array(I.fmt_col(tab.values.ravel())).reshape(tab.shape), index=tab.index,
                                       columns=tab.columns)  # a tabela inteira na mesma escala
                tab = txt_tab.rename(columns=lambda a: str(int(a)))
                st.dataframe(tab.rename_axis("Território"), width="stretch")
                st.caption(f"{I.label} · {I.unit}. — indica ano sem dado.")
                csv = sr.rename(columns={"label": "territorio", "nivel": "nivel", "ano": "ano", "valor": "valor"})
                csv = csv.assign(id_indicador=IND, indicador=I.label, fonte=D["meta"][IND]["source"])
                st.download_button("Baixar CSV", csv[["territorio", "nivel", "ano", "valor", "id_indicador", "indicador", "fonte"]]
                                   .to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig"),
                                   f"series_{IND}.csv", "text/csv")

# =========================================================================== #
# 7. COMPARAÇÕES: funções de apoio (grupo × demais e matriz de correlação)
# =========================================================================== #
FORCA = ((.2, "praticamente nenhuma"), (.4, "fraca"), (.6, "moderada"), (float("inf"), "forte"))
VAZIO_ZERO = "sem dado contam como zero"  # trecho da regra de agregação dos indicadores em que célula vazia = zero
COBERTURA_MATRIZ = .7  # % mínima dos municípios do recorte com dado para o indicador entrar na matriz
MAX_MATRIZ = 15
MIN_PAR = 30  # municípios com dado nos dois indicadores para calcular a correlação de um par


def forca_rel(rho: float) -> str:
    """Intensidade de uma correlação em palavras, com a mesma régua em toda a aba."""
    return next(t for lim, t in FORCA if abs(rho) < lim)


def rho_txt(rho: float) -> str:
    return fmt.num(rho, 2).replace("-", "−")


def base_municipal(keys) -> dict:
    """Bases do painel só com as linhas municipais destes indicadores (e da população): as seções que percorrem um eixo
    inteiro filtram a tabela longa uma vez, e não uma vez por indicador."""
    keys = {str(k) for k in keys} | ({D["pop_col"]} if D["pop_col"] else set())
    return {**D, "long": L[(L.nivel == "Município") & L.ind.isin(keys) & L.valor.notna()]}


def anos_municipais(Dm: dict) -> dict[str, list[int]]:
    """Anos com dado municipal de cada indicador da base reduzida."""
    g = Dm["long"].groupby("ind", observed=True).ano.unique()
    return {str(k): sorted(int(a) for a in v) for k, v in g.items() if len(v)}


def mun_snap(Dm: dict, k: str, ano: int) -> pd.Series:
    """Valores municipais de um indicador num ano, com os filtros de território da barra lateral, indexados pelo código."""
    s = data.snapshot(Dm, "Município", k, ano, al_only=AL_ONLY, ufs=UFS or None, portes=PORTE or None,
                      grupos=GRUPOS or None)
    return s.set_index("cod").valor


def pop_municipal(Dm: dict, anos: dict, ano: int) -> pd.Series:
    """População de referência dos municípios num ano: a do Censo em 2010 e 2022 (as estimativas anuais não existem
    em 2022) e, nos demais anos, a estimativa do IBGE do ano mais próximo, de preferência anterior."""
    c = D["censo"]
    if c is not None and ano in c.index.get_level_values("ano"):
        return c.xs(ano, level="ano").astype(float)
    ys = anos.get(D["pop_col"] or "", [])
    if not ys:
        return pd.Series(dtype=float)
    y = max([a for a in ys if a <= ano], default=min(ys))
    d = Dm["long"]
    d = d[(d.ind == D["pop_col"]) & (d.ano == y)]
    return pd.Series(d.valor.to_numpy(float), index=d.cod.astype(int).to_numpy())


def universo_mun(Dm: dict, anos: dict) -> pd.Index:
    """Municípios do recorte (filtros da barra lateral), pela população do ano mais recente."""
    ys = anos.get(D["pop_col"] or "", [])
    return mun_snap(Dm, D["pop_col"], ys[-1]).index if ys else pd.Index([], dtype=int)


def anos_comparaveis(k: str, anos: dict) -> list[int]:
    """Anos com dado municipal do indicador. A densidade ganha os anos de Censo: o IBGE não estima a população em 2022,
    e a densidade de 2021 viria das estimativas feitas a partir do Censo 2010, outra base (ver valores_comparaveis)."""
    ys = anos.get(k, [])
    if k == data.DENS_ID and D["censo"] is not None and anos.get(data.AREA_ID):
        ys = sorted(set(ys) | set(D["censo"].index.get_level_values("ano")))
    return ys


def valores_comparaveis(Dm: dict, anos: dict, k: str, ano: int, universo: pd.Index) -> tuple[pd.Series, str]:
    """Valores municipais de um indicador prontos para comparar municípios entre si, e como entraram. Indicadores
    somáveis entram por habitante (valores em R$) ou por mil habitantes (contagens), senão a comparação mediria só o
    tamanho do município; célula vazia vale zero quando a regra do indicador diz isso (ex.: favelas); os demais entram
    como publicados. População e área ficam como publicadas: são o porte e a extensão do município."""
    ik = REG[k]
    como = []
    if k == data.DENS_ID and ano not in anos.get(k, []):  # ano de Censo: população do Censo ÷ área
        ys_area = anos[data.AREA_ID]
        area = mun_snap(Dm, data.AREA_ID, max([a for a in ys_area if a <= ano], default=min(ys_area)))
        v = pop_municipal(Dm, anos, ano).reindex(area.index) / area.replace(0, np.nan)
        como.append("população do Censo ÷ área")
    else:
        v = mun_snap(Dm, k, ano)
    if ik.additive and VAZIO_ZERO in ik.agg_note:  # só os municípios do recorte que existiam no ano (ex.: os instalados depois do Censo)
        existentes = universo.intersection(pop_municipal(Dm, anos, ano).index)
        v = v.reindex(existentes).fillna(0)
        como.append("vazio = zero")
    if ik.additive and k not in (D["pop_col"], data.AREA_ID) and not set(v.unique()) <= {0.0, 1.0}:
        moeda = ik.kind == "moeda"
        v = v * ik.scale / pop_municipal(Dm, anos, ano).reindex(v.index) * (1 if moeda else 1000)
        como.insert(0, "por habitante" if moeda else "por mil habitantes")
    return v.replace([np.inf, -np.inf], np.nan), " · ".join(como) or "valor publicado"


def por_hab(como: str) -> bool:
    """O indicador foi convertido por habitante ou por mil habitantes."""
    return como.startswith(("por habitante", "por mil habitantes"))


def fmt_comparavel(k: str, como: str, v: float) -> str:
    if fmt.isna(v):
        return "—"
    if como.startswith("por habitante"):
        return "R$ " + fmt.num(v, 0 if abs(v) >= 100 else 2)
    return fmt.num(v, 2 if abs(v) < 10 else 1) if como.startswith("por mil") else REG[k].fmt(v)


def rotulo_comparavel(k: str, como: str) -> str:
    return REG[k].label + (" (por habitante)" if como.startswith("por habitante") else
                           " (por mil hab.)" if como.startswith("por mil") else "")


def ver_par(chave: str):
    """Leva o par escolhido na matriz para a dispersão da seção 6."""
    par = st.session_state.get(chave)
    if par:
        x, y = par.split("|")
        st.session_state.update(w_sc_x=x, w_sc_y=y, w_sc_lvl="Município")


# =========================================================================== #
# 7. COMPARAÇÕES
# =========================================================================== #
with T["Comparações"]:
    if T["Comparações"].open:
        barra_filtros()
        # a aba conta uma história do mais simples ao mais detalhado: onde a Amazônia Legal está → dois territórios
        # frente a frente → diferenças dentro dos estados → um grupo de municípios frente aos demais → quais
        # indicadores do eixo andam juntos → um par de indicadores em detalhe
        st.markdown('<div class="ler"><span class="lt">Nesta aba:</span>seis comparações, da mais direta à mais '
                    'detalhada. <b>1</b> onde a Amazônia Legal está entre Brasil, regiões e estados · <b>2</b> dois '
                    'territórios frente a frente · <b>3</b> como os municípios de cada estado diferem entre si · '
                    '<b>4</b> um grupo de municípios (ex.: municípios da faixa de fronteira) frente aos demais · <b>5</b> quais '
                    'indicadores de uma dimensão andam juntos · <b>6</b> um par de indicadores em detalhe.</div>',
                    unsafe_allow_html=True)

        # ---- 1. onde a Amazônia Legal está -------------------------------------------
        theme.title(f"1 · Onde a Amazônia Legal está: {charts.low(I.label)} em {YEAR}",
                    f"À esquerda, Amazônia Legal, Brasil e Grandes Regiões; à direita, os estados ({escopo('Estado')}). "
                    "As regiões aparecem sempre; os estados seguem os filtros.")
        if PARCIAL:
            st.caption(nota_al())
        reg_b = pd.concat([snap(lv, filt=False).assign(nivel=lv) for lv in ("Brasil", "Amazônia Legal", "Grande Região")])
        est_b = snap("Estado").assign(nivel="Estado")
        logb = st.checkbox("Escala logarítmica", key=auto_padrao("w_bm_log", bool(I.log)),
                           help="Deixa visíveis as barras pequenas ao lado das grandes.")
        if reg_b.empty and est_b.empty:
            st.warning("Sem dados no ano selecionado.")
        else:
            v_ref = dict(zip(reg_b.nivel, reg_b.valor))
            v_al, v_br = v_ref.get("Amazônia Legal"), v_ref.get("Brasil")
            # totais e contagens (magnitude): a escala da Amazônia Legal e do Brasil é outra, sem linha de referência
            refs_b = [] if I.magnitude else [(n, v) for n, v in (("Amazônia Legal", v_al), ("Brasil", v_br))
                                             if v is not None and not fmt.isna(v)]
            n_bar = max(len(reg_b), len(est_b))
            alt_b = max(300, 22 * n_bar + 80)  # mesma altura nos dois, para as barras ficarem do mesmo tamanho
            cr, ce = st.columns(2)
            with cr:
                st.markdown('<div class="panel-sub"><b>Amazônia Legal, Brasil e Grandes Regiões</b></div>',
                            unsafe_allow_html=True)
                if reg_b.empty:
                    st.info("Sem valor das regiões no ano selecionado.")
                else:
                    plot(charts.benchmark(reg_b, I, logb, height=alt_b), "bm_reg")
            with ce:
                st.markdown('<div class="panel-sub"><b>Estados</b></div>', unsafe_allow_html=True)
                if est_b.empty:
                    st.info("Nenhum estado com dado nos filtros e no ano selecionados.")
                else:
                    plot(charts.benchmark(est_b, I, logb, height=alt_b, refs=refs_b), "bm_est")
            leitura_b = ""
            if refs_b and v_al is not None and len(est_b):
                acima = int((est_b.valor > v_al).sum())
                leitura_b = (f"Amazônia Legal: <b>{I.fmt(v_al)}</b>. {acima} dos {len(est_b)} estados mostrados ficam "
                             f"acima desse valor e {len(est_b) - acima}, abaixo.")
            explica = ("as barras vão do maior para o menor valor. À esquerda, a cor diz o nível (Brasil, Amazônia Legal "
                       "ou Grande Região). "
                       + ("À direita, as linhas verticais marcam a Amazônia Legal e o Brasil: os estados cuja barra passa "
                          "da linha ficam acima daquele valor." if refs_b else
                          "Por ser um total, a Amazônia Legal e o Brasil não entram como linha no gráfico dos estados: "
                          "a escala deles é muito maior.")
                       + {1: " Neste indicador, maior é melhor.", -1: " Neste indicador, menor é melhor."}.get(
                           0 if I.magnitude else I.polarity, ""))
            theme.como_ler(explica, leitura_b)
        st.markdown("---")

        # ---- 2. dois territórios frente a frente ---------------------------------------
        theme.title("2 · Dois territórios, frente a frente",
                    "Escolha A e B, de qualquer nível (não seguem os filtros de território), e compare todos os "
                    "indicadores de uma dimensão. "
                    + ("Cada indicador no seu ano mais recente (coluna Ano)." if RECENTE else f"Valores de {YEAR}."),
                    fixo=True)
        fa, fb = st.columns(2)
        picks = []
        for colx, name, defl, defu in ((fa, "A", "Estado", "Pará"), (fb, "B", "Estado", "Amazonas")):
            with colx:
                lv = st.selectbox(f"Tipo do território {name}", LEVELS[::-1], key=state(f"w_ff_l{name}", defl, LEVELS[::-1]))
                tt = data.territories(D, lv)
                opts = tt.label.tolist()
                lab = st.selectbox(f"Território {name}", opts,
                                   key=state(f"w_ff_t{name}", defu if defu in opts else opts[0], opts))
                picks.append((lab, tt[tt.label == lab].tid.iloc[0]))
        eixo_ff = escolhe_eixo("w_ff_eixo", "Indicadores da dimensão", todos=True)
        rows, cores_ff = [], []
        for k in do_eixo(eixo_ff):
            ik = REG[k]
            va, vb = value_of(picks[0][1], k), value_of(picks[1][1], k)
            if ik.delta == "pct":  # totais e taxas: razão; a situação segue o sinal de A − B
                comp = fmt.num(va / vb, 2) + "×" if vb and not fmt.isna(va) and not fmt.isna(vb) else "—"
                sit = ik.situacao(va - vb) if comp != "—" else 0
            else:  # proporções e índices: diferença na unidade do indicador
                d = ik.diff(va, vb)
                comp, sit = ik.fmt_diff(d), ik.situacao(d)
            rows.append({"Indicador": charts.axis_label(ik), "Ano": str(year_for(k)), picks[0][0]: ik.fmt(va),
                         picks[1][0]: ik.fmt(vb), "A × B": comp})
            cores_ff.append({1: f"color:{theme.MELHOR}; font-weight:700",
                             -1: f"color:{theme.PIOR}; font-weight:700"}.get(sit, ""))
        ff = pd.DataFrame(rows)
        if len(set(ff.columns)) < len(ff.columns):  # A e B iguais: mesma coluna duas vezes
            ff.columns = ["Indicador", "Ano", f"A: {picks[0][0]}", f"B: {picks[1][0]}", "A × B"]
        st.dataframe(ff.style.apply(lambda s: cores_ff, subset=["A × B"]), width="stretch", hide_index=True,
                     column_config={"A × B": st.column_config.TextColumn(
                         help="Proporções: A − B em pontos percentuais. Índices: A − B em pontos do índice. Demais: "
                              "A ÷ B. Verde = A em situação melhor, vermelho = pior; sem cor nos indicadores sem "
                              "polaridade.")})
        n_mel = sum(c.startswith(f"color:{theme.MELHOR}") for c in cores_ff)
        n_pio = sum(c.startswith(f"color:{theme.PIOR}") for c in cores_ff)
        theme.como_ler("para totais e taxas, A × B diz quantas vezes A é maior que B (2,00× = o dobro); para proporções "
                       "e índices, a diferença entre os dois. Verde quando A está em situação melhor e vermelho quando pior.",
                       f"Nos indicadores comparáveis desta dimensão, <b>{picks[0][0]}</b> está melhor em <b>{n_mel}</b> e "
                       f"pior em <b>{n_pio}</b> em relação a <b>{picks[1][0]}</b>." if n_mel + n_pio else "")
        # medida do gráfico (índice ou valor) e rótulos nos pontos, como na Visão Geral
        f_med, f_rot = st.columns([1.6, 1], vertical_alignment="center")
        medidas_ff = ["Valor"] if len(years) == 1 or sem_evolucao() else ["Valor", "Índice (base 100)"]
        med_ff = f_med.radio("Medida", medidas_ff, horizontal=True, key=state("w_ff_med", medidas_ff[-1], medidas_ff),
                             help="Índice: as duas linhas começam em 100, para comparar o ritmo de territórios de tamanhos "
                                  "diferentes. Valor: o número publicado (unidade: " + charts.low(I.unit) + ").")
        rot_ff = f_rot.checkbox("Mostrar valores nos pontos", key=state("w_ff_rot", True),
                                help="Escreve o valor de cada ponto no gráfico. Passar o mouse mostra o valor de qualquer ano.")
        valor_ff = med_ff == "Valor"
        sr_ff = periodo(data.series(D, [p[1] for p in picks], IND), "w_per_ff")
        sr_ffi, aviso_q = trecho_comparavel(sr_ff)  # o índice só usa anos comparáveis
        theme.title(f"{'Valores' if len(years) == 1 else 'Evolução'} de {charts.low(I.label)}: {picks[0][0]} e {picks[1][0]}",
                    "O indicador escolhido na barra lateral nos dois territórios · "
                    + (f"valor ano a ano (unidade: {charts.low(I.unit)})" if valor_ff else
                       "índice: base 100 = primeiro ano com valor diferente de zero"))
        if sr_ff.valor.dropna().empty:
            st.info(f"Nenhum dos dois territórios tem dado de {charts.low(I.label)}.")
        else:
            ult_ff = sr_ff.dropna(subset=["valor"]).groupby("tid").valor.last()
            log_ff = bool(valor_ff and len(ult_ff) > 1 and (sr_ff.valor.dropna() > 0).all()
                          and ult_ff.max() > 20 * ult_ff.min())  # tamanhos muito diferentes: escala logarítmica
            plot(charts.lines(sr_ff if valor_ff else sr_ffi, I, "valor" if valor_ff else "indice", log=log_ff, height=360 if rot_ff else 330,
                              rotulos=rot_ff), "ff_line")
            for nota in notas_linha(set(sr_ff.dropna(subset=["valor"]).ano.astype(int)), valor_ff):
                st.caption(nota)
            if aviso_q:
                st.caption(aviso_q)
            if valor_ff:
                tr_ff = sr_ff.dropna(subset=["valor"]).sort_values("ano")
                fim_ff, ini_ff = tr_ff.groupby("label").tail(1), tr_ff.groupby("label").first()
                theme.como_ler(f"cada linha é o valor ano a ano (unidade: {charts.low(I.unit)}); quanto mais alta, maior."
                               + (" A escala é logarítmica porque os tamanhos são muito diferentes." if log_ff else ""),
                               " · ".join(f"{r.label}: <b>{I.fmt(r.valor)}</b> em {int(r.ano)} "
                                          f"(<b>{I.fmt(ini_ff.loc[r.label, 'valor'])}</b> em {int(ini_ff.loc[r.label, 'ano'])})"
                                          for r in fim_ff.itertuples()) + ".")
            else:
                tr_ff = charts.transform(sr_ffi, "indice", I).dropna(subset=["y"]).sort_values("ano")
                fim_ff, ini_ff = tr_ff.groupby("label").tail(1), tr_ff.groupby("label").ano.first()
                theme.como_ler("as duas linhas começam em 100; a mais inclinada é a que mudou mais no período, "
                               "independentemente do tamanho de cada território.",
                               " · ".join(f"{r.label}: <b>{'+' if r.y >= 100 else '−'}{fmt.num(abs(r.y - 100), 1)}%</b> de "
                                          f"{int(ini_ff[r.label])} a {int(r.ano)}" for r in fim_ff.itertuples()) + ".")
        st.markdown("---")

        # ---- 3. diferenças dentro de cada estado (boxplot) -------------------------------
        mm = snap("Município")
        theme.title(f"3 · Diferenças dentro de cada estado: {charts.low(I.label)} nos municípios de cada UF",
                    f"{YEAR} · {escopo('Município', len(mm))} · mostra se os municípios de um estado são parecidos entre "
                    "si ou muito desiguais")
        if so_estadual(IND):
            st.info(f"{I.label} só existe por estado, então não há municípios para comparar dentro de cada UF.")
        elif len(mm) > 10:
            log_box = st.checkbox("Escala logarítmica", key=auto_padrao("w_box_log", bool(I.log)),
                                  disabled=not bool((mm.valor > 0).any()),
                                  help="Separa melhor as caixas quando há poucos municípios muito grandes e a maioria "
                                       "pequena (os municípios com valor zero não aparecem nessa escala).") and bool((mm.valor > 0).any())
            plot(charts.box_by_uf(mm, I, log=log_box), "box")
            iqr = mm.groupby("uf").valor.quantile(.75) - mm.groupby("uf").valor.quantile(.25)
            iqr = iqr[mm.groupby("uf").size() >= 3]
            theme.como_ler("cada caixa é uma UF, em ordem da maior para a menor mediana. A caixa reúne a metade do meio "
                           "dos municípios e a linha dentro dela é o município do meio (mediana). Caixa comprida = "
                           "municípios muito diferentes entre si; pontos soltos = municípios fora do padrão da UF.",
                           f"Municípios mais desiguais entre si: <b>{iqr.idxmax()}</b>; mais parecidos: "
                           f"<b>{iqr.idxmin()}</b>." if len(iqr) > 1 else "")
        else:
            st.info("Poucos municípios com os filtros atuais para desenhar a distribuição.")
        st.markdown("---")

        # ---- 4. um grupo de municípios frente aos demais ---------------------------------
        theme.title("4 · Um grupo de municípios frente aos demais",
                    "Compara os municípios de um grupo (municípios da faixa de fronteira, sedes de região imediata, tipologia PNDR, "
                    "porte…) com os demais municípios do recorte, em todos os indicadores de uma dimensão. Territórios "
                    "seguem os filtros; cada indicador "
                    + ("no seu ano mais recente." if RECENTE else f"no ano mais recente até {YEAR}."))
        carac = D["carac"]
        grupos_cmp = {}  # rótulo -> (classe de cada município, ordem das classes; None = grupo Sim/Não)
        if carac is not None:
            grupos_cmp |= {"Municípios da faixa de fronteira": (carac.fronteira, None),
                           "Sede de região imediata": (carac.sede_imediata, None)}
        if D["porte"] is not None:
            grupos_cmp["Porte (habitantes)"] = (D["porte"], [p[0] for p in PORTES])
        if carac is not None:
            grupos_cmp |= {"Tipologia PNDR": (carac.pndr, []), "Classe do IDHM (2010)": (carac.idhm, ORDEM_CLASSES),
                           "Região Geográfica Intermediária": (carac.rg_intermediaria, [])}
        if not grupos_cmp or not D["pop_col"]:
            st.info("A base não traz a caracterização dos municípios para formar os grupos.")
        else:
            g1, g2, g3 = st.columns(3)
            eixo_g = escolhe_eixo("w_gr_eixo", "Indicadores da dimensão", container=g1)
            nome_g = g2.selectbox("Grupo de municípios", list(grupos_cmp),
                                  key=state("w_gr_nome", next(iter(grupos_cmp)), list(grupos_cmp)),
                                  help="Municípios da faixa de fronteira: municípios com área total ou parcial a até 150 km da "
                                       "fronteira terrestre (lista do IBGE). Nas classificações com várias classes, "
                                       "escolha a classe ao lado.")
            Dg = base_municipal(do_eixo(eixo_g))
            anos_g = anos_municipais(Dg)
            univ_g = universo_mun(Dg, anos_g)
            classes_g, ordem_g = grupos_cmp[nome_g]
            cls_g = pd.Series(univ_g, index=univ_g).map(classes_g)
            if ordem_g is None:
                membro = cls_g.fillna(False).astype(bool)
                rotulo_g = nome_g
            else:
                cont_g = cls_g.value_counts()
                pool_g = [c for c in (ordem_g or sorted(cont_g.index)) if c in cont_g.index]
                classe_g = g3.selectbox("Classe", pool_g, disabled=not pool_g,
                                        key=state(f"w_gr_cl_{nome_g}", pool_g[0] if pool_g else None, pool_g),
                                        format_func=lambda c: f"{c} ({int(cont_g[c]):,})".replace(",", "."))
                membro = cls_g.eq(classe_g)
                rotulo_g = f"{nome_g}: {classe_g}"
            n_g, n_d = int(membro.sum()), int((~membro).sum())
            if ordem_g is None:
                g3.caption(f"{n_g:,} municípios no grupo e {n_d:,} demais no recorte.".replace(",", "."))
            if n_g < 5 or n_d < 5:
                st.info(f"A comparação precisa de pelo menos 5 municípios no grupo e 5 fora dele (agora: {n_g} e {n_d}). "
                        "Confira os filtros da barra lateral: eles podem já restringir os municípios a este grupo.")
            else:
                cods_g, cods_d = membro.index[membro], membro.index[~membro]
                res = []
                for k in do_eixo(eixo_g):
                    ys_k = anos_comparaveis(k, anos_g)
                    ys = ys_k if RECENTE else [a for a in ys_k if a <= YEAR]
                    if not ys:
                        continue
                    v, como = valores_comparaveis(Dg, anos_g, k, ys[-1], univ_g)
                    a, b = v.reindex(cods_g).dropna(), v.reindex(cods_d).dropna()
                    if len(a) < 5 or len(b) < 5:
                        continue
                    chance, p = data.mann_whitney(a, b)
                    # consistente: pouco provável de ser acaso (p < 0,05) e não desprezível (fora de 45% a 55%)
                    sentido = (0 if not (p < .05 and abs(chance - .5) >= .05) else 1 if chance > .5 else -1)
                    res.append({"k": k, "ano": ys[-1], "como": como, "a": a, "b": b, "chance": chance * 100,
                                "sentido": sentido})
                if not res:
                    st.info("Nenhum indicador desta dimensão tem dado municipal suficiente para comparar os dois grupos.")
                else:
                    # diferenças consistentes primeiro (maiores, depois menores), das mais fortes às mais fracas
                    res.sort(key=lambda r: ({1: 0, -1: 1, 0: 2}[r["sentido"]], -abs(r["chance"] - 50)))
                    for r in res:
                        # quando o município do meio vale zero nos dois grupos (ex.: favelas, quilombolas), a mediana
                        # não diferencia nada: o gráfico mostra o % de municípios em que o fenômeno existe
                        r["esparso"] = bool(r["a"].median() == 0 and r["b"].median() == 0
                                            and ((r["a"] > 0).any() or (r["b"] > 0).any()))
                        if r["esparso"]:
                            r["va"], r["vb"] = (r["a"] > 0).mean() * 100, (r["b"] > 0).mean() * 100
                            r["ta"], r["tb"] = (f"{fmt.num(r['va'], 0)}% dos municípios",
                                                f"{fmt.num(r['vb'], 0)}% dos municípios")
                        else:
                            r["va"], r["vb"] = r["a"].median(), r["b"].median()
                            r["ta"], r["tb"] = (fmt_comparavel(r["k"], r["como"], r["va"]),
                                                fmt_comparavel(r["k"], r["como"], r["vb"]))
                    q = lambda s, k, como: (f"{fmt_comparavel(k, como, s.median())} "  # noqa: E731
                                            f"({fmt_comparavel(k, como, s.quantile(.25))} a "
                                            f"{fmt_comparavel(k, como, s.quantile(.75))})")
                    pres = lambda s: f" · presente em {fmt.num((s > 0).mean() * 100, 0)}%"  # noqa: E731
                    LEIT = {1: "maior no grupo", -1: "menor no grupo", 0: "sem diferença consistente"}
                    cg = pd.DataFrame({
                        "rotulo": [REG[r["k"]].label + " (% de municípios com presença)" if r["esparso"]
                                   else rotulo_comparavel(r["k"], r["como"]) for r in res],
                        "va": [r["va"] for r in res], "vb": [r["vb"] for r in res],
                        "ta": [r["ta"] for r in res], "tb": [r["tb"] for r in res],
                        "sentido": [r["sentido"] for r in res],
                        "hover_a": [f"{q(r['a'], r['k'], r['como'])}{pres(r['a']) if r['esparso'] else ''}<br>"
                                    f"mediana (1º a 3º quartil) · {len(r['a'])} municípios · {r['ano']}" for r in res],
                        "hover_b": [f"{q(r['b'], r['k'], r['como'])}{pres(r['b']) if r['esparso'] else ''}<br>"
                                    f"mediana (1º a 3º quartil) · {len(r['b'])} municípios · {r['ano']}" for r in res]})
                    plot(charts.group_profile(cg, rotulo_g), "gr")
                    tab_g = pd.DataFrame([{
                        "Indicador": rotulo_comparavel(r["k"], r["como"]), "Ano": str(r["ano"]),
                        f"{rotulo_g}: mediana (Q1 a Q3)": q(r["a"], r["k"], r["como"]) + (pres(r["a"]) if r["esparso"] else ""),
                        "Demais: mediana (Q1 a Q3)": q(r["b"], r["k"], r["como"]) + (pres(r["b"]) if r["esparso"] else ""),
                        "Leitura": LEIT[r["sentido"]], "Chance de ser maior": f"{fmt.num(r['chance'], 0)}%",
                        "Municípios (grupo / demais)": f"{len(r['a'])} / {len(r['b'])}"} for r in res])
                    st.dataframe(tab_g, width="stretch", hide_index=True, column_config={
                        "Chance de ser maior": st.column_config.TextColumn(
                            help="Chance de um município do grupo, sorteado ao acaso, ter valor maior que um dos "
                                 "demais (empate conta meio). 50% = os dois grupos são parecidos. É a medida do teste "
                                 "que define a Leitura.")})
                    st.download_button("Baixar tabela (CSV)", csv_bytes(tab_g),
                                       f"grupo_x_demais_{sem_acento(rotulo_g).lower().replace(' ', '_')}.csv",
                                       "text/csv", key="gr_csv")
                    lista = lambda s: junta_nomes([charts.low(rotulo_comparavel(r["k"], r["como"]))  # noqa: E731
                                                   for r in res if r["sentido"] == s])
                    partes = [f"maiores em <b>{lista(1)}</b>" if lista(1) else "",
                              f"menores em <b>{lista(-1)}</b>" if lista(-1) else "",
                              f"sem diferença consistente em {lista(0)}" if lista(0) else ""]
                    theme.como_ler(
                        "cada linha é um indicador, com a mediana (o município do meio) do grupo, em verde-escuro, e a "
                        "dos demais municípios, em verde-claro. As barras estão na escala de cada indicador: compare as "
                        "duas barras de uma mesma linha, não linhas diferentes. À direita, a leitura: maior ou menor no "
                        "grupo quando a diferença é consistente (teste de Mann-Whitney com p < 0,05 e chance de um "
                        "município do grupo superar um dos demais fora da faixa de 45% a 55%). Quando a mediana é zero "
                        "nos dois grupos, a linha mostra o % de municípios em que o fenômeno existe. Contagens entram "
                        "por mil habitantes e valores em R$ por habitante, para não medir só o tamanho dos municípios. A tabela traz também o 1º e o "
                        "3º quartil.",
                        f"Frente aos demais {fmt.num(n_d, 0)} municípios do recorte, os {fmt.num(n_g, 0)} do grupo "
                        f"<b>{rotulo_g}</b> têm " + "; ".join(p for p in partes if p) + ".")
        st.markdown("---")

        # ---- 5. quais indicadores do eixo andam juntos (matriz de correlação) -------------
        theme.title("5 · Quais indicadores da dimensão andam juntos?",
                    "Correlação de Spearman entre os indicadores de uma dimensão, calculada com os municípios do recorte: "
                    "mostra de uma vez os pares que sobem juntos, os que andam em sentidos opostos e os sem relação. "
                    "Territórios seguem os filtros; cada indicador entra no seu ano mais recente, informado na nota "
                    "abaixo da matriz.")
        eixo_m = escolhe_eixo("w_cm_eixo", "Indicadores da dimensão", container=st.columns([2, 1])[0])
        Dc = base_municipal(do_eixo(eixo_m))
        anos_c = anos_municipais(Dc)
        cand = [k for k in do_eixo(eixo_m) if anos_c.get(k)]
        univ_c = universo_mun(Dc, anos_c) if D["pop_col"] else pd.Index([])
        if len(cand) < 2 or not D["pop_col"]:
            st.info("Esta dimensão tem menos de dois indicadores com dado municipal.")
        elif len(univ_c) < MIN_PAR:
            st.info(f"A matriz compara municípios e precisa de pelo menos {MIN_PAR} no recorte para calcular cada "
                    f"correlação; com os filtros atuais, há só {escopo('Município', len(univ_c))}. Amplie "
                    "os filtros da barra lateral (Abrangência, Estados, Porte ou outros filtros de municípios).")
        else:
            # sem filtro de ano: cada indicador entra no seu ano mais recente com dado municipal (o filtro de ano
            # gerava dúvida, e escolher um ano só não alinha indicadores que saem em anos diferentes)
            info_c, serie_c, como_c, zeros_c = {}, {}, {}, {}
            for k in cand:
                ys = anos_comparaveis(k, anos_c)
                v, como = valores_comparaveis(Dc, anos_c, k, ys[-1], univ_c)
                v = v.dropna()
                zeros_c[k] = float((v == 0).mean()) if len(v) else 0.0
                cob = len(v) / max(len(univ_c), 1)
                sit = ("" if cob >= COBERTURA_MATRIZ and v.nunique() >= 3 else
                       f"fora: dado em só {fmt.num(cob * 100, 0)}% dos municípios" if cob < COBERTURA_MATRIZ
                       else "fora: indicador sim/não (só dois valores)" if v.nunique() == 2
                       else "fora: sem variação entre os municípios")
                info_c[k] = {"Ano": str(ys[-1]), "Como entra": como, "Municípios com dado": len(v),
                             "Com valor zero": f"{fmt.num(zeros_c[k] * 100, 0)}%", "Situação": sit}
                if not sit:
                    serie_c[k], como_c[k] = v, como
            eleg = list(serie_c)
            # um indicador dividido pela população que quase repete outro do eixo (ex.: PIB municipal por habitante =
            # PIB per capita) começa fora: na matriz, seria o mesmo indicador duas vezes
            C_all = pd.DataFrame(serie_c).corr(method="spearman", min_periods=MIN_PAR).abs()
            repete = {}
            for k in eleg:
                if por_hab(como_c[k]) and k not in (D["pop_col"], data.AREA_ID):
                    par = C_all[k].drop([k, *repete]).dropna()
                    # o par fica com o indicador publicado por habitante ou, se os dois são convertidos, com o primeiro
                    par = par[(par >= .95) & np.array([not por_hab(como_c[p]) or eleg.index(p) < eleg.index(k)
                                                       for p in par.index], dtype=bool)]
                    if len(par):
                        repete[k] = par.idxmax()
                        info_c[k]["Situação"] = (f"fora por padrão: repete {REG[repete[k]].label} "
                                                 f"(ρ = {rho_txt(C_all.loc[k, repete[k]])})")
            padrao_sel = [k for k in eleg if k not in (D["pop_col"], data.AREA_ID) and k not in repete][:12]
            if st.session_state.get("_cm_ctx") != eixo_m:  # outro eixo: volta à seleção padrão
                st.session_state["w_cm_sel"] = padrao_sel
                st.session_state["_cm_ctx"] = eixo_m
            sel = st.multiselect(
                "Indicadores na matriz", eleg, format_func=lambda k: REG[k].label, max_selections=MAX_MATRIZ,
                key=state("w_cm_sel", padrao_sel, eleg),
                help=f"Até {MAX_MATRIZ} indicadores. Ficam de fora os que têm dado em menos de "
                     f"{fmt.num(COBERTURA_MATRIZ * 100, 0)}% dos municípios do recorte. População e área começam "
                     "fora: são a base da densidade e dos valores por habitante. Também começam fora os indicadores "
                     "que, divididos pela população, repetem outro da dimensão (correlação de 0,95 ou mais).")
            for k, linha in info_c.items():
                if k in sel:
                    linha["Situação"] = "na matriz"
                elif not linha["Situação"]:
                    linha["Situação"] = "disponível (não escolhido)"
            if len(sel) < 2:
                st.info("Escolha pelo menos dois indicadores para montar a matriz.")
            else:
                X = pd.DataFrame({k: serie_c[k] for k in sel})
                M = X.corr(method="spearman", min_periods=MIN_PAR)
                ok = X.notna().astype(int)
                npar = (ok.T @ ok).to_numpy()[~np.eye(len(sel), dtype=bool)]
                rot_c = [rotulo_comparavel(k, como_c[k]) + (" *" if zeros_c[k] >= .5 else "") for k in sel]
                plot(charts.corr_matrix(M, rot_c), "cm")
                st.caption(f"ρ de Spearman · {npar.min() if npar.min() == npar.max() else f'{npar.min()} a {npar.max()}'} "
                           f"municípios por par ({escopo('Município')})"
                           + (" · * mais da metade dos municípios com valor zero: a correlação reflete sobretudo ter "
                              "ou não ter o fenômeno" if any(zeros_c[k] >= .5 for k in sel) else "")
                           + ". Detalhes em “Indicadores e anos usados na matriz”, abaixo.")
                # nota com o ano de cada indicador, agrupado do mais recente ao mais antigo
                por_ano = {}
                for k in sel:
                    por_ano.setdefault(info_c[k]["Ano"], []).append(charts.low(REG[k].label))
                st.caption("Cada indicador entra no seu ano mais recente com dado municipal: "
                           + (f"todos em {next(iter(por_ano))}." if len(por_ano) == 1 else
                              "; ".join(f"{a}: {junta_nomes(n)}" for a, n in sorted(por_ano.items(), reverse=True))
                              + ". Os anos diferem entre indicadores, porque as fontes saem em anos diferentes."))
                pares = sorted(((sel[i], sel[j], M.iat[i, j]) for i in range(len(sel)) for j in range(i + 1, len(sel))
                                if pd.notna(M.iat[i, j])), key=lambda t: -abs(t[2]))
                fortes = [t for t in pares if abs(t[2]) >= .2][:3]
                theme.como_ler(
                    "cada célula cruza o indicador da linha com o da coluna (cada par aparece uma vez), de −1 a 1. Verde: os dois sobem "
                    "juntos; marrom: quando um sobe, o outro desce; claro: pouca ou nenhuma relação. Valores em negrito "
                    "a partir de 0,3. A correlação de Spearman compara a ordem dos municípios em cada indicador, por "
                    "isso não se deixa levar por valores extremos. Relação não prova que um causa o outro.",
                    ("Relações mais fortes: " + "; ".join(
                        f"<b>{charts.low(REG[x].label)} × {charts.low(REG[y].label)}</b> ({forca_rel(r)} e "
                        f"{'positiva' if r > 0 else 'negativa'}, ρ = {rho_txt(r)})" for x, y, r in fortes) + "."
                     if fortes else "Nenhum par passa de uma relação fraca (todos com |ρ| < 0,2)."))
                chave_par = f"cm_par_{eixo_m}"
                c_par, c_csv = st.columns([3, 1], vertical_alignment="bottom")
                c_par.selectbox("Ver um par em detalhe na seção 6", [f"{x}|{y}" for x, y, _ in pares], index=None,
                                placeholder="Escolha um par (do mais forte para o mais fraco)",
                                format_func=lambda p: "{} × {} (ρ = {})".format(
                                    *(REG[k].label for k in p.split("|")), rho_txt(M.loc[tuple(p.split("|"))])),
                                key=chave_par, on_change=ver_par, args=(chave_par,),
                                help="Leva o par para a dispersão logo abaixo, com cada ponto sendo um município. A "
                                     "dispersão mostra os valores publicados (sem a divisão pela população).")
                c_csv.download_button("Baixar matriz (CSV)",
                                      csv_bytes(M.round(3).set_axis(rot_c).set_axis(rot_c, axis=1)
                                                .rename_axis("Indicador").reset_index()),
                                      f"matriz_correlacao_{sem_acento(eixo_m)[:2].strip('.')}.csv", "text/csv",
                                      key="cm_csv", width="stretch")
                with st.expander("Indicadores e anos usados na matriz"):
                    st.dataframe(pd.DataFrame([{"Indicador": REG[k].label, **info_c[k]} for k in cand]),
                                 width="stretch", hide_index=True)
                    st.caption("Cada indicador entra no seu ano mais recente com dado municipal. Indicadores somáveis "
                               "entram divididos pela população (contagens por mil habitantes, valores em R$ por habitante), com a população do Censo em 2010 "
                               "e 2022 e a estimativa do IBGE nos demais anos. Quando a regra do indicador diz que "
                               "célula vazia é zero (ex.: favelas), os municípios sem dado entram com zero. Ficam fora "
                               f"os indicadores com dado em menos de {fmt.num(COBERTURA_MATRIZ * 100, 0)}% dos "
                               "municípios do recorte, como os dados amostrais que o IBGE não publica para municípios "
                               "pequenos.")
        st.markdown("---")

        # ---- 6. relação entre dois indicadores (o mais técnico, por último) --------------
        theme.title("6 · Dois indicadores andam juntos?",
                    "Escolha dois indicadores (aqui não vale o da barra lateral) e veja se os territórios com mais de um "
                    "costumam ter mais, ou menos, do outro. Ano e territórios seguem os filtros.")
        b1, b2, b3 = st.columns(3)
        sc_lvl = b1.radio("Cada ponto é um", ["Município", "Estado"], horizontal=True,
                          key=state("w_sc_lvl", "Município", ["Município", "Estado"]))
        xk = b2.selectbox("Indicador no eixo horizontal", D["indicators"], format_func=lambda k: REG[k].label,
                          key=state("w_sc_x", D["indicators"][0], D["indicators"]))
        yk = b3.selectbox("Indicador no eixo vertical", D["indicators"], format_func=lambda k: REG[k].label,
                          key=state("w_sc_y", D["indicators"][min(2, len(D["indicators"]) - 1)], D["indicators"]))
        anos_sc = ""  # preenchido quando os dois indicadores entram em anos diferentes
        if RECENTE:  # ano mais recente em que os dois indicadores têm dado, para comparar o mesmo ano
            comuns = set(data.years_with_data(D, xk)) & set(data.years_with_data(D, yk))
            ysc = max(comuns) if comuns else None
        else:
            ysc = YEAR
        if ysc:
            sx, sy = snap(sc_lvl, xk, ysc), snap(sc_lvl, yk, ysc)
        elif RECENTE:  # sem ano em comum (ex.: densidade, sem estimativa em 2022, e indicadores do Censo): cada um no
            # seu último ano, como na matriz da seção 5
            yx, yy = year_for(xk), year_for(yk)
            sx, sy, ysc = snap(sc_lvl, xk, yx), snap(sc_lvl, yk, yy), max(yx, yy)
            anos_sc = f"{REG[xk].label} em {yx} e {charts.low(REG[yk].label)} em {yy}"
        else:
            sx, sy = snap(sc_lvl, xk, 0), snap(sc_lvl, yk, 0)
        sd = sx[["cod", "label", "uf", "valor"]].rename(columns={"valor": "x"}).merge(
            sy[["cod", "valor"]].rename(columns={"valor": "y"}), on="cod")
        if D["pop_col"]:
            ypop = max([y for y in data.years_with_data(D, D["pop_col"]) if y <= (ysc or YEAR)], default=ysc or YEAR)
            sd = sd.merge(snap(sc_lvl, D["pop_col"], ypop)[["cod", "valor"]].rename(columns={"valor": "pop"}), on="cod", how="left")
        if len(sd) < 6:
            st.info("Poucos pontos com os dois indicadores"
                    + (" no mesmo ano" if RECENTE else f" em {YEAR}") + ". Tente outro par de indicadores"
                    + ("" if RECENTE else " ou outro ano") + ".")
        else:
            # log só exige valores positivos; vem ligada quando algum eixo é muito assimétrico (poucos territórios
            # muito maiores que a maioria, como população), pois aí a escala comum espreme quase todos num canto
            pode_log = bool((sd.x > 0).all() and (sd.y > 0).all())
            assim = any(s.max() > 20 * s.median() for s in (sd.x, sd.y) if s.median() > 0)
            if st.session_state.get("_sc_par") != (xk, yk, sc_lvl):  # novo par ou nível: volta ao padrão automático
                st.session_state["w_sc_log"] = pode_log and assim
                st.session_state["_sc_par"] = (xk, yk, sc_lvl)
            lsc = st.checkbox("Escala logarítmica nos dois eixos", disabled=not pode_log,
                              key=state("w_sc_log", pode_log and assim),
                              help="Indicada quando os valores são muito assimétricos (poucos territórios muito "
                                   "maiores que a maioria). Só está disponível se os dois indicadores forem positivos.")
            lsc = lsc and pode_log
            plot(charts.scatter(sd, REG[xk], REG[yk], log=lsc,
                                size_col="pop" if "pop" in sd else None), "sc")
            rho = sd.x.rank().corr(sd.y.rank())  # Spearman = Pearson dos postos
            st.caption(escopo(sc_lvl, len(sd))
                       + (f" · {anos_sc} (não há ano com dado nos dois; cada um no seu ano mais recente)" if anos_sc
                          else f" em {ysc}" + (" (ano mais recente com dado nos dois indicadores)" if RECENTE else ""))
                       + f" · cor = UF · tamanho do ponto = população · linha tracejada = tendência"
                       + (" ajustada nos logaritmos" if lsc else "") + ".")
            # relação em linguagem simples, pela correlação de postos (Spearman), que não se deixa levar por extremos;
            # a leitura descreve o que se vê no gráfico (subida, descida ou linha quase plana)
            forca = forca_rel(rho)
            nx, ny = charts.low(REG[xk].label), charts.low(REG[yk].label)
            plural_sc = {"Município": "município", "Estado": "estado"}[sc_lvl]
            if abs(rho) < .2:
                visto = (f"os pontos não formam subida nem descida e a linha tracejada fica quase plana, ou seja, {plural_sc}s com "
                         f"mais {nx} não têm, em geral, mais nem menos {ny}")
            else:
                visto = (f"os pontos e a linha tracejada {'sobem' if rho > 0 else 'descem'} da esquerda para a direita, ou seja, "
                         f"onde há mais {nx}, costuma haver {'mais' if rho > 0 else 'menos'} {ny}")
            poucos = (f" Com só {len(sd)} {plural_sc}s, a relação é pouco confiável"
                      + ("; veja também com cada ponto sendo um município." if sc_lvl == "Estado" else ".")
                      if len(sd) < 15 else "")
            theme.como_ler(f"cada ponto é um {plural_sc}: quanto mais à direita, maior o primeiro indicador; quanto mais "
                           "alto, maior o segundo. A linha tracejada é a tendência média: inclinada para cima, os dois "
                           "andam juntos; para baixo, andam em sentidos opostos; quase plana, não há relação. "
                           "Relação não prova que um causa o outro.",
                           f"Relação <b>{forca}</b>{' e positiva' if rho >= .2 else ' e negativa' if rho <= -.2 else ''}: "
                           f"{visto} (correlação de Spearman = {rho_txt(rho)}, numa escala de −1 a 1).{poucos}")

# =========================================================================== #
# 8. RELATÓRIO EM PDF
# =========================================================================== #
@st.cache_data(show_spinner=False, max_entries=16)
def relatorio_pdf(tid: str, parte: bool, comparar: tuple, refs: tuple, inds: tuple, secoes: tuple,
                  versao: str) -> bytes:
    """PDF montado por src/relatorio.py; a versão da base entra na chave do cache para um PDF antigo não sobreviver a
    uma base nova."""
    return relatorio.gerar(D, relatorio.Opcoes(tid, parte, comparar, refs, inds, secoes))


def ordem_eixo(e: str) -> int:
    return int(e.split(".", 1)[0]) if e.split(".", 1)[0].isdigit() else 99


with T["Relatório"]:
    if T["Relatório"].open:
        barra_filtros()
        st.caption("Monte um relatório em PDF de um estado ou município, para imprimir ou anexar a documentos: escolha o "
                   "território, com quem comparar, quais indicadores e quais partes entram, e gere o arquivo. Cada "
                   "indicador vira uma ficha com o valor, um texto de leitura e gráficos da evolução e da comparação.")

        # 1. território
        theme.title("1. Território", "O relatório é sobre um estado ou um município, no último ano com dado de cada "
                                      "indicador.")
        r1, r2, r3 = st.columns([1, 1, 2])
        niveis_r = ["Estado", "Município"]
        rlvl = r1.selectbox("Tipo de território", niveis_r, key=state("w_rel_lvl", "Estado", niveis_r))
        terr_r = data.territories(D, rlvl)
        if rlvl == "Município":
            ruf = r2.selectbox("UF", D["ufs"], key=state("w_rel_uf", "PA" if "PA" in D["ufs"] else D["ufs"][0], D["ufs"]))
            lista_r = terr_r[terr_r.uf == ruf]
        else:
            fora_r = r2.checkbox("Incluir estados fora da Amazônia Legal", key=state("w_rel_fora", False),
                                 help=f"Por padrão a lista traz só os {len(D['al_ufs'])} estados da Amazônia Legal.")
            lista_r = terr_r if fora_r else terr_r[terr_r.uf.isin(D["al_ufs"])]
        labels_r = lista_r.label.tolist()
        pref_r = {"Município": "Belém", "Estado": "Pará"}[rlvl]
        rsel = r3.selectbox("Território", labels_r, key=state("w_rel_terr", next(
            (x for x in labels_r if x.startswith(pref_r)), labels_r[0]), labels_r))
        rrow = lista_r[lista_r.label == rsel].iloc[0]
        rtid, rcod, ruf_t = rrow.tid, int(rrow.cod), str(rrow.uf)
        rparte = False
        if rlvl == "Estado" and ruf_t in PARCIAL and D["al_parte_ind"]:
            rparte = st.radio(f"{rsel} considerado como", PARTE_OPCOES, horizontal=True,
                              key=state("w_rel_parte", PARTE_OPCOES[0], PARTE_OPCOES),
                              help="Só uma parte do estado faz parte da Amazônia Legal. Parte na Amazônia Legal: valores "
                                   "só dos municípios da região. Estado inteiro: o valor do estado todo.") == PARTE_OPCOES[0]

        # 2. comparações
        theme.title("2. Comparar com", "Uma "
                    + ("UF" if rlvl == "Estado" else "município") + " à sua escolha, além das referências fixas, "
                    "apenas como referência de comparação: não representa benchmark nem indicação de similaridade. "
                    "Ela aparece nos gráficos e nos textos de cada indicador, no mesmo ano. Nos totais (somas), as "
                    "referências ficam fora dos gráficos, porque a escala delas é muito maior.")
        c1, c2 = st.columns([2, 1])
        pool_c = [x for x in terr_r.label.tolist() if x != rsel]
        sem_comp = "Nenhuma (sem comparação)"
        comp_lbl = c1.selectbox("UF selecionada para comparação" if rlvl == "Estado"
                                else "Município selecionado para comparação (de qualquer UF)",
                                [sem_comp, *pool_c], key=state("w_rel_comp1", sem_comp, [sem_comp, *pool_c]))
        comp_tids = (terr_r.set_index("label").loc[comp_lbl, "tid"],) if comp_lbl != sem_comp else ()
        refs_r = perfil.referencias(D, rlvl, rcod)
        tipo_ref = {perfil.AMZ: "al", perfil.BRASIL: "brasil"}
        with c2:
            st.markdown('<div style="font-size:.875rem; margin-bottom:.35rem">Referências</div>', unsafe_allow_html=True)
            refs_on = tuple(tipo_ref.get(t_, "acima") for n_, t_ in refs_r
                            if st.checkbox(n_, key=state(f"w_rel_ref_{tipo_ref.get(t_, 'acima')}", True)))

        # 3. indicadores
        theme.title("3. Indicadores", "Por padrão entram todos os indicadores das dimensões escolhidas que existem para "
                                      f"{'estados' if rlvl == 'Estado' else 'municípios'}.")
        eixos_r = sorted({REG[k].axis for k in D["indicators"] if rlvl in D["meta"][k]["levels"]}, key=ordem_eixo)
        sel_eixos = st.multiselect("Dimensões", eixos_r, placeholder="Escolha ao menos uma dimensão",
                                   key=state("w_rel_eixos", eixos_r, eixos_r))
        modos_r = ["Todos das dimensões escolhidas", "Escolher um a um"]
        modo_r = st.radio("Indicadores", modos_r, horizontal=True, key=state("w_rel_modo", modos_r[0], modos_r))
        pool_i = [k for k in sorted(D["indicators"], key=lambda k: ordem_eixo(REG[k].axis))
                  if REG[k].axis in sel_eixos and rlvl in D["meta"][k]["levels"]]
        if modo_r == modos_r[1]:
            inds_r = st.multiselect("Escolha os indicadores", pool_i, placeholder="Nenhum indicador escolhido",
                                    format_func=lambda k: f"{REG[k].label} · dimensão {REG[k].axis.split('.', 1)[0]}",
                                    key=state("w_rel_inds", [], pool_i))
        else:
            inds_r = pool_i

        # 4. partes
        theme.title("4. O que entra no relatório", "A capa, com sumário e mapa de localização, entra sempre.")
        cols_s = st.columns(3)
        secoes_r = tuple(k for i, (k, (rot, ligada)) in enumerate(relatorio.SECOES.items())
                         if cols_s[i % 3].checkbox(rot, key=state(f"w_rel_sec_{k}", ligada),
                                                   disabled=k == "mapas" and rlvl != "Estado"))
        if not set(relatorio.FICHA) & set(secoes_r) and "tabela" not in secoes_r:
            st.warning("Sem texto, gráficos nem tabela, os capítulos das dimensões ficam só com o título.")

        # 5. gerar e baixar
        por_eixo = [n for n in (sum(REG[k].axis == e for k in inds_r) for e in sel_eixos) if n]
        n_pag = relatorio.estimar_paginas(por_eixo, secoes_r, rlvl == "Estado")
        theme.title("5. Gerar o PDF", f"{len(inds_r)} indicador{'es' if len(inds_r) != 1 else ''} em {len(por_eixo)} "
                                      f"{'dimensões' if len(por_eixo) != 1 else 'dimensão'} · cerca de {n_pag} página"
                                      f"{'s' if n_pag != 1 else ''}. Indicadores sem dado para o território ficam "
                                      "listados ao fim de cada dimensão.")
        chave = (rtid, rparte, comp_tids, refs_on, tuple(inds_r), secoes_r, D["manifest"]["versao"])
        g1, g2, _ = st.columns([1, 1.6, 1.4], vertical_alignment="center")
        if g1.button("Gerar relatório", type="primary", icon=":material/description:", disabled=not inds_r,
                     key="rel_gerar", width="stretch"):
            with st.spinner("Montando o relatório…"):
                st.session_state["rel_pdf"] = (chave, relatorio_pdf(*chave))
        guardado = st.session_state.get("rel_pdf")
        if guardado and guardado[0] == chave:
            pdf = guardado[1]
            arq = re.sub(r"[^A-Za-z0-9]+", "_", unicodedata.normalize("NFKD", rsel).encode("ascii", "ignore").decode())
            kb = f"{len(pdf) // 1024:,}".replace(",", ".")
            g2.download_button(f"Baixar PDF · {relatorio.n_paginas(pdf)} páginas, {kb} KB",
                               data=pdf, file_name=f"Relatorio_{arq.strip('_')}{'_parte_AL' if rparte else ''}.pdf",
                               mime="application/pdf", on_click="ignore", icon=":material/download:", key="rel_baixar",
                               width="stretch")
        elif guardado:
            g2.caption("As opções mudaram depois do último relatório gerado: clique em Gerar relatório de novo.")


# =========================================================================== #
# 9. SOBRE
# =========================================================================== #
with T["Sobre o Painel"]:
    if T["Sobre o Painel"].open:
        barra_filtros()
        s1, s2 = st.columns([1.2, 1])
        with s1:
            st.markdown("### O que o painel mostra")
            st.markdown(
                "Este painel apresenta o **Diagnóstico Quantitativo da Amazônia Legal** (PRDA · Produto 1), "
                "no âmbito do projeto BRA/21/005 — SUDAM, PNUD e Instituto Publix. Ele permite ler cada indicador "
                "nas escalas **Brasil, Amazônia Legal, Grandes Regiões, Estados e Municípios**, com mapas, séries "
                "históricas, rankings e comparações.")
            mf = D["manifest"]
            st.markdown(
                "**Origem dos dados.** As bases vêm da planilha do Banco de Indicadores do PRDA "
                f"(*{mf['planilha']}*). Brasil, Grandes Regiões e Estados usam os valores publicados nas abas de "
                "recorte; os textos de cada indicador vêm da aba *Lista de Indicadores*.")
            st.markdown(
                "**Amazônia Legal.** Calculada a partir dos municípios marcados como *Amazônia Legal = SIM* "
                f"({D['n_mun_al']} municípios em {len(D['al_ufs'])} UFs), conforme a regra de agregação de cada "
                "indicador: soma, para totais, ou média ponderada (razão entre totais), para taxas e valores per capita. "
                "Cada regra foi conferida: aplicada aos municípios de cada estado, ela precisa reproduzir o valor estadual "
                "publicado. Quando a planilha não traz o denominador exato, o valor é uma **estimativa**, e o indicador "
                "avisa isso. Indicadores que só existem por estado, ou que nenhuma regra reproduz, ficam **sem valor para "
                "a Amazônia Legal**, com o motivo indicado, em vez de mostrar um número que não confere.")
            if PARCIAL:
                st.markdown("**Estados só em parte na Amazônia Legal.** " + nota_parcial("parcela") + " Quando a abrangência é "
                            "Amazônia Legal, o painel mostra só a parte desse estado que está na região, calculada com os "
                            "municípios dela. Os estados inteiros mais essa parte somam o total da Amazônia Legal. Indicadores "
                            "que só existem para o estado todo (como o IDHM) mostram o estado inteiro, com aviso. Quando a "
                            "abrangência é Brasil inteiro, o estado aparece inteiro. Na aba Perfil do Território dá para alternar entre "
                            "as duas leituras.")
            st.caption(f"Versão da base: {mf['versao']} · gerada em {mf['gerado_em'][:16].replace('T', ' ')}")
            st.markdown("**Faixas.** Os mapas e gráficos de distribuição dividem os territórios em cinco faixas de "
                        "mesmo tamanho (quintis) no ano selecionado.")
        with s2:
            st.markdown("### Disponibilidade dos dados")
            # a base só guarda células com valor: a cobertura é o nº de municípios com dado ÷ total de municípios
            eixo_sb = escolhe_eixo("w_sb_eixo", "Dimensão mostrada na disponibilidade e nas fichas", todos=True)
            ks = do_eixo(eixo_sb)
            if eixo_sb != "Todas as dimensões":
                st.caption("Indicadores com dado só por estado aparecem em branco: a cobertura é contada nos municípios.")
            cov = (L[(L.nivel == "Município") & L.ind.isin(ks)]
                   .groupby(["ind", "ano"], observed=True).size().div(D["n_mun"]).mul(100).unstack("ano")
                   .reindex(ks))
            fig = go.Figure(go.Heatmap(
                # anos como categorias: cada ano uma coluna da mesma largura, mesmo com anos sem dado no meio
                z=cov.values, x=[str(int(a)) for a in cov.columns], y=[REG[k].label for k in cov.index], zmin=0, zmax=100,
                colorscale=[[0, "#F4E3D7"], [.5, "#B2D78C"], [1, theme.INK]],
                # ano sem dado nenhum no indicador: célula em branco, sem texto (antes saía "NaN%")
                text=[[("" if np.isnan(v) else f"{v:.0f}%") for v in linha] for linha in cov.values], texttemplate="%{text}",
                textfont=dict(size=9), hovertemplate="%{y} · %{x}: %{z:.0f}% dos municípios<extra></extra>",
                showscale=False))
            fig.update_layout(height=26 * len(cov) + 40, margin=dict(l=0, r=0, t=0, b=0))
            fig.update_xaxes(type="category")
            plot(fig, "cov")
            st.caption("% de municípios com valor informado em cada ano. Lacunas vêm das bases de origem "
                       "(ex.: população em anos de Censo; PIB ainda não divulgado).")

        st.markdown("### Fichas dos indicadores")
        for k in ks:
            ik = REG[k]
            m = D["meta"].get(ik.key)
            with st.expander(sem_latex(f"{m.get('ref', ik.key) if m else ik.key} · {ik.label} — {ik.unit}")):
                if not m:
                    st.write("Sem ficha técnica cadastrada.")
                    continue
                m = {c: sem_latex(v) if isinstance(v, str) else v for c, v in m.items()}  # textos da ficha vão ao markdown
                st.markdown(m["description"])
                if m.get("category"):
                    st.markdown(f"*Recorte mostrado no painel:* **{m['category']}** (a ficha {m['ref']} reúne outras "
                                "categorias na planilha).")
                st.markdown(
                    f"- **Dimensão:** {m['axis']}\n- **Tema:** {m['theme']} · {m['subtheme']}\n"
                    f"- **Fonte:** {fonte_md(m['source'], m.get('table', ''), m.get('link', ''))}\n"
                    + (f"- **Fórmula:** {m['formula']}\n" if m.get("formula") else "") +
                    f"- **Periodicidade / série na fonte:** {m['periodicity']} · {m['series']}\n"
                    f"- **Anos no painel:** {faixas_anos(m.get('years', []), ik)}\n"
                    f"- **Unidade:** {m['unit']} · **Polaridade:** {m['polarity']}\n"
                    f"- **Regra de agregação (ficha):** {m['aggregation']} · **Menor unidade:** {m['minTerritory']}\n"
                    f"- **Amazônia Legal no painel:** {m['aggregationApplied'] + '.' if m.get('aggregationApplied') else '—'}"
                    + (f"\n- **Parcela dos estados só em parte na região:** não calculada — {m['parteAL']}"
                       if m.get("parteAL") else "")
                    + "".join(f"\n- **Fora do painel:** {x['anos']}"
                              + (f" ({' '.join(v for v in (x['nivel'], x['uf']) if v)})" if x["nivel"] or x["uf"] else "")
                              + f": {x['motivo']}" for x in m.get("discarded", [])))
                nota = D["meta"][ik.key].get("note")  # bloco HTML: o "$" não vira fórmula, vai sem escape
                if nota and nota != "—":
                    st.markdown(f'<div class="note"><b>Observação.</b> {nota}</div>', unsafe_allow_html=True)

# "Voltar ao padrão": desenhado agora, com os padrões de todos os controles da aba aberta já registrados
st.session_state["_padroes"] = {k: (list(v) if isinstance(v, list) else v) for k, v in PADROES.items()}
if BOTAO_PADRAO is not None:
    fora = alterados()
    BOTAO_PADRAO.button("Voltar ao padrão", on_click=limpar_filtros, key="limpar_filtros", disabled=not fora,
                        icon=":material/restart_alt:", width="stretch",
                        help=("Volta os filtros da barra lateral e as opções desta aba (níveis, escalas, ordem, "
                              "territórios, medidas…) ao modo inicial. O indicador e a dimensão escolhidos ficam."
                              + (f" Há {len(fora)} ajuste(s) fora do padrão agora." if fora else " Nada foi alterado.")))

theme.footer()
