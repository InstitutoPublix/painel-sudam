"""Gráficos Plotly do painel."""
from __future__ import annotations

import json
import math
import textwrap
from dataclasses import replace

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from . import fmt
from .data import ASSETS, Indicator, band_ranges, bands, n_bands
from .theme import (ACCENT, BG, BLUE, BROWN, COLORWAY, INK, LEVEL_COLOR, MELHOR, MUTED, ORANGE, PIOR, RED, SEQ, SEQ_CONT,
                    SURFACE, TEXT, text_on)


# --------------------------------------------------------------------------- #
# utilidades
# --------------------------------------------------------------------------- #
def _tick_text(ind: Indicator, v: float) -> str:
    """Rótulo de um tick; abaixo de 1 (na unidade exibida) ganha as casas decimais que faltam para não virar '0'."""
    x = abs(v * ind.scale)
    if 0 < x < 1:
        return replace(ind, decimals=max(ind.decimals, math.ceil(-math.log10(x)))).fmt(v)
    return ind.fmt(v)


def _ticks(ind: Indicator, lo: float, hi: float, log: bool = False, n: int = 5):
    if log and lo > 0:
        vals = [10 ** k for k in range(math.floor(math.log10(lo)), math.ceil(math.log10(hi)) + 1)]
    else:
        vals = list(np.linspace(lo, hi, n))
    return vals, [_tick_text(ind, v) for v in vals]


def value_axis(fig: go.Figure, ind: Indicator, lo: float, hi: float, axis: str = "y", log: bool = False, **kw):
    """Eixo de valores com rótulos compactos em pt-BR (ex.: 'R$ 5,9 tri')."""
    vals, txt = _ticks(ind, lo, hi, log)
    upd = fig.update_yaxes if axis == "y" else fig.update_xaxes
    upd(tickvals=vals, ticktext=txt, type="log" if log else "linear", **kw)


def _colors(labels_levels: list[tuple[str, str]]) -> dict[str, str]:
    pool = [c for c in COLORWAY if c not in (ACCENT,)]
    out, i = {}, 0
    for lab, nivel in labels_levels:
        if nivel == "Brasil":
            out[lab] = LEVEL_COLOR["Brasil"]
        elif nivel == "Amazônia Legal":
            out[lab] = ACCENT
        else:
            out[lab] = pool[i % len(pool)]
            i += 1
    return out


def low(text: str) -> str:
    """Primeira letra minúscula para usar no meio da frase, preservando siglas ('PIB municipal')."""
    palavra = text.split(" ", 1)[0]
    return text[0].lower() + text[1:] if len(text) > 1 and palavra[1:] == palavra[1:].lower() else text


def axis_label(ind: Indicator) -> str:
    """Nome do indicador com a unidade, para títulos de eixo e de legenda."""
    return f"{ind.label} · {ind.unit}" if "(" in ind.unit else f"{ind.label} ({ind.unit})"


def seq(ind: Indicator) -> list[str]:
    """Faixas do menor ao maior valor: sempre mais escuro = valor maior, na mesma paleta verde para todos os
    indicadores (a polaridade aparece na legenda e nas cores de melhor/pior das tabelas, não no mapa)."""
    return SEQ


def sim_nao(ind: Indicator, level: str) -> bool:
    """Indicador sim/não mostrado por município: mapa, legenda e tabelas dizem "Sim"/"Não" no lugar de faixas de valor
    (nos estados e acima, o mesmo indicador é uma contagem ou um percentual de municípios)."""
    return ind.binary and level == "Município"


def sim_nao_txt(v: float) -> str:
    return "Sim" if v > 0 else "Não"


def band_colors(ind: Indicator, m: int) -> list[str]:
    """m cores espaçadas ao longo da paleta de 5 (m < 5 quando valores repetidos reduzem as faixas)."""
    base = seq(ind)
    return [base[int(round(i))] for i in np.linspace(0, len(base) - 1, m)] if m > 1 else [base[2]]


def seq_cont(ind: Indicator) -> list:
    return SEQ_CONT


def continuous_colors(values: pd.Series, ind: Indicator) -> list[str]:
    """Cor de cada valor na escala contínua do mapa (logarítmica se o indicador pedir), para pintar a tabela
    com as mesmas cores do mapa."""
    v = values.astype(float)
    if ind.log:
        v = np.log10(v.clip(lower=positive_min(v)))
    lo, hi = float(v.min()), float(v.max())
    t = ((v - lo) / (hi - lo)).fillna(0).values if hi > lo else np.zeros(len(v))
    pts = seq_cont(ind)
    ps = [p for p, _ in pts]
    rgb = np.array([[int(c.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)] for _, c in pts], dtype=float)
    cols = np.column_stack([np.interp(t, ps, rgb[:, k]) for k in range(3)]).round().astype(int)
    return [f"#{r:02X}{g:02X}{b:02X}" for r, g, b in cols]


def positive_min(s: pd.Series, default: float = 1) -> float:
    s = s[s > 0]
    return float(s.min()) if len(s) else default


_GEO: dict[str, dict] = {}


def geojson(level: str) -> dict:
    """Malhas do IBGE (arquivos em assets/geo), com coordenadas arredondadas."""
    key = {"Estado": "uf", "Grande Região": "rg"}.get(level, "mun")
    if key not in _GEO:
        gj = json.loads((ASSETS / "geo" / f"{key}.json").read_text())

        def rnd(c):
            return [round(c[0], 3), round(c[1], 3)] if isinstance(c[0], (int, float)) else [rnd(x) for x in c]

        for f in gj["features"]:
            f["geometry"]["coordinates"] = rnd(f["geometry"]["coordinates"])
            f["id"] = f["properties"]["codarea"]
        _GEO[key] = gj
    return _GEO[key]


# --------------------------------------------------------------------------- #
# mapa
# --------------------------------------------------------------------------- #
_CENTRO: dict[str, tuple[float, float]] = {}


def _centro(feature: dict) -> tuple[float, float]:
    """(lat, lon) do centroide do maior polígono de uma feição (fórmula da área de Gauss)."""
    if feature["id"] not in _CENTRO:
        g = feature["geometry"]
        rings = [p[0] for p in (g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]])]
        best, area_best = rings[0], -1.0
        for r in rings:
            xs, ys = np.array([c[0] for c in r]), np.array([c[1] for c in r])
            a = abs(np.dot(xs, np.roll(ys, -1)) - np.dot(ys, np.roll(xs, -1))) / 2
            if a > area_best:
                best, area_best = r, a
        xs, ys = np.array([c[0] for c in best]), np.array([c[1] for c in best])
        cross = xs * np.roll(ys, -1) - np.roll(xs, -1) * ys
        a6 = cross.sum() * 3
        cx = ((xs + np.roll(xs, -1)) * cross).sum() / a6 if a6 else xs.mean()
        cy = ((ys + np.roll(ys, -1)) * cross).sum() / a6 if a6 else ys.mean()
        _CENTRO[feature["id"]] = (float(cy), float(cx))
    return _CENTRO[feature["id"]]


def choropleth(df: pd.DataFrame, ind: Indicator, level: str, mode: str = "faixas",
               zoom: float = 3.2, center=(-9.0, -54.0), height: int = 560, rotulos: bool = True,
               destaque_al: bool = False, al_parcial: tuple = (),
               brasil=(-12.5, -42.5), legenda: bool | float = False) -> go.Figure:
    """df: cod, label, valor (e uf, al). `brasil`: onde escrever o nome do país. `legenda`: desenha as faixas num cartão (True, ou um fator de escala < 1 para mapas pequenos)
    dentro do mapa (sai em prints e exportações) em vez de deixá-las para o HTML abaixo do gráfico. mode: 'faixas' (quantis) ou 'continua' (log se o indicador pedir).
    rotulos: siglas das UFs sobre o mapa de estados (quando há poucos estados ou o mapa é grande).
    destaque_al: contorno mais forte nos territórios da Amazônia Legal, quando o mapa traz também os de fora.
    al_parcial: UFs só em parte na Amazônia Legal; ficam sem o contorno forte, pois o estado inteiro não pertence a ela.
    O contorno forte desses estados é desenhado só em volta da parte que fica na região (assets/geo/al_parcial.json)."""
    gj_all = geojson(level)
    larg = {"Estado": 2, "Grande Região": 1}.get(level, 7)  # dígitos do código IBGE em cada nível
    ids = set(df.cod.astype(str).str.zfill(larg))
    sub = {"type": "FeatureCollection", "features": [f for f in gj_all["features"] if f["id"] in ids]}
    fig = go.Figure()

    # contexto: contorno de todas as UFs
    uf = geojson("Estado")
    fig.add_trace(go.Choroplethmap(
        geojson=uf, locations=[f["id"] for f in uf["features"]], z=[0] * len(uf["features"]),
        colorscale=[[0, "rgba(4,65,60,0.03)"], [1, "rgba(4,65,60,0.03)"]], showscale=False,
        marker_line_color="rgba(4,65,60,0.45)", marker_line_width=0.7, hoverinfo="skip"))

    codes = df.cod.astype(str).str.zfill(larg)
    hover = df.label + "<br><b>" + df.valor.map(sim_nao_txt if sim_nao(ind, level) else ind.fmt) + "</b>"
    if mode == "faixas":
        b = bands(df.valor).astype(int)
        m = int(b.max()) + 1
        scale = []
        for i, c in enumerate(band_colors(ind, m)):
            scale += [[i / m, c], [(i + 1) / m, c]]
        fig.add_trace(go.Choroplethmap(
            geojson=sub, locations=codes, z=b + 0.5, zmin=0, zmax=m, colorscale=scale, showscale=False,
            text=hover, hovertemplate="%{text}<extra></extra>",
            marker_line_color="rgba(255,253,247,0.9)", marker_line_width=0.25 if level == "Município" else 0.8))
    else:
        if ind.log:
            lo = positive_min(df.valor)
            z = np.log10(df.valor.clip(lower=lo))
            vals, txt = _ticks(ind, lo, df.valor.max(), log=True)
            tickvals = [math.log10(v) for v in vals]
        else:
            z = df.valor
            tickvals, txt = _ticks(ind, df.valor.min(), df.valor.max())
        fig.add_trace(go.Choroplethmap(
            geojson=sub, locations=codes, z=z, colorscale=seq_cont(ind), text=hover,
            hovertemplate="%{text}<extra></extra>",
            marker_line_color="rgba(255,253,247,0.9)", marker_line_width=0.25 if level == "Município" else 0.8,
            colorbar=dict(tickvals=tickvals, ticktext=txt, len=0.6, thickness=10, title=dict(text=ind.unit, side="right"),
                          tickfont=dict(size=10, color=MUTED), outlinewidth=0)))
    if destaque_al and "al" in df:
        em_al = df.al.fillna(False).astype(bool).values
        if level == "Estado" and al_parcial and "uf" in df:
            em_al = em_al & ~df.uf.isin(al_parcial).values
        if em_al.any() and not em_al.all():
            fig.add_trace(go.Choroplethmap(
                geojson=sub, locations=codes[em_al], z=[0] * int(em_al.sum()), showscale=False, hoverinfo="skip",
                colorscale=[[0, "rgba(0,0,0,0)"], [1, "rgba(0,0,0,0)"]],
                marker_line_color=TEXT, marker_line_width=2.2 if level == "Estado" else 0.9))
    if level == "Estado" and al_parcial and "uf" in df and df.uf.isin(al_parcial).any():
        # contorno só da parte do estado que fica na Amazônia Legal (gerado por scripts/geo_al_parcial.py)
        arq = ASSETS / "geo" / "al_parcial.json"
        if arq.exists():
            gp = json.loads(arq.read_text())
            gp["features"] = [f for f in gp["features"] if f["properties"]["uf"] in set(df.uf)]
            fig.add_trace(go.Choroplethmap(
                geojson=gp, locations=[f["id"] for f in gp["features"]], z=[0] * len(gp["features"]), showscale=False,
                hoverinfo="skip", colorscale=[[0, "rgba(0,0,0,0)"], [1, "rgba(0,0,0,0)"]],
                marker_line_color=TEXT, marker_line_width=2.2))
    if level == "Grande Região" and rotulos:
        feats = {f["id"]: f for f in sub["features"]}
        ok = [i for i, c in enumerate(codes) if c in feats]
        b = bands(df.valor).astype(int).values
        cores_b = band_colors(ind, int(b.max()) + 1)
        for i in ok:
            la, lo = _centro(feats[codes.iloc[i]])
            fig.add_trace(go.Scattermap(
                lat=[la], lon=[lo], mode="text", showlegend=False, hoverinfo="skip", text=[str(df.label.iloc[i])],
                textfont=dict(size=12, color=text_on(cores_b[b[i]]))))
    if level == "Estado" and rotulos and "uf" in df and (len(df) <= 12 or height >= 560):
        feats = {f["id"]: f for f in sub["features"]}
        ok = [i for i, c in enumerate(codes) if c in feats]
        centros = [_centro(feats[codes.iloc[i]]) for i in ok]
        b = bands(df.valor).astype(int).values
        cores_b = band_colors(ind, int(b.max()) + 1)
        tcor = [text_on(cores_b[b[i]]) for i in ok]
        for cor in dict.fromkeys(tcor):  # a cor do texto não aceita lista: um traço por cor (claro ou escuro)
            idx = [j for j, c in enumerate(tcor) if c == cor]
            fig.add_trace(go.Scattermap(
                lat=[centros[j][0] for j in idx], lon=[centros[j][1] for j in idx], mode="text", showlegend=False,
                hoverinfo="skip", text=[str(df.uf.iloc[ok[j]]) for j in idx], textfont=dict(size=11, color=cor)))
    # o fundo "carto-positron-nolabels" mostra os países vizinhos sem nomes (os do fundo padrão vêm em inglês, BRAZIL):
    # os nomes são escritos aqui em português, o do Brasil maior, em negrito e mais escuro que os demais
    fig.add_trace(go.Scattermap(
        lat=[la for _, la, _ in _PAISES], lon=[lo for _, _, lo in _PAISES], mode="text", showlegend=False,
        hoverinfo="skip", text=[n for n, _, _ in _PAISES], textfont=dict(size=11, color="#7b858d")))
    if level != "Grande Região":  # no mapa de regiões o país inteiro está colorido e o nome só atrapalharia
        # texto cinza discreto, no estilo do rótulo do fundo antigo, com contorno branco (oito cópias brancas deslocadas ~1 px por baixo): lê-se sobre qualquer cor
        d = 0.05
        for dy, dx in ((d, 0), (-d, 0), (0, d), (0, -d), (d, d), (d, -d), (-d, d), (-d, -d)):
            fig.add_trace(go.Scattermap(lat=[brasil[0] + dy], lon=[brasil[1] + dx], mode="text", showlegend=False,
                                        hoverinfo="skip", text=["BRASIL"],
                                        textfont=dict(size=13, color="#ffffff", family="Open Sans Bold")))
        fig.add_trace(go.Scattermap(lat=[brasil[0]], lon=[brasil[1]], mode="text", showlegend=False, hoverinfo="skip",
                                    text=["BRASIL"], textfont=dict(size=13, color="#6b7780", family="Open Sans Bold")))
    if legenda and mode == "faixas":
        anots, formas = _cartao_faixas(df, ind, level, 1.0 if legenda is True else float(legenda))
        for s in formas:
            fig.add_shape(**s)
        for a in anots:
            fig.add_annotation(**a)
    fig.update_layout(map=dict(style="carto-positron-nolabels", zoom=zoom, center=dict(lat=center[0], lon=center[1])),
                      margin=dict(l=0, r=0, t=0, b=0), height=height)
    return fig


_PAISES = [("VENEZUELA", 7.0, -65.5), ("GUIANA", 7.0, -58.8), ("SURINAME", 5.9, -55.9),
           ("GUIANA FRANCESA", 4.7, -53.1), ("COLÔMBIA", 3.0, -72.5), ("PERU", -9.5, -74.5), ("BOLÍVIA", -16.5, -64.5),
           ("PARAGUAI", -23.3, -58.4), ("ARGENTINA", -30.0, -61.0), ("URUGUAI", -32.8, -56.0)]


def _cartao_faixas(df: pd.DataFrame, ind: Indicator, level: str, k: float = 1.0) -> tuple[list[dict], list[dict]]:
    """Legenda em cartão branco no canto inferior esquerdo do mapa: título, unidade, régua 'Menor … Maior', uma linha por
    faixa (quadrado de cor, intervalo e nº de territórios entre parênteses) e a explicação do parêntese.
    Cada elemento é uma anotação posicionada em pixels a partir do canto do mapa: o cartão é uma anotação com largura e
    altura fixas, e os textos e quadrados de cor ficam por cima, linha a linha."""
    rng = band_ranges(df.valor)
    cores = band_colors(ind, len(rng))
    limites = [x for lo, hi, _ in rng for x in (lo, hi)]
    txt = dict(zip(limites, ind.fmt_col(limites)))  # todos os limites na mesma escala
    sn = sim_nao(ind, level)
    if sn:  # sim/não: uma linha "Sim" e uma "Não", sem régua de menor a maior
        txt = {x: sim_nao_txt(x) for x in limites}
        rng, cores = rng[::-1], cores[::-1]
    plural = {"Estado": "estados", "Município": "municípios", "Grande Região": "regiões"}.get(level, "territórios")
    nota = f"( ) número de {plural}" + (f"; faixas reduzidas a {len(rng)} por valores repetidos"
                                         if len(rng) < n_bands(len(df)) and not sn else "")
    tit = textwrap.wrap(ind.label, round(34 / k)) or [""]
    uni = ["cada município: Sim ou Não"] if sn else (textwrap.wrap(ind.unit, round(44 / k)) or [""])  # a unidade é a dos totais
    nota_l = textwrap.wrap(nota, round(44 / k))
    # linhas (altura em px; `k` reduz o cartão todo em mapas pequenos, conteúdo): título, unidade, régua, faixas, nota
    linhas = ([(round(20 * k), "tit", t) for t in tit] + [(round(16 * k), "uni", u) for u in uni]
              + ([] if sn else [(round(26 * k), "regua", None)])
              + [(round(22 * k), "faixa", (cor, lo, hi, n)) for cor, (lo, hi, n) in zip(cores, rng)]
              + [(round(17 * k), "nota", t) for t in nota_l])
    pad, marg = round(12 * k), 10
    # largura pelo texto mais comprido (aprox. 8 px por letra do título, 7,4 nas faixas, 6 nas notas), entre 210 e 300 px
    def _fx(lo, hi, n):
        return f"{txt[lo]} – {txt[hi]} ({n})"
    mais_larga = max([8.2 * max(map(len, tit)) + 5, 6.2 * max(map(len, uni)), 6.2 * max(map(len, nota_l or [""])), 190]
                     + [7.6 * len(_fx(lo, hi, n)) + 28 for lo, hi, n in rng])
    larg = int(min(300 * k, max(210 * k, mais_larga * k + 2 * pad)))
    alt = sum(h for h, _, _ in linhas) + 2 * pad
    anots = []
    # fundo de cantos arredondados: um retângulo largo, um alto e quatro círculos, todos em pixels (a anotação sozinha
    # não arredonda); o mesmo conjunto 1 px maior, em cinza, por baixo, faz a borda
    def _fundo(cor, ext, raio):
        x0, y0, x1, y1 = marg - ext, marg - ext, marg + larg + ext, marg + alt + ext
        base = dict(xref="paper", yref="paper", xanchor=0, yanchor=0, xsizemode="pixel", ysizemode="pixel",
                    fillcolor=cor, line=dict(width=0), layer="above")
        return [dict(base, type="rect", x0=x0 + raio, x1=x1 - raio, y0=y0, y1=y1),
                dict(base, type="rect", x0=x0, x1=x1, y0=y0 + raio, y1=y1 - raio)] + [
            dict(base, type="circle", x0=xa, x1=xa + 2 * raio, y0=ya, y1=ya + 2 * raio)
            for xa in (x0, x1 - 2 * raio) for ya in (y0, y1 - 2 * raio)]
    raio = 9
    formas = _fundo("#d5dbd8", 1, raio + 1) + _fundo("#ffffff", 0, raio)

    def peca(x, y_centro, **kw):  # x e y em pixels dentro do cartão (y medido de cima para baixo)
        d = dict(xref="paper", yref="paper", x=0, y=0, xanchor="left", yanchor="middle", showarrow=False,
                 xshift=marg + pad + x, yshift=marg + alt - y_centro, align="left")
        d.update(kw)
        return d

    def quadrado(x, y_centro, cor):
        return peca(x, y_centro, text=" ", width=round(15 * k), height=round(15 * k), bgcolor=cor, bordercolor="rgba(0,0,0,0.12)",
                    borderwidth=1)

    y = pad
    for h, tipo, v in linhas:
        yc = y + h / 2
        if tipo == "tit":
            anots.append(peca(0, yc, text=f"<b>{v}</b>", font=dict(size=round(15 * k), color=TEXT)))
        elif tipo == "uni":
            anots.append(peca(0, yc, text=v, font=dict(size=round(12 * k), color=MUTED)))
        elif tipo == "regua":
            anots.append(peca(0, yc, text="Menor", font=dict(size=round(12 * k), color=MUTED)))
            x0 = round(46 * k)
            anots += [quadrado(x0 + round(16 * k) * i, yc, cor) for i, cor in enumerate(cores)]
            anots.append(peca(x0 + round(16 * k) * len(cores) + 8, yc, text="Maior", font=dict(size=round(12 * k), color=MUTED)))
        elif tipo == "faixa":
            cor, lo, hi, n = v
            faixa = txt[lo] if txt[lo] == txt[hi] else f"{txt[lo]} – {txt[hi]}"
            anots.append(quadrado(0, yc, cor))
            anots.append(peca(round(24 * k), yc, text=f'{faixa} <span style="color:{MUTED}">({n})</span>',
                              font=dict(size=round(14 * k), color=TEXT)))
        else:
            anots.append(peca(0, yc, text=f"<i>{v}</i>", font=dict(size=round(11.5 * k), color=MUTED)))
        y += h
    return anots, formas


def legend_html(df: pd.DataFrame, ind: Indicator, level: str = "Município") -> str:
    """Uma entrada por faixa existente: intervalo de valores (um só valor quando a faixa é de valores iguais)
    e quantos territórios ela reúne."""
    rng = band_ranges(df.valor)
    limites = [x for lo, hi, _ in rng for x in (lo, hi)]
    txt = dict(zip(limites, ind.fmt_col(limites)))  # todos os limites na mesma escala
    cores = band_colors(ind, len(rng))
    sn = sim_nao(ind, level)
    if sn:
        txt = {x: sim_nao_txt(x) for x in limites}
        rng, cores = rng[::-1], cores[::-1]
    def faixa(lo, hi):
        return txt[lo] if txt[lo] == txt[hi] else f"{txt[lo]} – {txt[hi]}"
    items = "".join(f'<span><i style="background:{c}"></i>{faixa(lo, hi)} <em>({n})</em></span>'
                    for c, (lo, hi, n) in zip(cores, rng))
    if sn:
        return (f'<div class="legend"><div class="ltit"><b>{ind.label}</b> '
                f'<span class="lnote">(entre parênteses, nº de municípios)</span></div>'
                f'<div class="litens">{items}</div></div>')
    nota = ""
    if len(rng) < n_bands(len(df)):
        nota = '<span class="lnote">Valores repetidos agruparam as faixas; por isso há menos de ' \
               f'{n_bands(len(df))}.</span>'
    # título e explicação na primeira linha; todas as faixas juntas na linha de baixo
    return (f'<div class="legend"><div class="ltit"><b>Faixas de {low(axis_label(ind))}</b> '
            f'<span class="lnote">(menor → maior · entre parênteses, nº de territórios)</span></div>'
            f'<div class="litens">{items}</div>{nota}</div>')


# --------------------------------------------------------------------------- #
# distribuição / ranking
# --------------------------------------------------------------------------- #
def histogram(df: pd.DataFrame, ind: Indicator, log: bool = False, ref: tuple[str, float] | None = None,
              height: int = 300) -> go.Figure:
    """Distribuição dos territórios; marca a mediana e, se dado, um valor de referência (ex.: Brasil).
    Em escala logarítmica os intervalos são calculados nos logaritmos e o eixo recebe os rótulos reais.
    Com cauda muito longa (máximo bem acima do percentil 99), o eixo para no percentil 99 e o gráfico
    avisa quantos territórios ficaram além dele."""
    v = df.valor.astype(float)
    log = log and (v > 0).all()
    fora = 0
    if not log:
        p99 = float(v.quantile(.99))
        if p99 > v.min() and v.max() > 1.5 * p99:
            fora = int((v > p99).sum())
            v = v[v <= p99]
    t = np.log10(v) if log else v
    n = int(np.clip(np.sqrt(len(v)), 8, 30))
    cnt, edges = np.histogram(t, bins=n)
    mid, w = (edges[:-1] + edges[1:]) / 2, np.diff(edges)
    f = (lambda x: 10 ** x) if log else (lambda x: x)
    lo_t, hi_t = f(edges[:-1]), f(edges[1:])
    # vão de 20% do intervalo: com ~30 barras num quadro estreito, um vão menor fica abaixo de 1 pixel e o navegador
    # o desenha ora com 1 pixel, ora sem nenhum, e o espaçamento parece irregular
    fig = go.Figure(go.Bar(
        x=mid, y=cnt, width=w * .8, marker=dict(color=ACCENT, cornerradius=2, line=dict(width=0)),
        customdata=np.column_stack([[ind.fmt(a) for a in lo_t], [ind.fmt(b) for b in hi_t]]),
        hovertemplate="%{customdata[0]} – %{customdata[1]}<br><b>%{y}</b> municípios<extra></extra>"))
    g = (lambda x: float(np.log10(x))) if log else float
    marks = [("Mediana", float(df.valor.median()), ORANGE)] \
        + ([(ref[0], ref[1], RED)] if ref and not fmt.isna(ref[1]) else [])
    for nome, x, cor in marks:
        if (log and x <= 0) or not edges[0] - w[0] <= g(x) <= edges[-1] + w[-1]:
            continue  # fora do trecho desenhado (ex.: Brasil acima do percentil 99)
        fig.add_vline(x=g(x), line=dict(color=cor, width=2, dash="dash"))
    top = float(cnt.max()) * 1.32
    for i, (nome, x, cor) in enumerate(marks):  # rótulos numa faixa acima das barras, um sobre o outro
        if (log and x <= 0) or not edges[0] - w[0] <= g(x) <= edges[-1] + w[-1]:
            continue
        fig.add_annotation(x=g(x), y=top * (1 - .1 * i), yref="y", text=f"{nome}: {ind.fmt(x)}", showarrow=False,
                           xanchor="left", xshift=4, font=dict(color=cor, size=11), bgcolor="rgba(255,255,255,.8)")
    ticks = _ticks(ind, float(v.min()), float(v.max()), log)[0]
    ticks = [x for x in ticks if not log or x > 0]
    fig.update_xaxes(tickvals=[g(x) for x in ticks], ticktext=[ind.fmt(x) for x in ticks], title=axis_label(ind),
                     range=[edges[0] - w[0], edges[-1] + w[-1]])
    fig.update_yaxes(title="Nº de municípios", range=[0, top * 1.05])
    if fora:
        fig.add_annotation(x=1, y=1.0, xref="paper", yref="paper", xanchor="right", yanchor="bottom", showarrow=False,
                           text=f"{fora} municípios acima de {ind.fmt(float(v.max()))} não aparecem",
                           font=dict(size=10, color=MUTED))
    fig.update_layout(height=height, bargap=0, margin=dict(l=0, r=0, t=22, b=6))
    return fig


def hbar(df: pd.DataFrame, ind: Indicator, n: int = 10, highlight: str | None = None,
         ascending: bool = False, height: int | None = None, color: str = ACCENT) -> go.Figure:
    d = df.nsmallest(n, "valor") if ascending else df.nlargest(n, "valor")
    d = d.iloc[::-1]
    cols = [ORANGE if highlight and l == highlight else color for l in d.label]
    if highlight is None:
        cols = [color] * len(d)
    fig = go.Figure(go.Bar(
        x=d.valor, y=d.label, orientation="h", marker=dict(color=cols, cornerradius=4),
        text=ind.fmt_col(d.valor), textposition="outside", cliponaxis=False,
        hovertemplate="%{y}<br><b>%{text}</b><extra></extra>"))
    fig.update_layout(height=height or max(240, 30 * len(d) + 40), margin=dict(l=0, r=70, t=6, b=6),
                      yaxis=dict(automargin=True, tickfont=dict(size=11)), xaxis=dict(visible=False))
    return fig


ORDEM_NIVEL = {"Brasil": 1, "Amazônia Legal": 2, "Grande Região": 3, "Estado": 4}  # ordem das legendas


def benchmark(df: pd.DataFrame, ind: Indicator, log: bool = False, height: int | None = None,
              refs: list[tuple[str, float]] | None = None) -> go.Figure:
    """df: label, nivel, valor — barras horizontais coloridas por granularidade. refs: (nível, valor) desenhados como
    linhas verticais de referência atrás das barras (ex.: Amazônia Legal e Brasil no gráfico dos estados)."""
    d = df.sort_values("valor")
    d = d.assign(_t=ind.fmt_col(d.valor))  # rótulos na mesma escala em todas as barras
    niveis = list(dict.fromkeys(d.nivel))
    fig = go.Figure()
    for nivel, g in d.groupby("nivel", sort=False):
        fig.add_trace(go.Bar(
            x=g.valor, y=g.label, orientation="h", name=nivel, marker=dict(color=LEVEL_COLOR.get(nivel, MUTED),
                                                                          cornerradius=3),
            text=g._t, textposition="outside", cliponaxis=False, showlegend=len(niveis) > 1,
            legendrank=ORDEM_NIVEL.get(nivel, 9),
            hovertemplate="%{y} · " + nivel + "<br><b>%{text}</b><extra></extra>"))
    # linhas de referência: sólidas, atrás das barras (os números das barras ficam legíveis) e com o nome escrito no
    # topo, na cor do nível; dois nomes próximos vão em alturas diferentes para não se sobreporem
    vals = [float(v) for v in d.valor if not fmt.isna(v)]
    pos = lambda v: math.log10(v) if log else v  # noqa: E731 — num eixo log, anotações usam o log10 (formas não)
    refs_ok = [(n, float(v)) for n, v in refs or [] if v is not None and not fmt.isna(v) and (v > 0 or not log)]
    if refs_ok and vals:
        todos = vals + [v for _, v in refs_ok]
        lo = pos(min(v for v in todos if v > 0)) if log else min(0.0, min(todos))
        hi = pos(max(todos))
        larg = (hi - lo) or 1.0
        # pontos invisíveis no valor de cada referência, para a escala do eixo incluir a linha
        fig.add_trace(go.Scatter(x=[v for _, v in refs_ok], y=[d.label.iloc[-1]] * len(refs_ok), mode="markers",
                                 marker=dict(opacity=0), showlegend=False, hoverinfo="skip"))
        ordem = sorted(refs_ok, key=lambda r: r[1])
        linha_ant = None
        for nome, v in ordem:
            cor = LEVEL_COLOR.get(nome, MUTED)
            fig.add_shape(type="line", xref="x", yref="paper", x0=v, x1=v, y0=0, y1=1, layer="below",
                          line=dict(color=cor, width=2))
            perto = linha_ant is not None and (pos(v) - linha_ant[0]) / larg < 0.3 and linha_ant[1] == 0
            nivel_txt = 1 if perto else 0
            fig.add_annotation(x=pos(v), xref="x", y=1, yref="paper", yanchor="bottom", yshift=2 + 17 * nivel_txt,
                               text=f"<b>{nome}</b> {ind.fmt(v)}", showarrow=False, font=dict(size=11, color=cor),
                               xanchor="center", bgcolor="rgba(0,0,0,0)")
            linha_ant = (pos(v), nivel_txt)
    n_linhas_txt = 2 if refs_ok and len(refs_ok) > 1 else 1 if refs_ok else 0
    topo = 34 if len(niveis) > 1 else 6 + 18 * n_linhas_txt
    fig.update_layout(height=height or max(300, 22 * len(d) + topo + 46), barmode="overlay",
                      margin=dict(l=0, r=70, t=topo, b=6),
                      legend=dict(orientation="h", x=0, y=1, yanchor="bottom", traceorder="normal",
                                  title_text="Nível:" if len(niveis) > 1 else ""))
    fig.update_xaxes(type="log" if log else "linear", visible=False)
    fig.update_layout(yaxis=dict(categoryorder="array", categoryarray=list(d.label), tickfont=dict(size=11),
                                 automargin=True))
    return fig


def tipico_por_uf(df: pd.DataFrame, ind: Indicator | None = None) -> str:
    """Medida que resume os municípios de cada UF: 'media' quando o indicador só tem 0 e 100 (sim/não por município,
    em que a média é o % de municípios); 'soma' (total da UF) nos somáveis em que a maioria dos municípios tem zero
    (ex.: garimpo, açaí), pois aí o município do meio vale zero em quase toda UF; 'mediana' nos demais casos."""
    if set(df.valor.dropna().unique()) <= {0.0, 100.0}:
        return "media"
    if ind is not None and ind.additive and (esparso(df) or binario(df)):
        return "soma"  # 0/1 somável: o total da UF é o nº de municípios com o item
    return "mediana"


def binario(df: pd.DataFrame) -> bool:
    """Indicador sim/não por município: só 0 e 1, ou só 0 e 100 (% já aplicado)."""
    v = set(df.valor.dropna().unique())
    return bool(v) and (v <= {0.0, 1.0} or v <= {0.0, 100.0})


def esparso(df: pd.DataFrame) -> bool:
    """Metade ou mais dos territórios com valor zero (ex.: área de garimpo, produção de açaí)."""
    return len(df) > 0 and float((df.valor == 0).mean()) >= 0.5


def bars_by_uf(df: pd.DataFrame, ind: Indicator, height: int | None = None) -> go.Figure:
    """Barras com o valor do município típico de cada UF (mediana; média nos indicadores sim/não), da maior para a
    menor. Ao passar o mouse: o maior e o menor município da UF e quantos municípios ela tem. df: label, uf, valor."""
    medida = tipico_por_uf(df, ind)
    g = df.groupby("uf").valor
    r = pd.DataFrame({"v": {"mediana": g.median, "media": g.mean, "soma": g.sum}[medida](), "n": g.size(),
                      "min": g.min(), "max": g.max()})
    r["menor"] = df.loc[g.idxmin()].set_index("uf").label
    r["maior"] = df.loc[g.idxmax()].set_index("uf").label
    r = r.sort_values("v", ascending=False).iloc[::-1]
    nome = {"mediana": "Município típico (mediana)", "media": "% dos municípios", "soma": "Total da UF"}[medida]
    fig = go.Figure(go.Bar(
        x=r.v, y=r.index, orientation="h", marker=dict(color=ACCENT, cornerradius=4),
        text=ind.fmt_col(r.v), textposition="outside", cliponaxis=False,
        customdata=np.column_stack([r.n, r["menor"], r["min"].map(ind.fmt), r["maior"], r["max"].map(ind.fmt)]),
        hovertemplate="<b>%{y}</b> · %{customdata[0]} municípios<br>" + nome + ": <b>%{text}</b><br>"
                      "Menor: %{customdata[1]} (%{customdata[2]})<br>Maior: %{customdata[3]} (%{customdata[4]})"
                      "<extra></extra>"))
    fig.update_layout(height=height or int(np.clip(24 * len(r) + 50, 300, 560)), margin=dict(l=0, r=70, t=6, b=6),
                      yaxis=dict(automargin=True, tickfont=dict(size=12)), xaxis=dict(visible=False))
    return fig


def box_by_uf(df: pd.DataFrame, ind: Indicator, log: bool = True) -> go.Figure:
    order = df.groupby("uf").valor.median().sort_values(ascending=False).index
    fig = go.Figure()
    for i, uf in enumerate(order):
        g = df[df.uf == uf]
        fig.add_trace(go.Box(
            y=g.valor, name=uf, boxpoints="outliers", marker=dict(color=COLORWAY[i % len(COLORWAY)], size=3),
            line=dict(width=1.3), text=g.label, hovertemplate="%{text}<br><b>%{customdata}</b><extra></extra>",
            customdata=g.valor.map(ind.fmt), showlegend=False))
    fig.update_layout(height=420, xaxis_title="UF (da maior para a menor mediana)")
    value_axis(fig, ind, positive_min(df.valor) if log else df.valor.min(), df.valor.max(), "y", log,
               title=axis_label(ind))
    return fig


def scatter(df: pd.DataFrame, xi: Indicator, yi: Indicator, log: bool = True, fit: bool = True,
            size_col: str | None = None, height: int = 480) -> go.Figure:
    """df: label, uf, x, y, (size)."""
    fig = go.Figure()
    ufs = sorted(df.uf.dropna().unique()) if df.uf.notna().any() else [None]
    for i, uf in enumerate(ufs):
        g = df if uf is None else df[df.uf == uf]
        sz = 7 if size_col is None else np.clip(np.sqrt(g[size_col]) / 40, 4, 38)
        fig.add_trace(go.Scatter(
            x=g.x, y=g.y, mode="markers", name=str(uf or "Territórios"), text=g.label,
            customdata=np.c_[g.x.map(xi.fmt), g.y.map(yi.fmt)],
            marker=dict(size=sz, color=COLORWAY[i % len(COLORWAY)], opacity=.72,
                        line=dict(width=.5, color=SURFACE)),
            hovertemplate="<b>%{text}</b><br>" + xi.label + ": %{customdata[0]}<br>" + yi.label +
                          ": %{customdata[1]}<extra></extra>"))
    ok = df[(df.x > 0) & (df.y > 0)] if log else df
    if fit and len(ok) > 5:
        fx, fy = (np.log10(ok.x), np.log10(ok.y)) if log else (ok.x, ok.y)
        a, b = np.polyfit(fx, fy, 1)
        xs = np.linspace(fx.min(), fx.max(), 40)
        r = np.corrcoef(fx, fy)[0, 1]
        fig.add_trace(go.Scatter(
            x=10 ** xs if log else xs, y=10 ** (a * xs + b) if log else a * xs + b, mode="lines",
            name="Tendência média (linha tracejada)", line=dict(color=TEXT, dash="dash", width=1.5), hoverinfo="skip"))
    fig.update_layout(height=height, legend=dict(orientation="h", y=-0.2, title_text="UF:"))
    value_axis(fig, xi, positive_min(df.x) if log else df.x.min(), df.x.max(), "x", log, title=axis_label(xi))
    value_axis(fig, yi, positive_min(df.y) if log else df.y.min(), df.y.max(), "y", log, title=axis_label(yi))
    return fig


def _quebra(rotulo: str, largura: int = 22) -> str:
    """Quebra um rótulo longo em linhas; a marca " *" do fim fica junto da última palavra."""
    marca = " *" if rotulo.endswith(" *") else ""
    base = rotulo[: len(rotulo) - len(marca)]
    return ("<br>".join(textwrap.wrap(base, largura)) or base) + marca


def corr_matrix(m: pd.DataFrame, rotulos: list[str], height: int | None = None) -> go.Figure:
    """Matriz de correlação em triângulo (cada par aparece uma vez): marrom = relação negativa, verde = positiva, claro =
    perto de zero; o coeficiente aparece em cada célula, em negrito a partir de 0,3."""
    z = m.to_numpy(float)
    n = len(rotulos)
    z = np.where(np.tril(np.ones((n, n), dtype=bool), -1), z, np.nan)[1:, :-1]  # abaixo da diagonal

    def _txt(v):
        if np.isnan(v):
            return ""
        r = round(float(v), 2) + 0.0  # + 0.0: sem "−0,00"
        s = fmt.num(r, 2).replace("-", "−")
        return f"<b>{s}</b>" if abs(r) >= .3 else s

    txt = [[_txt(v) for v in linha] for linha in z]
    eixo = [_quebra(r) for r in rotulos]
    fig = go.Figure(go.Heatmap(
        z=z, x=eixo[:-1], y=eixo[1:], zmin=-1, zmax=1, xgap=2, ygap=2, text=txt, texttemplate="%{text}",
        colorscale=[[0, BROWN], [.5, "#FBF8EE"], [1, "#11806A"]], textfont=dict(size=12), hoverongaps=False,
        hovertemplate="%{y}<br>× %{x}<br>ρ = %{text}<extra></extra>",
        colorbar=dict(thickness=10, len=.7, outlinewidth=0, tickvals=[-1, -.5, 0, .5, 1], y=.35,
                      ticktext=["−1 relação negativa", "−0,5", "0 sem relação", "0,5", "1 relação positiva"])))
    fig.update_layout(height=height or max(360, 50 * (n - 1) + 150), margin=dict(l=0, r=0, t=10, b=0),
                      plot_bgcolor="rgba(0,0,0,0)")
    fig.update_xaxes(side="bottom", tickangle=-40, showgrid=False, zeroline=False, tickfont=dict(color=TEXT, size=12))
    fig.update_yaxes(autorange="reversed", showgrid=False, zeroline=False, tickfont=dict(color=TEXT, size=12))
    return fig


def group_profile(df: pd.DataFrame, grupo: str, height: int | None = None) -> go.Figure:
    """Perfil de um grupo de municípios frente aos demais: um indicador por linha, com a mediana do grupo (verde-escuro)
    e a dos demais (verde-claro). df: rotulo, va, vb (valores), ta, tb (textos), sentido (1, −1 ou 0), hover_a, hover_b.
    Cada linha está na escala do seu indicador (a maior das duas barras ocupa a largura toda), e a leitura da diferença
    fica à direita."""
    escala = np.maximum(df[["va", "vb"]].abs().max(axis=1), 1e-12)
    xa, xb = df.va / escala, df.vb / escala
    claro = "#9FCBB4"
    fig = go.Figure()
    for nome, x, t, cor, hov in ((grupo, xa, df.ta, INK, df.hover_a), ("Demais municípios", xb, df.tb, claro, df.hover_b)):
        fig.add_trace(go.Bar(
            y=df.rotulo, x=x, orientation="h", name=nome, marker=dict(color=cor), text=t, textposition="outside",
            textfont=dict(size=11, color=TEXT), cliponaxis=False, customdata=hov,
            hovertemplate=f"<b>%{{y}}</b><br>{nome}: %{{customdata}}<extra></extra>"))
    leitura = {1: ("▲ maior no grupo", INK), -1: ("▼ menor no grupo", INK), 0: ("sem diferença consistente", MUTED)}
    for rot, s in zip(df.rotulo, df.sentido):
        t, cor = leitura[s]
        fig.add_annotation(x=1.0, xref="paper", xanchor="left", xshift=12, y=rot, yref="y", text=t, showarrow=False,
                           font=dict(size=11, color=cor), align="left")
    lo = float(min(0, xa.min(), xb.min()))
    # Sem vão adicional entre categorias: o mesmo intervalo separa todas as barras.
    fig.update_layout(barmode="group", bargap=0, bargroupgap=.28, height=height or max(280, 52 * len(df) + 90),
                      margin=dict(l=0, r=170, t=10, b=0), legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0))
    fig.update_xaxes(visible=False, range=[lo - .05 if lo < 0 else 0, 1.32])
    fig.update_yaxes(autorange="reversed", showgrid=False, tickfont=dict(color=TEXT, size=12))
    if lo < 0:
        fig.add_vline(x=0, line=dict(color=MUTED, width=1))
    return fig


# --------------------------------------------------------------------------- #
# séries temporais
# --------------------------------------------------------------------------- #
def transform(sr: pd.DataFrame, mode: str, ind: Indicator | None = None, ref: pd.Series | None = None) -> pd.DataFrame:
    """mode: 'valor' | 'indice' (base 100 no 1º ano com valor diferente de zero) | 'var' (% a.a. entre pontos
    disponíveis; trechos que partem de zero ficam sem valor) | 'rel' (valor do território ÷ valor da referência no mesmo
    ano × 100; `ref` é a série da referência, indexada por ano: com o Brasil, 100 = igual ao Brasil)."""
    out = []
    for tid, g in sr.groupby("tid", sort=False):
        g = g.dropna(subset=["valor"]).sort_values("ano").copy()
        if g.empty:
            continue
        if mode == "indice":
            g = g[(g.valor != 0).cummax()]  # índice a partir do 1º valor não nulo
            if g.empty:
                continue
            g["y"] = g.valor / g.valor.iloc[0] * 100
        elif mode == "var":
            dy = g.ano.diff()
            g["dy"] = dy  # anos desde o ponto anterior: > 1 quando há lacuna (o valor é a média por ano do intervalo)
            if ind is not None and ind.delta != "pct":  # proporções e índices: diferença por ano (p.p. ou pontos)
                g["y"] = (g.valor - g.valor.shift()) * ind.scale / dy
            else:
                g["y"] = ((g.valor / g.valor.shift()) ** (1 / dy) - 1) * 100
            g = g[np.isfinite(g.y)]
        elif mode == "rel":
            if ref is None:
                continue
            base = g.ano.map(ref)
            g = g.assign(base=base)
            g = g[g.base.notna() & (g.base > 0)]  # só os anos em que a referência tem valor
            if g.empty:
                continue
            g["y"] = g.valor / g.base * 100
        else:
            g["y"] = g.valor
        out.append(g)
    return pd.concat(out) if out else pd.DataFrame(columns=list(sr.columns) + ["y"])


def _ralear(rot: list[str], n_series: int) -> list[str]:
    """Escolhe quais rótulos de uma série ficam visíveis: todos; só o primeiro e o último com 3 séries ou mais; de dois
    em dois (terminando no último) com mais de 14 pontos."""
    n_pt = len(rot)
    if n_series > 2:
        return [r if i in (0, n_pt - 1) else "" for i, r in enumerate(rot)]
    if n_pt > 14:
        manter = set(range(0, n_pt, 2)) | {n_pt - 1}
        if (n_pt - 1) % 2:
            manter.discard(n_pt - 2)
        return [r if i in manter else "" for i, r in enumerate(rot)]
    return rot


def _clarear(cor: str, f: float) -> str:
    """Mistura a cor (#RRGGBB) com branco na fração f: o mesmo matiz, em tom mais claro."""
    c = cor.lstrip("#")
    if len(c) != 6:
        return cor
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    return "#{:02X}{:02X}{:02X}".format(*(round(v + (255 - v) * f) for v in (r, g, b)))


def lines(sr: pd.DataFrame, ind: Indicator, mode: str = "valor", log: bool = False, height: int = 430,
          cores: dict[str, str] | None = None, tracejado: tuple = (), grossas: tuple = (),
          rotulos: bool = False, ref: pd.Series | None = None) -> go.Figure:
    """Séries por território. cores: cor por nome de série (substitui a automática); tracejado e grossas: nomes de
    séries desenhadas com linha tracejada ou mais grossa (para diferenciar séries de cores parecidas).
    rotulos: escreve o valor em todos os pontos; com 3 séries ou mais, só no primeiro e no último de cada uma; com mais
    de 14 anos, de dois em dois. Os rótulos de séries vizinhas ficam um acima e outro abaixo da linha.
    ref: série do Brasil por ano, para o modo 'rel' (em relação ao Brasil; nos indicadores somáveis é a participação, em %)."""
    t = transform(sr, mode, ind, ref)
    fig = go.Figure()
    if t.empty:
        return fig
    un = "% a.a." if ind.delta == "pct" else f"{ind.delta_unit} ao ano"
    cmap = _colors(list(t.drop_duplicates("label")[["label", "nivel"]].itertuples(index=False, name=None)))
    cmap.update({k: v for k, v in (cores or {}).items() if k in cmap})
    # ano de outra fonte no meio da série (ex.: Censo 2022 entre estimativas): o ponto sai da linha e é desenhado à
    # parte, em tom mais claro e com outro marcador; a linha atravessa o ano pontilhada, como um ano sem dado
    fonte = ind.year_source if mode != "var" else ()
    avulsos = t[t.ano == fonte[0]] if fonte else t.iloc[:0]
    if fonte:
        t = t[t.ano != fonte[0]]
    # só 2 anos com dado: o eixo mostra apenas eles e a linha é contínua (nada pontilhado sugerindo anos intermediários)
    dois_anos = mode != "var" and t.ano.nunique() == 2 and avulsos.empty
    for lab, g in t.groupby("label", sort=False):
        if mode == "var":
            extra_b = {}
            if rotulos:
                # "*": depois de anos sem dado, a variação é a média por ano desde o último ano com dado
                rot_b = _ralear([ind.fmt_diff(v) + ("*" if d > 1 else "") for v, d in zip(g.y, g.dy)],
                                len(t.label.unique()))
                extra_b = dict(text=rot_b, textposition="outside", cliponaxis=False,
                               textfont=dict(size=10, color=cmap[lab]))
            fig.add_trace(go.Bar(x=g.ano, y=g.y, name=lab, marker_color=cmap[lab], opacity=.9,
                                 hovertemplate=f"{lab}<br>%{{x}}: <b>%{{y:.{ind.diff_decimals}f}} {un}</b>"
                                               "<extra></extra>", **extra_b))
            continue
        sufixo_y = {"indice": " (base 100)", "rel": "% do Brasil" if ind.additive else " (Brasil = 100)"}.get(mode, "")
        txt_y = lambda v: fmt.num(v, 1) + ("%" if mode == "rel" and ind.additive else "")  # noqa: E731
        hv = g.valor.map(ind.fmt) if mode == "valor" else g.y.map(lambda v: fmt.num(v, 1)) + sufixo_y
        extra = {}
        if rotulos:
            rot = (g.valor.map(ind.fmt) if mode == "valor" else g.y.map(txt_y)).tolist()
            n_pt = len(rot)
            rot = _ralear(rot, len(t.label.unique()))
            i_serie = list(dict.fromkeys(t.label)).index(lab)
            extra = dict(text=rot, textposition="top center" if i_serie % 2 == 0 else "bottom center",
                         textfont=dict(size=10 if n_pt > 8 else 11, color=cmap[lab]), cliponaxis=False)
        # anos sem dado no meio da série: a linha principal é cortada ali e o trecho é refeito pontilhado e mais
        # claro, para ninguém achar que há um ponto faltando por erro
        xs, ys, cds, lacunas = [], [], [], []
        ts = extra.get("text")
        tx = []
        anos_g, y_g, hv_g = g.ano.tolist(), g.y.tolist(), list(hv)
        for i, (a, yv) in enumerate(zip(anos_g, y_g)):
            if i and a - anos_g[i - 1] > 1 and not dois_anos:
                lacunas.append((anos_g[i - 1], y_g[i - 1], a, yv))
                xs.append(anos_g[i - 1] + 1), ys.append(None), cds.append(""), tx.append("")
            xs.append(a), ys.append(yv), cds.append(hv_g[i]), tx.append(ts[i] if ts is not None else "")
        if ts is not None:
            extra["text"] = tx
        largura = 3.6 if lab in grossas else 2.6
        fig.add_trace(go.Scatter(
            x=xs, y=ys, name=lab, mode="lines+markers+text" if rotulos else "lines+markers", connectgaps=False,
            line=dict(color=cmap[lab], width=largura, dash="dash" if lab in tracejado else "solid"),
            marker=dict(size=7, line=dict(width=1, color=SURFACE)), legendgroup=lab,
            customdata=cds, hovertemplate=f"{lab}<br>%{{x}}: <b>%{{customdata}}</b><extra></extra>", **extra))
        for a0, y0, a1, y1 in lacunas:
            fig.add_trace(go.Scatter(
                x=[a0, a1], y=[y0, y1], mode="lines", showlegend=False, legendgroup=lab, hoverinfo="skip",
                line=dict(color=cmap[lab], width=max(largura - 1, 1.6), dash="dot"), opacity=.55))
    for n, (lab, g) in enumerate(avulsos.groupby("label", sort=False)):
        hv = g.valor.map(ind.fmt) if mode == "valor" else g.y.map(lambda v: fmt.num(v, 1))
        tom = _clarear(cmap.get(lab, ACCENT), .45)
        fig.add_trace(go.Scatter(
            x=g.ano, y=g.y, mode="markers+text" if rotulos else "markers", name=f"{fonte[1]} (outra fonte)",
            legendgroup="outra_fonte", showlegend=n == 0,
            marker=dict(symbol="diamond", size=11, color=tom, line=dict(width=1.5, color=cmap.get(lab, ACCENT))),
            text=list(hv) if rotulos else None, textposition="bottom center", cliponaxis=False,
            textfont=dict(size=10, color=cmap.get(lab, ACCENT)),
            customdata=list(hv), hovertemplate=f"{lab} · {fonte[1]}<br>%{{x}}: <b>%{{customdata}}</b><extra></extra>"))
    if not avulsos.empty:
        t = pd.concat([t, avulsos])  # o eixo de valores cobre também o ponto à parte
    fig.update_layout(height=height, hovermode="x unified" if mode != "var" else "closest",
                      barmode="group", legend=dict(orientation="h", y=-0.15, title_text="Território:"),
                      yaxis_title={"valor": ind.unit, "indice": "Índice (base 100)",
                                   "rel": "Participação no total do Brasil (%)" if ind.additive else "Em relação ao Brasil (Brasil = 100)",
                                   "var": f"Variação ({un})"}[mode])
    if dois_anos:
        a0, a1 = (int(x) for x in sorted(t.ano.unique()))
        folga = (a1 - a0) * .06
        fig.update_xaxes(tickmode="array", tickvals=[a0, a1], tickformat="d", range=[a0 - folga, a1 + folga])
    else:
        fig.update_xaxes(dtick=1, tickformat="d")
    if mode == "valor":
        value_axis(fig, ind, t.y.min(), t.y.max(), "y", log and t.y.min() > 0)
    elif mode == "indice" or (mode == "rel" and not ind.additive):
        fig.add_hline(y=100, line=dict(color="rgba(31,46,40,.35)", dash="dot"))
        fig.update_yaxes(ticksuffix="")
    elif mode == "rel":  # participação no Brasil, em %
        fig.update_yaxes(ticksuffix="%")
    else:
        fig.update_yaxes(ticksuffix="%" if ind.delta == "pct" else "")
        fig.add_hline(y=0, line=dict(color="rgba(31,46,40,.35)"))
    return fig


def growth_heatmap(sr: pd.DataFrame, ind: Indicator, height: int | None = None) -> go.Figure:
    """Variação a cada ano por território, na medida do indicador (% ou p.p./pontos por ano). Com polaridade, a cor
    indica a situação (verde = melhora, vermelho = piora); sem polaridade, só a direção (azul = cresceu, marrom = caiu)."""
    t = transform(sr, "var", ind)
    if t.empty:
        return go.Figure()
    p = t.pivot_table(index="label", columns="ano", values="y", sort=False)
    gap = t.pivot_table(index="label", columns="ano", values="dy", sort=False).reindex_like(p)
    lim = float(np.nanpercentile(np.abs(p.values), 95)) or 1
    if ind.polarity:
        lo, hi = (MELHOR, PIOR) if ind.polarity < 0 else (PIOR, MELHOR)
    else:
        lo, hi = BROWN, BLUE
    un = "% a.a." if ind.delta == "pct" else f"{ind.delta_unit} a.a."
    casas = ind.diff_decimals
    # "*": depois de anos sem dado, o valor é a média por ano desde o último ano com dado
    texto = [[("" if np.isnan(v) else fmt.num(v, casas) + ("*" if d > 1 else "")) for v, d in zip(lv, ld)]
             for lv, ld in zip(p.values, gap.values)]
    nota = [[(f"média por ano desde {int(a - d)}" if d > 1 else "") for a, d in zip(p.columns, ld)] for ld in gap.values]
    fig = go.Figure(go.Heatmap(
        # anos como categorias: cada ano com dado é uma coluna da mesma largura, sem esticar sobre as lacunas
        z=p.values, x=[str(int(a)) for a in p.columns], y=p.index, zmin=-lim, zmax=lim,
        colorscale=[[0, lo], [.5, "#FBF8EE"], [1, hi]],
        text=texto, texttemplate="%{text}", customdata=nota,
        textfont=dict(size=10), hovertemplate="%{y}<br>%{x}: <b>%{z:." + str(casas) + "f} " + un + "</b> %{customdata}"
                                              "<extra></extra>",
        colorbar=dict(ticksuffix="%" if ind.delta == "pct" else "", thickness=10, len=0.8, outlinewidth=0,
                      title=dict(text=un, side="right"))))
    fig.update_layout(height=height or max(220, 38 * len(p) + 70), margin=dict(l=0, r=0, t=6, b=6))
    fig.update_xaxes(type="category", side="top")
    fig.update_yaxes(autorange="reversed")
    return fig


def sparkline(years, values, ind: Indicator, color: str = ACCENT) -> go.Figure:
    """Tendência de uma série; o eixo acompanha o intervalo dos valores (não parte do zero), para a
    variação aparecer mesmo em séries que mudam pouco em relação ao nível."""
    lo, hi = float(np.nanmin(values)), float(np.nanmax(values))
    span = max(hi - lo, .02 * max(abs(hi), abs(lo)))  # variação abaixo de 2% do valor não é esticada na altura toda
    mid = (hi + lo) / 2
    lo, hi = mid - span / 2, mid + span / 2
    pad = span * .15 or 1
    fig = go.Figure(go.Scatter(
        x=years, y=values, mode="lines+markers", connectgaps=True, line=dict(color=color, width=2.2),
        marker=dict(size=4), fill="tozeroy", fillcolor="rgba(4,65,60,0.08)",
        text=[ind.fmt(v) for v in values], hovertemplate="%{x}: <b>%{text}</b><extra></extra>"))
    yrs = [int(y) for y in years]
    fig.update_layout(height=104, margin=dict(l=0, r=0, t=2, b=16), showlegend=False)
    for x, anchor, y in ((0, "left", yrs[0]), (1, "right", yrs[-1])):
        fig.add_annotation(x=x, y=0, xref="paper", yref="paper", yshift=-9, text=str(y), showarrow=False,
                           xanchor=anchor, font=dict(size=10, color=MUTED))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False, rangemode="normal", range=[lo - pad, hi + pad])
    return fig


def percentile_bar(pct: float, label: str = "") -> go.Figure:
    fig = go.Figure(go.Bar(x=[pct], y=[label], orientation="h", marker=dict(color=ACCENT, cornerradius=6),
                           text=[f"{fmt.num(pct, 0)}º percentil"], textposition="inside", insidetextanchor="start",
                           hoverinfo="skip"))
    fig.add_vline(x=50, line=dict(color="rgba(31,46,40,.4)", dash="dot"))
    fig.update_layout(height=60, margin=dict(l=0, r=0, t=0, b=0), showlegend=False)
    fig.update_xaxes(range=[0, 100], visible=False)
    fig.update_yaxes(visible=False)
    return fig
