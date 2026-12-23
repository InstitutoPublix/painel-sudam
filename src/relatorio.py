"""Relatório do território em PDF (A4 retrato), montado na aba Relatório do painel.

A pessoa escolhe o território, com quem comparar, quais indicadores e quais partes entram (`Opcoes`). O relatório
traz capa com sumário, resumo, um capítulo por eixo temático com uma ficha por indicador (valor, texto de leitura,
gráfico da evolução e gráfico de comparação), mapas dos municípios (estados) e as fontes.

Os números vêm de src/perfil.py, os mesmos da aba Perfil do Território. O PDF é montado com reportlab (só Python,
sem programas extras no servidor): gráficos e mapas são desenhados em vetor.

Uso:  relatorio.gerar(D, relatorio.Opcoes(tid="Estado:15", comparar=("Estado:13",)))  →  bytes do PDF
"""
from __future__ import annotations

import datetime as dt
import io
import json
import math
import re
from dataclasses import dataclass, replace
from functools import lru_cache
from xml.sax.saxutils import escape

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable, Frame, KeepTogether, NextPageTemplate,
                                PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle)

from . import data, fmt, mosaico, perfil, theme
from .data import ASSETS, PARTE_AL

W, H = A4
MX = 36                 # margem lateral
LARG = W - 2 * MX       # largura útil
TOPO, RODAPE = 70, 44   # alturas reservadas ao cabeçalho e ao rodapé das páginas internas

# indicadores dos números-chave do resumo (os que existirem para o território)
# (uma tupla = alternativas em ordem de preferência: entra a primeira com dado para o território. IDHM: o Radar, da
# PNAD Contínua, é mais recente, mas só existe para Brasil e estados; nos municípios entra o do Censo)
CHAVE = ["IND-001", "IND-013", "IND-002", "IND-003", "IND-069", ("IND-007-radar", "IND-007")]
CHAVE_IDS = {k for c in CHAVE for k in (c if isinstance(c, tuple) else (c,))}
# indicadores dos mapas dos municípios (relatório de estado)
# mapas dos municípios no fim de cada eixo (relatório de estado), pelo número do eixo: os indicadores que o Diagnóstico
# Quantitativo da Amazônia Legal (Produto 1) mapeia por município em cada dimensão, só taxas e médias (o mapa de um
# total mostra sobretudo o tamanho do município). Entram os dois primeiros da lista com dado para pelo menos
# MAPA_COBERTURA dos municípios do estado; os seguintes são reservas
MAPAS_EIXO = {
    1: ["IND-009", "IND-003", "IND-002", "IND-010"],          # crescimento, urbanização; densidade, dependência
    2: ["IND-193", "IND-103", "IND-018"],                      # adm. pública na massa salarial, Bolsa Família
    3: ["IND-024", "IND-026", "IND-110-ef"],                   # IDEB ensino médio, distorção idade-série
    4: ["IND-148", "IND-147", "IND-048", "IND-146"],          # déficit de altura, médicos; internações, IPS
    5: ["IND-119", "IND-051", "IND-184-qq"],                   # água, conectividade; cobertura móvel
    6: ["IND-063", "IND-056", "IND-123"],                      # vegetação natural, emissões; adesão ao PRA
    7: ["IND-069", "IND-073"],                                 # PIB per capita, adm. pública no valor adicionado
    8: ["IND-188", "IND-093", "IND-099"],                      # receita tributária, dependência da União
    9: ["IND-190", "IND-191"],                                 # mortes violentas, autos de infração do IBAMA
}
MAPA_COBERTURA = .8
# partes do relatório que a pessoa liga e desliga na aba Relatório: chave → (rótulo, ligada por padrão)
SECOES = {
    "resumo": ("Resumo: números-chave e balanço dos indicadores por dimensão", True),
    "destaques": ("Pontos fortes e pontos de atenção (no resumo e em cada dimensão)", True),
    "como_ler": ("Quadro \"Como ler este relatório\"", True),
    "texto": ("Texto de leitura de cada indicador", True),
    "evolucao": ("Gráfico da evolução de cada indicador", True),
    "comparacao": ("Gráfico de comparação de cada indicador", True),
    "tabela": ("Tabela-resumo no início de cada dimensão", False),
    "mapas": ("Mapas dos municípios no fim de cada dimensão (relatório de estado)", True),
    "fontes": ("Fontes dos indicadores", True),
}
ANOS_DESTAQUE = 5  # pontos fortes e de atenção só com dado dos últimos 5 anos (fora: séries encerradas, Censo 2010)
FICHA = ("texto", "evolucao", "comparacao")  # o que compõe a ficha de cada indicador
REFS = ("acima", "al", "brasil")  # nível acima do território (região ou estado), Amazônia Legal, Brasil


@dataclass(frozen=True)
class Opcoes:
    tid: str                                  # território do relatório (ex.: 'Estado:15', 'Município:1504208')
    parte: bool = False                       # estado só em parte na Amazônia Legal: usa a parcela na região
    comparar: tuple[str, ...] = ()            # um território do mesmo tipo, escolhido livremente (só o 1º vale)
    refs: tuple[str, ...] = REFS              # referências mostradas (ver REFS)
    inds: tuple[str, ...] | None = None       # indicadores (None: todos com dado para o território)
    secoes: tuple[str, ...] = tuple(k for k, (_, ligada) in SECOES.items() if ligada)


# cores das linhas e barras: o território, os comparados e as referências
PALETA_COMP = ["#EE7D22", "#0968B1", "#8A5CF5", "#9A6A4C"]
COR_REF = {"acima": "#D49A12", "al": "#16A3A0", "brasil": "#8E9A93"}

# cor de cada eixo, pelo número (a de assets/indicators.json, quando houver; senão a da paleta)
CORES_EIXO = ["#F9C80E", "#F58220", "#18A86B", "#19A7A5", "#1687D9", "#0D5B8F", "#8A5CF5", "#5C6770", "#C8462B"]


# preposição antes do nome de cada estado ("do Pará", "de Rondônia", "da Bahia")
PREP_UF = {"AC": "do", "AL": "de", "AP": "do", "AM": "do", "BA": "da", "CE": "do", "DF": "do", "ES": "do", "GO": "de",
           "MA": "do", "MT": "de", "MS": "de", "MG": "de", "PA": "do", "PB": "da", "PR": "do", "PE": "de", "PI": "do",
           "RJ": "do", "RN": "do", "RS": "do", "RO": "de", "RR": "de", "SC": "de", "SP": "de", "SE": "de", "TO": "do"}
ARTIGO = {"Amazônia Legal": "a", "Brasil": "o"}


def com_artigo(nome: str) -> str:
    """'a Amazônia Legal', 'o Brasil', 'a Região Norte'; os demais nomes ficam como estão."""
    art = ARTIGO.get(nome) or ("a" if nome.startswith("Região ") else "")
    return f"{art} {nome}" if art else nome


def de(nome: str, uf: str | None = None) -> str:
    """'da Amazônia Legal', 'do Brasil', 'do Pará' (com a UF), 'de Marabá'."""
    if uf:
        return f"{PREP_UF.get(uf, 'de')} {nome}"
    art = ARTIGO.get(nome) or ("a" if nome.startswith("Região ") else "")
    return {"a": "da", "o": "do"}.get(art, "de") + " " + nome


def com_artigo_uf(nome: str, uf: str | None) -> str:
    """Nome de estado com artigo ("o Pará", "a Bahia"); estados sem artigo e municípios ficam como estão."""
    art = {"do": "o", "da": "a"}.get(PREP_UF.get(uf, "de")) if uf else None
    return f"{art} {nome}" if art else nome


def _extenso(n: int, feminino: bool = False) -> str:
    """'um' a 'dez' por extenso (contagens de dimensões no texto); acima disso, o algarismo."""
    if feminino and n in (1, 2):
        return {1: "uma", 2: "duas"}[n]
    return ("zero um dois três quatro cinco seis sete oito nove dez".split()[n] if 0 <= n <= 10 else str(n))


def lista(nomes) -> str:
    nomes = list(nomes)
    return nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1]


def C(h: str):
    return colors.HexColor(h)


def _clarear(cor: str, f: float) -> str:
    """Mistura a cor (#RRGGBB) com branco na fração f: o mesmo matiz, em tom mais claro (como em charts._clarear)."""
    c = cor.lstrip("#")
    if len(c) != 6:
        return cor
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    return "#{:02X}{:02X}{:02X}".format(*(round(v + (255 - v) * f) for v in (r, g, b)))


def _losango(c, x: float, y: float, r: float, cor: str):
    """Losango do ano de outra fonte (ex.: Censo 2022): miolo em tom mais claro e borda na cor da série."""
    c.setDash()
    c.setFillColor(C(_clarear(cor, .45)))
    c.setStrokeColor(C(cor))
    c.setLineWidth(.8)
    pth = c.beginPath()
    pth.moveTo(x, y + r)
    pth.lineTo(x + r, y)
    pth.lineTo(x, y - r)
    pth.lineTo(x - r, y)
    pth.close()
    c.drawPath(pth, stroke=1, fill=1)


INK, TEXT, MUTED = C(theme.INK), C(theme.TEXT), C(theme.MUTED)
CREME, CARTAO, BEGE = C(theme.BG), C(theme.CARD), C(theme.NAV)
MELHOR, PIOR = C(theme.MELHOR), C(theme.PIOR)
LINHA = C("#D9D3BC")
SEQ = [C(c) for c in theme.SEQ]


# --------------------------------------------------------------------------- #
# fontes e estilos
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=1)
def _fontes() -> bool:
    for nome, arq in (("Mont", "Regular"), ("Mont-SB", "SemiBold"), ("Mont-B", "Bold"), ("Mont-XB", "ExtraBold")):
        pdfmetrics.registerFont(TTFont(nome, str(ASSETS / "fonts" / f"Montserrat-{arq}.ttf")))
    pdfmetrics.registerFontFamily("Mont", normal="Mont", bold="Mont-B", italic="Mont", boldItalic="Mont-B")
    return True


def _estilo(nome, fonte="Mont", tam=8.5, cor=TEXT, ent=None, **kw) -> ParagraphStyle:
    return ParagraphStyle(nome, fontName=fonte, fontSize=tam, leading=ent or tam * 1.35, textColor=cor, **kw)


ST = {
    "h1": _estilo("h1", "Mont-XB", 19, INK, 23, spaceAfter=4),
    "h2": _estilo("h2", "Mont-B", 11.5, INK, 15, spaceBefore=8, spaceAfter=4),
    "p": _estilo("p", tam=8.5, ent=12.5, spaceAfter=4),
    "pm": _estilo("pm", tam=7.4, cor=MUTED, ent=10),
    "cel": _estilo("cel", tam=6.9, ent=8.6),
    "celb": _estilo("celb", "Mont-SB", 6.9, TEXT, 8.6),
    "celm": _estilo("celm", tam=5.9, cor=MUTED, ent=7.2),
    "celr": _estilo("celr", tam=6.9, ent=8.6, alignment=TA_RIGHT),
    "celc": _estilo("celc", tam=6.9, ent=8.6, alignment=TA_CENTER),
    "cab": _estilo("cab", "Mont-B", 6.1, colors.white, 7.4),
    "cabr": _estilo("cabr", "Mont-B", 6.1, colors.white, 7.4, alignment=TA_RIGHT),
    "kl": _estilo("kl", "Mont-B", 6.3, MUTED, 8),
    "fn": _estilo("fn", "Mont-B", 10, INK, 12.5),
    "fu": _estilo("fu", tam=6.8, cor=MUTED, ent=8.6),
    "fv": _estilo("fv", "Mont-XB", 15, INK, 18, alignment=TA_RIGHT),
    "ft": _estilo("ft", tam=7.8, ent=10.8, spaceBefore=2),
    "fg": _estilo("fg", "Mont-B", 6.4, MUTED, 8),
    "kv": _estilo("kv", "Mont-XB", 15, TEXT, 18),
    "ks": _estilo("ks", tam=6.6, cor=MUTED, ent=8.4),
}


def _p(txt: str, st: str = "p") -> Paragraph:
    return Paragraph(txt, ST[st])


def _e(t) -> str:
    return escape(str(t))


# --------------------------------------------------------------------------- #
# desenhos (minigráfico, barra do placar, mapa)
# --------------------------------------------------------------------------- #
def _anual(anos) -> bool:
    """Série anual: o passo mais comum (a mediana) entre os anos com dado é de 1 ano."""
    anos = sorted({int(a) for a in anos})
    return len(anos) > 1 and sorted(b - a for a, b in zip(anos, anos[1:]))[(len(anos) - 2) // 2] == 1


def _trechos(serie: list[tuple[int, float]], anual: bool, quebra: int | None):
    """Divide a série (ano, valor), em ordem e sem vazios, em trechos contínuos e lacunas. Série anual com anos faltando
    (ex.: sem estimativa em 2022–2023): a linha é cortada ali e a lacuna vira um trecho pontilhado, como no painel.
    Mudança de método entre anos seguidos: só o corte, sem rótulo; o texto do indicador explica a mudança."""
    trechos, pontilhados = [], []
    for a, v in serie:
        if trechos:
            a0, v0 = trechos[-1][-1]
            lacuna = anual and a - a0 > 1
            if lacuna:
                pontilhados.append((a0, v0, a, v))
            if lacuna or (quebra is not None and a0 < quebra <= a):
                trechos.append([(a, v)])
            else:
                trechos[-1].append((a, v))
        else:
            trechos.append([(a, v)])
    return trechos, pontilhados


def _desenha_serie(c, trechos, pontilhados, px, py, cor: str, larg: float, tracejada: bool = False,
                   ponto: float = 1.3, pontilhado: tuple = (.1, 2.2)):
    """Desenha os trechos de `_trechos`: lacunas pontilhadas e mais claras por baixo, trechos na cor da série (ponto
    solto quando o trecho tem um ano só)."""
    c.setStrokeColor(C(_clarear(cor, .45)))
    c.setLineWidth(max(larg - .4, .7))
    c.setLineCap(1)  # pontas redondas: o tracejado curtíssimo vira pontos
    c.setDash(list(pontilhado))
    for a0, v0, a1, v1 in pontilhados:
        c.line(px(a0), py(v0), px(a1), py(v1))
    c.setLineCap(0)
    c.setStrokeColor(C(cor))
    c.setFillColor(C(cor))
    c.setLineWidth(larg)
    c.setDash(*([2.2, 1.6] if tracejada else []))
    for tr in trechos:
        if len(tr) > 1:
            pth = c.beginPath()
            pth.moveTo(px(tr[0][0]), py(tr[0][1]))
            for a, v in tr[1:]:
                pth.lineTo(px(a), py(v))
            c.drawPath(pth, stroke=1, fill=0)
        else:
            c.circle(px(tr[0][0]), py(tr[0][1]), ponto, stroke=0, fill=1)
    c.setDash()


class Minigrafico(Flowable):
    """Linha da evolução do território, com o último ponto marcado: a mesma série do gráfico da ficha, em miniatura
    (sem o ano de outra fonte, com as lacunas pontilhadas e o corte na mudança de método)."""

    def __init__(self, pts: list[tuple[int, float]], w=36, h=14, cor: str = theme.INK, quebra: int | None = None):
        super().__init__()
        self.pts, self.w, self.h, self.cor, self.quebra = sorted(pts), w, h, cor, quebra

    def wrap(self, *_):
        return self.w, self.h

    def draw(self):
        if len(self.pts) < 2:
            return
        xs, ys = [float(a) for a, _ in self.pts], [float(v) for _, v in self.pts]
        x0, x1, lo, hi = min(xs), max(xs), min(ys), max(ys)
        span = max(hi - lo, .02 * max(abs(hi), abs(lo)), 1e-12)  # variação mínima não estica na altura toda
        mid = (hi + lo) / 2
        px = lambda x: (x - x0) / ((x1 - x0) or 1) * (self.w - 3) + 1.5  # noqa: E731
        py = lambda y: ((y - mid) / span + .5) * (self.h - 4) + 2  # noqa: E731
        c = self.canv
        c.setLineJoin(1)
        _desenha_serie(c, *_trechos(self.pts, _anual(xs), self.quebra), px, py, self.cor, .9, ponto=.9,
                       pontilhado=(.1, 1.6))
        c.circle(px(xs[-1]), py(ys[-1]), 1.4, stroke=0, fill=1)


class BarraPlacar(Flowable):
    """Barra empilhada: quantos indicadores estão melhor (verde), pior (vermelho) ou sem juízo (bege)."""

    def __init__(self, melhor, pior, neutro, w=110, h=7):
        super().__init__()
        self.v, self.w, self.h = (melhor, pior, neutro), w, h

    def wrap(self, *_):
        return self.w, self.h

    def draw(self):
        tot = sum(self.v) or 1
        x = 0
        for n, cor in zip(self.v, (MELHOR, PIOR, BEGE)):
            if n:
                self.canv.setFillColor(cor)
                self.canv.rect(x, 0, n / tot * self.w, self.h, stroke=0, fill=1)
                x += n / tot * self.w


class Marca(Flowable):
    """Marcador invisível: registra em que página começa uma seção (para o sumário da capa)."""

    def __init__(self, secao: str):
        super().__init__()
        self.secao = secao

    def wrap(self, *_):
        return 0, 0

    def draw(self):
        pass


class Amostra(Flowable):
    """Quadrado de cor da legenda dos mapas."""

    def __init__(self, cor, lado=8):
        super().__init__()
        self.cor, self.lado = cor, lado

    def wrap(self, *_):
        return self.lado, self.lado

    def draw(self):
        self.canv.setFillColor(self.cor)
        self.canv.rect(0, 0, self.lado, self.lado, stroke=0, fill=1)


def _pct(v, *a) -> str:
    return fmt.pct(v, *a).replace("-", "−")


def _fv(ik, v) -> str:
    """Valor formatado como no painel, com o sinal de menos tipográfico (−2,1%, não -2,1%). Um valor que não é zero
    nunca aparece como zero: ganha casas decimais até o primeiro algarismo significativo (IPA 0,004, não 0,00)."""
    txt = ik.fmt(v)
    if not fmt.isna(v) and v != 0 and not re.search(r"[1-9]", txt):
        for casas in range(ik.decimals + 1, 7):
            txt = replace(ik, decimals=casas).fmt(v)
            if re.search(r"[1-9]", txt):
                break
    return re.sub(r"(^|\s|\$)-(?=\d)", "\\1−", txt)


UNIDADE_CHAVE = ("km²", "hab/km²")  # unidades curtas que vão junto do número nos cartões (o resto já se lê no rótulo)


def _valor_chave(ik, v) -> str:
    """Valor dos cartões de números-chave, por extenso e com a unidade curta: "1,25 milhão km²", "8,7 milhões",
    "7,0 hab/km²" (o "mi" do painel pode ser lido como milhas, e o número sem unidade fica solto)."""
    if ik.kind == "numero" and abs(v) >= 1e6:
        m = v / 1e6
        num = fmt.num(m, 2 if abs(m) < 10 else 1)
        txt = f"{num} {'milhão' if num.startswith('1,') and abs(m) < 2 else 'milhões'}"
    else:
        txt = _fv(ik, v)
    un = ik.unit if ik.unit in UNIDADE_CHAVE else ""
    return _e(txt) + (f'<font size="9"> {_e(un)}</font>' if un else "")


def _ticks(lo: float, hi: float, n: int = 4, inteiro: bool = False) -> list[float]:
    """Marcas 'redondas' do eixo de valores (1, 2, 2,5 ou 5 × potência de 10) cobrindo de lo a hi. inteiro: o
    indicador é uma contagem exibida sem casas decimais, então o passo é de pelo menos 1 (sem "1, 2, 2, 2, 3")."""
    if hi == lo:
        d = abs(hi) * .1 or 1
        lo, hi = (0, hi + d) if lo >= 0 else (lo - d, hi + d)  # série constante e não negativa: o eixo parte do zero
    bruto = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(bruto))
    passo = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= bruto * .999)
    if inteiro:
        passo = max(1, round(passo)) if passo >= 1 else 1
    v, fim, out = math.floor(lo / passo) * passo, math.ceil(hi / passo) * passo, []
    while v <= fim + passo * 1e-6:
        out.append(round(v, 10) + 0.0)  # + 0.0: sem "−0"
        v += passo
    return out


def _corta(texto: str, fonte: str, tam: float, largura: float) -> str:
    while pdfmetrics.stringWidth(texto, fonte, tam) > largura and len(texto) > 4:
        texto = texto[:-2].rstrip() + "…"
    return texto


class GraficoEvolucao(Flowable):
    """Linhas ano a ano: o território (linha grossa), os comparados e as referências (Brasil tracejado). Como no
    painel, os anos sem dado no meio de uma série anual viram um trecho pontilhado e mais claro, e o ano de outra
    fonte (`avulso` de cada linha, ex.: Censo 2022) é um losango à parte, fora da linha."""

    def __init__(self, linhas: list[dict], ik, w: float, h: float, quebra: int | None = None):
        super().__init__()
        self.linhas, self.ik, self.w, self.h = linhas, ik, w, h
        self.quebra = quebra  # ano em que a série muda de método: as linhas não ligam os dois trechos (sem rótulo)

    def wrap(self, *_):
        return self.w, self.h

    def draw(self):
        c, ik = self.canv, self.ik
        pts = [(a, v) for ln in self.linhas for a, v in zip(ln["anos"], ln["vals"]) if not fmt.isna(v)]
        pts += [ln["avulso"] for ln in self.linhas if ln.get("avulso")]  # o eixo cobre também o ponto à parte
        if not pts:
            return
        anos = sorted({int(a) for a, _ in pts})
        vs = [v for _, v in pts]
        ticks = _ticks(min(vs), max(vs), inteiro=ik.decimals == 0 and ik.kind != "percentual")
        rot = [re.sub(r",0+(?!\d)", "", _fv(ik, t)) for t in ticks]  # "90%" em vez de "90,00%"
        esq = max(pdfmetrics.stringWidth(r, "Mont", 6) for r in rot) + 5
        x0, x1, y0, y1 = esq, self.w - 6, 12, self.h - 4
        lo, hi = ticks[0], ticks[-1]
        px = lambda a: x0 + (a - anos[0]) / ((anos[-1] - anos[0]) or 1) * (x1 - x0)  # noqa: E731
        py = lambda v: y0 + (v - lo) / ((hi - lo) or 1) * (y1 - y0)  # noqa: E731
        c.setFont("Mont", 6)
        for t, r in zip(ticks, rot):
            c.setStrokeColor(C("#ECE7D6"))
            c.setLineWidth(.4)
            c.line(x0, py(t), x1, py(t))
            c.setFillColor(MUTED)
            c.drawRightString(x0 - 3, py(t) - 2, r)
        passo = max(1, math.ceil(len(anos) / 7))
        marcas = anos[::passo] + ([anos[-1]] if (len(anos) - 1) % passo else [])
        for a in marcas:
            c.drawCentredString(px(a), 2, ik.ano(a))
        anual = _anual(anos)
        losangos = []
        for ln in sorted(self.linhas, key=lambda ln: ln.get("grossa", False)):  # o território por cima
            larg = 1.8 if ln.get("grossa") else 1
            serie = sorted((int(a), v) for a, v in zip(ln["anos"], ln["vals"]) if not fmt.isna(v))
            _desenha_serie(c, *_trechos(serie, anual, self.quebra), px, py, ln["cor"], larg, ln.get("tracejada", False))
            if serie and ln.get("grossa"):
                c.circle(px(serie[-1][0]), py(serie[-1][1]), 2, stroke=0, fill=1)
            if ln.get("avulso"):
                losangos.append((*ln["avulso"], ln["cor"]))
        for a, v, cor in losangos:  # por cima das linhas, como no painel
            _losango(c, px(a), py(v), 3, cor)


class GraficoBarras(Flowable):
    """Barras horizontais com o valor de cada território no mesmo ano (o do relatório em destaque)."""

    def __init__(self, itens: list[tuple[str, float, str, bool]], ik, w: float, h: float):
        super().__init__()
        self.itens, self.ik, self.w, self.h = itens, ik, w, h

    def wrap(self, *_):
        return self.w, self.h

    def draw(self):
        c, ik = self.canv, self.ik
        itens = self.itens
        vs = [v for _, v, _, _ in itens if not fmt.isna(v)]
        if not vs:
            return
        rots = [_fv(ik, v) for _, v, _, _ in itens]
        nome_w = min(90, max(pdfmetrics.stringWidth(n, "Mont-B", 6.4) for n, *_ in itens) + 8)
        val_w = max(pdfmetrics.stringWidth(r, "Mont-B", 6.4) for r in rots) + 4
        x0, x1 = nome_w, self.w - val_w
        lo, hi = min(0, min(vs)), max(0, max(vs))
        px = lambda v: x0 + (v - lo) / ((hi - lo) or 1) * (x1 - x0)  # noqa: E731
        linha = min(16, (self.h - 4) / len(itens))
        barra = min(9, linha * .62)
        topo = self.h - 2 - (self.h - 4 - linha * len(itens)) / 2
        c.setStrokeColor(C("#CFC8AE"))
        c.setLineWidth(.5)
        c.line(px(0), topo - linha * len(itens), px(0), topo)
        for i, ((nome, v, cor, destaque), r) in enumerate(zip(itens, rots)):
            yc = topo - linha * (i + .5)
            c.setFillColor(INK if destaque else TEXT)
            c.setFont("Mont-B" if destaque else "Mont", 6.4)
            c.drawRightString(x0 - 4, yc - 2.2, _corta(nome, "Mont-B" if destaque else "Mont", 6.4, nome_w - 5))
            if fmt.isna(v):
                c.setFillColor(MUTED)
                c.setFont("Mont", 6)
                c.drawString(px(0) + 3, yc - 2, "sem dado")
                continue
            c.setFillColor(C(cor))
            a, b = sorted((px(0), px(v)))
            c.rect(a, yc - barra / 2, max(b - a, .6), barra, stroke=0, fill=1)
            c.setFillColor(INK if destaque else TEXT)
            c.setFont("Mont-B" if destaque else "Mont", 6.4)
            c.drawString(max(px(v), px(0)) + 3, yc - 2.2, r)


class Legenda(Flowable):
    """Amostras de cor e nomes das séries dos gráficos, numa ou mais linhas."""

    def __init__(self, itens: list[tuple[str, str, bool, bool]], w: float):
        super().__init__()
        self.itens, self.w = itens, w
        self._pos = []
        x, y = 0, 0
        for nome, *_ in itens:
            larg = 16 + pdfmetrics.stringWidth(nome, "Mont", 6.4) + 12
            if x + larg > w and x:
                x, y = 0, y + 10
            self._pos.append((x, y))
            x += larg
        self.h = y + 9

    def wrap(self, *_):
        return self.w, self.h

    def draw(self):
        c = self.canv
        for (nome, cor, grossa, tracejada, *forma), (x, y) in zip(self.itens, self._pos):
            yy = self.h - y - 6
            if forma and forma[0] == "losango":  # ano de outra fonte (ex.: Censo 2022)
                _losango(c, x + 6, yy + 2, 3, cor)
            else:
                c.setStrokeColor(C(cor))
                c.setLineWidth(1.8 if grossa else 1.1)
                c.setDash(*([2.2, 1.6] if tracejada else []))
                c.line(x, yy + 2, x + 12, yy + 2)
                c.setDash()
            c.setFillColor(INK if grossa else TEXT)
            c.setFont("Mont-B" if grossa else "Mont", 6.4)
            c.drawString(x + 16, yy, nome)


@lru_cache(maxsize=2)
def _geo(nome: str) -> dict:
    """Anéis de cada polígono por código IBGE (uf.json: 2 dígitos; mun.json: 7 dígitos)."""
    g = json.loads((ASSETS / "geo" / f"{nome}.json").read_text())
    out = {}
    for f in g["features"]:
        geo = f["geometry"]
        polis = [geo["coordinates"]] if geo["type"] == "Polygon" else geo["coordinates"]
        out[int(f["properties"]["codarea"])] = [p[0] for p in polis]  # só o anel externo
    return out


class Mapa(Flowable):
    """Mapa simples em vetor: {código: cor} sobre os polígonos de uf.json ou mun.json."""

    def __init__(self, base: str, cores: dict, w: float, h: float, contorno=colors.white, espessura=.3,
                 apagados=frozenset()):
        super().__init__()
        self.base, self.cores, self.w, self.h, self.contorno, self.esp = base, cores, w, h, contorno, espessura
        self.apagados = apagados  # códigos desenhados em tom claro (ex.: municípios fora da Amazônia Legal)

    def wrap(self, *_):
        return self.w, self.h

    def draw(self):
        geo = _geo(self.base)
        aneis = [(cod, a) for cod in self.cores if cod in geo for a in geo[cod]]
        if not aneis:
            return
        lons = [x for _, a in aneis for x, _ in a]
        lats = [y for _, a in aneis for _, y in a]
        k = math.cos(math.radians((min(lats) + max(lats)) / 2))  # projeção simples: encurta a longitude
        x0, x1, y0, y1 = min(lons) * k, max(lons) * k, min(lats), max(lats)
        esc = min(self.w / ((x1 - x0) or 1), self.h / ((y1 - y0) or 1))
        dx, dy = (self.w - (x1 - x0) * esc) / 2, (self.h - (y1 - y0) * esc) / 2
        c = self.canv
        c.setStrokeColor(self.contorno)
        c.setLineWidth(self.esp)
        c.setLineJoin(1)
        for cod, anel in aneis:
            c.setFillColor(self.cores[cod])
            c.setFillAlpha(.28 if cod in self.apagados else 1)
            p = c.beginPath()
            for i, (lon, lat) in enumerate(anel):
                xy = (dx + (lon * k - x0) * esc, dy + (lat - y0) * esc)
                p.moveTo(*xy) if i == 0 else p.lineTo(*xy)
            p.close()
            c.drawPath(p, stroke=1, fill=1)


# --------------------------------------------------------------------------- #
# dados do relatório
# --------------------------------------------------------------------------- #
def _num_eixo(eixo: str) -> int:
    try:
        return int(eixo.split(".", 1)[0])
    except ValueError:
        return 0


def _cor_eixo(D: dict, eixo: str) -> str:
    n = _num_eixo(eixo)
    cor = next((c for nome, c in D.get("axis_colors", {}).items() if _num_eixo(nome) == n), None)
    return cor or CORES_EIXO[(n - 1) % len(CORES_EIXO)]


# abertura de cada eixo no relatório, pelo número: o que a dimensão analisa, como no Diagnóstico Quantitativo da
# Amazônia Legal (Produto 1), sem o recorte da região, porque o relatório é de um território
ABERTURA_EIXO = {
    1: "Esta dimensão analisa a dinâmica demográfica, a urbanização, a mobilidade populacional e características que "
       "estruturam a ocupação do território.",
    2: "Esta dimensão analisa as condições de inserção da população no mercado de trabalho, os níveis de renda, "
       "desigualdade e pobreza e o alcance das políticas de proteção social.",
    3: "Esta dimensão analisa a escolaridade da população, a qualidade e o fluxo da educação básica, a oferta de educação "
       "profissional e superior e a capacidade científica e de inovação.",
    4: "Esta dimensão analisa as condições de saúde e de qualidade de vida da população, com foco na saúde infantil, nas "
       "doenças associadas às condições ambientais e de saneamento, na mortalidade de adultos, na oferta de serviços de "
       "saúde e nas condições de vida e de moradia.",
    5: "Esta dimensão analisa a infraestrutura de saneamento básico, de conectividade digital, de energia e de "
       "transportes.",
    6: "Esta dimensão analisa a cobertura vegetal e o desmatamento, o fogo e as emissões de gases de efeito estufa, os "
       "eventos climáticos extremos, a regularização ambiental dos imóveis rurais, os territórios de povos e comunidades "
       "tradicionais e a capacidade dos municípios para a gestão ambiental e de riscos.",
    7: "Esta dimensão analisa a estrutura produtiva: o tamanho e a composição da economia, a agropecuária, a produção "
       "florestal e extrativista ligada à bioeconomia, a mineração e o petróleo, o tecido empresarial e o emprego formal, "
       "a inovação, os incentivos fiscais e a inserção externa.",
    8: "Esta dimensão analisa a capacidade dos governos municipais de arrecadar, gastar, planejar e prestar contas: a "
       "composição das receitas e a dependência de transferências, o equilíbrio fiscal, o investimento, o quadro de "
       "pessoal das prefeituras, os instrumentos de planejamento, a transparência, os conselhos de políticas públicas e a "
       "cooperação entre municípios.",
    # só o que os indicadores do eixo medem: não há série de homicídios de jovens nem de proteção das fronteiras
    9: "Esta dimensão analisa a segurança pública e os conflitos territoriais: a violência letal (mortes violentas "
       "intencionais, homicídios e feminicídios), as apreensões de drogas e de armas, os conflitos por terra, a "
       "fiscalização dos ilícitos ambientais e a segurança viária.",
}


def _desc_eixo(D: dict, eixo: str) -> str:
    n = _num_eixo(eixo)
    return next((d for nome, d in D.get("axis_desc", {}).items() if _num_eixo(nome) == n), "")


def _sit_brasil(ik, ln) -> int:
    """Melhor (1) ou pior (−1) que o Brasil, para taxas e médias com polaridade; 0 sem juízo."""
    if ik.magnitude or not ik.polarity:
        return 0
    return ik.situacao(ik.diff(ln.valor, ln.refs.get(perfil.BRASIL, float("nan"))))


def _tipo_ref(tid: str) -> str:
    return {perfil.AMZ: "al", perfil.BRASIL: "brasil"}.get(tid, "acima")


class Territorio:
    """Tudo o que o relatório usa de um território: identificação, referências, comparados e as linhas de cada eixo."""

    def __init__(self, D: dict, op: Opcoes):
        L = D["long"]
        tid, parte = op.tid, op.parte
        self.D, self.op, self.tid, self.parte = D, op, tid, parte
        self.plvl, cod = tid.split(":")
        self.cod = int(cod)
        r = L[L.tid == tid].iloc[0]
        self.nome = str(r.nome)
        self.uf = str(r.uf) if self.plvl in ("Estado", "Município") else None
        self.regiao = str(r.regiao) if pd.notna(r.regiao) else ""
        self.al = bool(r.al) if pd.notna(r.al) else False
        self.titulo = self.nome + (f" ({self.uf})" if self.plvl == "Município" else "")
        self.de_nome = de(self.nome, self.uf if self.plvl == "Estado" else None)  # "do Pará", "de Marabá"
        if parte:
            self.titulo += " · parte na Amazônia Legal"
        self.refs = perfil.referencias(D, self.plvl, self.cod)
        self.comp_tid, self.comp_nome = perfil.referencia_principal(self.refs)
        self.refs_vis = [(n, tt) for n, tt in self.refs if _tipo_ref(tt) in op.refs]  # as mostradas
        nomes = L[L.tid.isin(list(op.comparar))].drop_duplicates("tid").set_index("tid").label.astype(str)
        self.comparar = [(nomes[c], c) for c in op.comparar[:1] if c in nomes.index and c != tid]
        # "UF selecionada para comparação": deixa claro que é uma escolha de quem monta o relatório, não um benchmark
        self.rot_comp = ("UF selecionada para comparação" if self.plvl == "Estado"
                         else "Município selecionado para comparação")
        # UF de cada estado citado nos textos, para a preposição ("do Pará", "de Rondônia")
        self._uf_estado = {self.nome if self.plvl == "Estado" else self.refs[0][0]: self.uf} if self.uf else {}
        if self.plvl == "Estado":
            ufs = L[L.tid.isin([c for _, c in self.comparar])].drop_duplicates("tid")
            self._uf_estado |= dict(zip(ufs.nome.astype(str), ufs.uf.astype(str)))
        REG = D["registry"]
        sel = [k for k in D["indicators"]
               if (op.inds is None or k in op.inds) and self.plvl in D["meta"][k]["levels"]]
        if not sel:
            raise ValueError("Nenhum indicador escolhido existe para este tipo de território.")
        self.sel = set(sel)
        calc = tuple(k for k in D["indicators"] if k in self.sel or k in CHAVE_IDS)  # números-chave entram sempre
        self.por_k = {ln.k: ln for ln in perfil.linhas(D, tid, self.plvl, self.uf, self.refs, parte, calc)}
        self.linhas = [self.por_k[k] for k in sel]
        self.eixos = sorted({REG[k].axis for k in sel}, key=_num_eixo)
        # posição usada nos destaques: entre os estados da região, os municípios do estado ou os pares do Brasil
        self.estado_nome = self.refs[0][0] if self.plvl == "Município" else self.nome
        self.pos_nome = {"Estado": "entre os estados da Amazônia Legal",
                         "Município": f"entre os municípios {de(self.estado_nome, self.uf)}"
                         }.get(self.plvl, "entre os territórios do mesmo tipo no Brasil")

    @property
    def nome_art(self) -> str:
        """Nome com artigo, para o meio de frases: "o Pará", "o Amazonas", "Rondônia", "Marabá (PA)"."""
        return com_artigo_uf(self.titulo, self.uf if self.plvl == "Estado" else None)

    @property
    def alvo(self) -> str:
        """Para o meio de frases: "o Pará", "Marabá (PA)" e, na parcela, "os municípios do Maranhão na Amazônia Legal"
        (e não o título "o Maranhão · parte na Amazônia Legal")."""
        if self.parte and self.plvl == "Estado":
            return f"os municípios {self.de_nome} na Amazônia Legal"
        return self.nome_art

    @property
    def de_alvo(self) -> str:
        """Para títulos e frases: "do Pará", "de Marabá (PA)", "dos municípios do Maranhão na Amazônia Legal"."""
        if self.parte and self.plvl == "Estado":
            return f"dos municípios {self.de_nome} na Amazônia Legal"
        if self.plvl == "Município":
            return f"de {self.titulo}"
        return self.de_nome

    def com_art(self, nome: str) -> str:
        """Referência com artigo: 'o Pará', 'a Bahia', 'Rondônia', 'a Região Norte', 'o Brasil'."""
        uf = self._uf_estado.get(nome)
        return com_artigo_uf(nome, uf) if uf else com_artigo(nome)

    def ao(self, nome: str) -> str:
        """'ao Ceará', 'à Bahia', 'a Rondônia', 'à Amazônia Legal', 'a Marabá (PA)'."""
        uf = self._uf_estado.get(nome)
        if uf:
            return {"do": "ao", "da": "à"}.get(PREP_UF.get(uf, "de"), "a") + " " + nome
        return _ao(nome)

    def de(self, nome: str) -> str:
        """'do Pará', 'da Amazônia Legal', 'de Marabá (PA)'."""
        return de(nome, self._uf_estado.get(nome))

    def pos(self, ln):
        return ln.pos_al if self.plvl == "Estado" else ln.pos_uf if self.plvl == "Município" else ln.pos_br

    def do_eixo(self, eixo: str):
        REG = self.D["registry"]
        return [ln for ln in self.linhas if REG[ln.k].axis == eixo]

    def fora_do_nivel(self, eixo: str) -> list[str]:
        """Indicadores do eixo que não existem para este tipo de território (ex.: só por estado). Só quando o eixo
        entra inteiro no relatório: com uma escolha feita a dedo, a lista não interessa."""
        REG, D = self.D["registry"], self.D
        do_eixo = [k for k in D["indicators"] if REG[k].axis == eixo]
        if any(k not in self.sel for k in do_eixo if self.plvl in D["meta"][k]["levels"]):
            return []
        return [REG[k].label for k in do_eixo if self.plvl not in D["meta"][k]["levels"]]

    def series(self, k: str) -> tuple[str, pd.DataFrame]:
        """Séries do território (ou da sua parcela na Amazônia Legal), dos comparados e das referências mostradas."""
        principal = f"{PARTE_AL}:{self.cod}" if self.parte and k in self.D["al_parte_ind"] else self.tid
        tids = [principal] + [c for _, c in self.comparar] + [r for _, r in self.refs_vis]
        return principal, data.series(perfil.fatia(self.D, k), tids, k)

    def caracteristicas(self) -> list[str]:
        D = self.D
        out = [self.plvl]
        if self.plvl == "Estado":
            n_mun = int(D["long"].loc[(D["long"].nivel == "Município") & (D["long"].uf == self.uf), "cod"].nunique())
            out += [self.uf, f"Região {self.regiao}"]
            if self.uf in D["al_parcial"]:
                a, t = D["al_parcial"][self.uf]
                out.append(f"Amazônia Legal só em parte: {a} de {t} municípios")  # já diz quantos municípios
            else:
                out.append("Amazônia Legal" if self.uf in D["al_ufs"] else "Fora da Amazônia Legal")
                out.append(f"{n_mun} municípios")
        elif self.plvl == "Município":
            out += [self.uf, f"Região {self.regiao}", "Amazônia Legal" if self.al else "Fora da Amazônia Legal"]
            if D["porte"] is not None:
                out.append("Porte: " + str(D["porte"].get(self.cod, "—")))
            cr = D["carac"].loc[self.cod] if D["carac"] is not None and self.cod in D["carac"].index else None
            if cr is not None:
                out += [f"Região imediata: {cr.rg_imediata}", f"Região intermediária: {cr.rg_intermediaria}"]
                out += ["Município de fronteira"] * bool(cr.fronteira) + ["Sede de região imediata"] * bool(cr.sede_imediata)
        return out


# --------------------------------------------------------------------------- #
# páginas: capa, cabeçalho e rodapé
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=1)
def _mosaico_capa() -> ImageReader:
    from PIL import Image
    m = mosaico.compor(160)  # 160 px por ícone: ~300 dpi na largura da página
    fundo = Image.new("RGB", m.size, theme.BG)
    fundo.paste(m, mask=m.split()[3])
    buf = io.BytesIO()
    fundo.save(buf, "JPEG", quality=88)
    buf.seek(0)
    return ImageReader(buf)


def _img(caminho):
    return ImageReader(str(caminho))


class Documento(BaseDocTemplate):
    def __init__(self, buf, t: Territorio, gerado: str):
        super().__init__(buf, pagesize=A4, leftMargin=MX, rightMargin=MX, topMargin=TOPO, bottomMargin=RODAPE,
                         title=f"Relatório do território: {t.titulo}", author="SUDAM · PNUD · Instituto Publix",
                         subject="Diagnóstico Quantitativo da Amazônia Legal")
        self.t, self.gerado = t, gerado
        self.paginas: dict = {}   # seção → página, registrada nesta montagem
        self.sumario: dict = {}   # seção → página, da montagem anterior (desenhado na capa)
        capa = Frame(MX, RODAPE, LARG, H - RODAPE - 40, id="capa")
        corpo = Frame(MX, RODAPE, LARG, H - TOPO - RODAPE, id="corpo", topPadding=4)
        self.addPageTemplates([PageTemplate("capa", [capa], onPage=self._capa),
                               PageTemplate("corpo", [corpo], onPage=self._pagina)])

    def afterFlowable(self, f):
        if isinstance(f, Marca):
            self.paginas.setdefault(f.secao, self.page)

    # capa: fundo creme, mosaico com os logos, marca do projeto, nome do território e mapa de localização
    def _capa(self, c, doc):
        t = self.t
        c.saveState()
        c.setFillColor(CREME)
        c.rect(0, 0, W, H, stroke=0, fill=1)
        mos = _mosaico_capa()
        mw, mh = mos.getSize()
        lado = W / mosaico.LARGURA
        alt = W * mh / mw
        c.drawImage(mos, 0, H - alt, W, alt)
        # cartão dos logos sobre a fileira do meio, como no topo do painel
        cw, ch = 8.75 * lado, 1.3 * lado
        cy = H - .9 * lado - ch
        c.setFillColor(C(theme.SIDEBAR))
        c.roundRect(W - cw, cy, cw + 12, ch, 10, stroke=0, fill=1)
        ass = _img(ASSETS / "logos" / "assinatura.png")
        aw, ah = ass.getSize()
        lh = ch * .62
        c.drawImage(ass, W - cw / 2 - lh * aw / ah / 2, cy + (ch - lh) / 2, lh * aw / ah, lh, mask="auto")
        # marca do projeto
        y = H - alt - 92
        c.drawImage(_img(ASSETS / "logos" / "emblema.png"), MX, y, 62, 62, mask="auto")
        c.setFillColor(INK)
        c.setFont("Mont-B", 10.5)
        for i, linha in enumerate(["Apoio à Execução,", "Monitoramento e Gestão do", "Plano Regional de",
                                   "Desenvolvimento da Amazônia"]):
            c.drawString(MX + 74, y + 50 - i * 13, linha)
        c.setStrokeColor(INK)
        c.setLineWidth(.7)
        c.line(MX + 74, y + 6, MX + 74 + 168, y + 6)
        c.setFont("Mont", 6.2)
        c.drawString(MX + 74, y - 3, "Superintendência do Desenvolvimento da Amazônia")
        # título
        y -= 70
        c.setFillColor(MUTED)
        c.setFont("Mont-B", 10)
        c.drawString(MX, y, "DIAGNÓSTICO QUANTITATIVO DA AMAZÔNIA LEGAL")
        c.setFillColor(INK)
        c.setFont("Mont-XB", 15)
        c.drawString(MX, y - 26, "Relatório do território")
        tam = 38 if len(t.titulo) <= 22 else 30 if len(t.titulo) <= 30 else 24
        c.setFont("Mont-XB", tam)
        c.drawString(MX, y - 26 - tam * 1.15, t.titulo)
        c.setFillColor(TEXT)
        c.setFont("Mont", 8.5)
        yy = y - 26 - tam * 1.15 - 22
        for linha in _quebra(" · ".join(t.caracteristicas()), "Mont", 8.5, LARG * .55):
            c.drawString(MX, yy, linha)
            yy -= 12
        if t.comparar:
            c.setFont("Mont-B", 8.5)
            c.setFillColor(INK)
            for linha in _quebra(f"{t.rot_comp}: " + t.comparar[0][0], "Mont-B", 8.5, LARG * .55):
                c.drawString(MX, yy, linha)
                yy -= 12
        # sumário, com as páginas da montagem anterior
        if self.sumario:
            yy -= 18
            c.setFillColor(INK)
            c.setFont("Mont-B", 9)
            c.drawString(MX, yy, "Sumário")
            larg = W - 2 * MX - 250
            # cabeçalho da coluna de números: sem ele, "3, 8, 16…" parece contagem de indicadores
            c.setFont("Mont-B", 7)
            c.setFillColor(MUTED)
            c.drawRightString(MX + larg, yy, "Página")
            yy -= 4
            itens = [("Resumo", self.sumario.get("resumo"))]
            itens += [(f"Dimensão {s.split(':', 1)[1].split('. ', 1)[0]} · {s.split('. ', 1)[-1]}", pg)
                      for s, pg in self.sumario.items() if s.startswith("eixo:")]
            itens += [("Fontes dos indicadores", self.sumario.get("fontes"))]
            for nome, pg in itens:
                if pg is None:
                    continue
                linhas = _quebra_palavras(nome, "Mont", 7.8, larg - 24)  # nome longo: quebra a linha, sem cortar
                yy -= 13.5
                c.setFont("Mont-B", 7.8)
                c.setFillColor(INK)
                c.drawRightString(MX + larg, yy, str(pg))
                c.setFillColor(TEXT)
                c.setFont("Mont", 7.8)
                for i, linha in enumerate(linhas):
                    if i:
                        yy -= 9.5
                    c.drawString(MX, yy, linha)
                c.setStrokeColor(LINHA)
                c.setLineWidth(.4)
                c.line(MX, yy - 4, MX + larg, yy - 4)
        # mapa de localização: o estado entre os da Amazônia Legal, ou o município no seu estado
        D = t.D
        if t.plvl == "Estado":
            comp = {int(c.split(":")[1]): C(PALETA_COMP[i % len(PALETA_COMP)]) for i, (_, c) in enumerate(t.comparar)}
            ufs = set(_codigos_uf(D, D["al_ufs"] + ([t.uf] if t.uf not in D["al_ufs"] else []))) | set(comp)
            cores = {u: (INK if u == t.cod else comp.get(u, C("#CFE3C9"))) for u in ufs}
            mapa, rotulo = Mapa("uf", cores, 230, 230, CREME, .8), "Estados da Amazônia Legal"
        elif t.plvl == "Município":
            muns = [m for m in _geo("mun") if m // 100000 == t.cod // 100000]
            comp = {int(c.split(":")[1]): C(PALETA_COMP[i % len(PALETA_COMP)]) for i, (_, c) in enumerate(t.comparar)}
            cores = {m: (INK if m == t.cod else comp.get(m, C("#CFE3C9"))) for m in muns}
            mapa, rotulo = Mapa("mun", cores, 230, 230, CREME, .35), f"Municípios de {t.uf}"
        else:
            mapa = None
        if mapa:
            mapa.wrapOn(c, 230, 230)
            mapa.drawOn(c, W - MX - 230, RODAPE + 70)
            c.setFillColor(MUTED)
            c.setFont("Mont", 7)
            c.drawRightString(W - MX, RODAPE + 58, f"{rotulo} · em destaque: {t.nome}"
                              + (f" (verde-escuro) e {re.sub(r' \([A-Z]{2}\)$', '', t.comparar[0][0])} (laranja)" if t.comparar
                                 else ""))
        # rodapé da capa
        c.setFillColor(MUTED)
        c.setFont("Mont", 7.5)
        c.drawString(MX, RODAPE + 16, f"Gerado em {self.gerado} a partir do painel do Diagnóstico Quantitativo da "
                                      "Amazônia Legal")
        c.drawString(MX, RODAPE + 5, f"Base de dados: versão {D['manifest'].get('versao', '—')} · Projeto BRA/21/005 · "
                                     "SUDAM · PNUD · Instituto Publix")
        c.restoreState()

    # páginas internas: faixa de cores no alto, marca à esquerda, território à direita e rodapé com a página
    def _pagina(self, c, doc):
        t = self.t
        c.saveState()
        seg = W / len(mosaico.CORES_FAIXA)
        for i, cor in enumerate(mosaico.CORES_FAIXA):
            c.setFillColor(C(cor))
            c.rect(i * seg, H - 5, seg + .5, 5, stroke=0, fill=1)
        c.drawImage(_img(ASSETS / "logos" / "emblema.png"), MX, H - 46, 26, 26, mask="auto")
        c.setFillColor(INK)
        c.setFont("Mont-B", 8)
        c.drawString(MX + 33, H - 31, "Diagnóstico Quantitativo da Amazônia Legal")
        c.setFillColor(MUTED)
        c.setFont("Mont", 7)
        c.drawString(MX + 33, H - 41, "Relatório do território")
        c.setFillColor(INK)
        c.setFont("Mont-B", 9)
        c.drawRightString(W - MX, H - 31, t.titulo)
        c.setFillColor(MUTED)
        c.setFont("Mont", 7)
        c.drawRightString(W - MX, H - 41, " · ".join(t.caracteristicas()[:3]))
        c.setStrokeColor(LINHA)
        c.setLineWidth(.6)
        c.line(MX, H - 52, W - MX, H - 52)
        c.line(MX, RODAPE - 12, W - MX, RODAPE - 12)
        c.setFont("Mont", 6.5)
        c.drawString(MX, RODAPE - 24, f"Gerado em {self.gerado} · base {t.D['manifest'].get('versao', '—')} · "
                                      "SUDAM · PNUD · Instituto Publix")
        c.setFont("Mont-B", 7)
        c.setFillColor(INK)
        c.drawRightString(W - MX, RODAPE - 24, str(doc.page))
        c.restoreState()


def _quebra(texto: str, fonte: str, tam: float, largura: float) -> list[str]:
    linhas, atual = [], ""
    for parte in texto.split(" · "):
        prox = f"{atual} · {parte}" if atual else parte
        if pdfmetrics.stringWidth(prox, fonte, tam) > largura and atual:
            linhas.append(atual)
            atual = parte
        else:
            atual = prox
    return linhas + [atual] if atual else linhas


def _quebra_palavras(texto: str, fonte: str, tam: float, largura: float) -> list[str]:
    """Quebra o texto em linhas que caibam na largura, entre palavras."""
    linhas, atual = [], ""
    for palavra in texto.split():
        prox = f"{atual} {palavra}" if atual else palavra
        if pdfmetrics.stringWidth(prox, fonte, tam) > largura and atual:
            linhas.append(atual)
            atual = palavra
        else:
            atual = prox
    return linhas + [atual] if atual else linhas


def _codigos_uf(D: dict, ufs) -> list[int]:
    L = D["long"]
    e = L[(L.nivel == "Estado") & L.uf.isin(list(ufs))].drop_duplicates("cod")
    return sorted(int(c) for c in e.cod)


# --------------------------------------------------------------------------- #
# seções
# --------------------------------------------------------------------------- #
def _fmt_var(ik, ln) -> str:
    if fmt.isna(ln.variacao):
        if ln.ano0 is not None and ln.ano0 < ln.ano and ln.valor0 == 0:
            return f'<font color="{theme.MUTED}">era zero em {ln.ano0}</font>'
        if ln.ano0 is not None and ln.ano0 < ln.ano and ik.no_change:
            return f'<font color="{theme.MUTED}">não comparável</font>'
        return f'<font color="{theme.MUTED}">só um ano</font>' if ln.ano0 == ln.ano else "—"
    r = round(ln.variacao, ik.diff_decimals)
    seta = "▲" if r > 0 else "▼" if r < 0 else "="
    cor = {1: theme.MELHOR, -1: theme.PIOR}.get(ik.situacao(ln.variacao), theme.TEXT)
    return (f'<font color="{cor}"><b>{seta} {_e(ik.fmt_diff(ln.variacao))}</b></font><br/>'
            f'<font size="5.9" color="{theme.MUTED}">desde {ln.ano0}</font>')


def _fmt_comp(ik, ln) -> str:
    if ln.comp_tipo == "participacao":
        return "—" if ln.comp is None else f"{_participacao(ln.comp)} do total{_e(ln.comp_sufixo)}"
    if ln.comp_tipo == "diferenca":
        cor = {1: theme.MELHOR, -1: theme.PIOR}.get(ln.situacao, theme.TEXT)
        return f'<font color="{cor}"><b>{_e(ik.fmt_diff(ln.comp))}</b></font>'
    return "—"


def _como_ler(t: Territorio) -> list:
    """Quadro curto com cinco orientações: comparação, desempenho, indicadores sem polaridade, totais e evolução."""
    pos = {"Estado": "os estados", "Município": "os municípios do estado"}.get(t.plvl, "os territórios do mesmo tipo")
    refs = [t.com_art(n) for n, _ in t.refs_vis]
    quem = ([f"uma {t.rot_comp.split(' selecionad')[0]} escolhida" if t.plvl == "Estado" else "um município escolhido"]
            if t.comparar else []) + refs
    comp = (f"o {'estado' if t.plvl == 'Estado' else 'território'} é comparado com {_e(lista(quem))}."
            if quem else "o relatório não traz referências de comparação.")
    if t.comparar:
        nome_c = t.com_art(t.comparar[0][0])
        comp += (f" {_e(nome_c[:1].upper() + nome_c[1:])}, <b>{_e(t.rot_comp.replace('Município', 'município'))}</b>, é "
                 "escolha do usuário, apenas como referência de comparação: não representa benchmark ou indicação de "
                 "similaridade.")
    itens = [
        ("Comparação", theme.INK, comp[0].upper() + comp[1:]),
        ("Desempenho", theme.MELHOR,
         f'<font color="{theme.MELHOR}"><b>Verde</b></font> e <font color="{theme.PIOR}"><b>vermelho</b></font> aparecem '
         "só quando o indicador tem direção desejável definida (maior ou menor é melhor). A posição vem como "
         "“3º de 9 em desempenho”, e o 1º é sempre a melhor situação. O sinal “=” antes da posição (“=3º”) indica "
         "empate com outro território."),
        ("Sem polaridade", theme.MUTED,
         f"Indicadores descritivos (população, área, composição etc.) não têm melhor nem pior. A posição vem como "
         f"“1º maior valor entre 9” e indica apenas a magnitude entre {pos}, sem avaliar desempenho. Ficam fora do "
         "balanço, dos destaques e das cores."),
        ("Totais", theme.INK,
         f"Nos indicadores de soma, a comparação com {_e(com_artigo(t.comp_nome))} é a <b>participação</b> do território no "
         "total, e as referências ficam fora dos gráficos, porque a escala delas é muito maior. A posição dos totais "
         "é sempre de magnitude (“1º maior valor entre 9”), mesmo quando o indicador tem direção desejável, porque "
         "cresce com o tamanho do território. Contagens que cruzam territórios (rotas aéreas, hidrovias), participações "
         "no total do país e quantidades que crescem com o território (como a área desmatada no ano) têm a mesma "
         "leitura de magnitude, sem comparação com as referências."),
        ("Evolução", theme.INK,
         "Mostra a variação do primeiro ano com dado até o ano do valor, na série disponível. No gráfico, o trecho "
         "pontilhado atravessa anos sem dado, e a linha fica interrompida onde a série muda de método. Quando há mudança "
         "de método, a variação só compara anos do mesmo trecho, e o texto do indicador explica a mudança. O losango é "
         "um ano de outra fonte (como o Censo 2022 entre as estimativas de população), fora da linha e da variação. "
         "Valores em reais estão a preços correntes: a variação inclui a inflação do período."),
    ]
    if t.plvl == "Estado" and "mapas" in t.op.secoes:
        itens.append(("Mapas", theme.INK,
                      f"No fim de cada dimensão, até dois mapas mostram como indicadores centrais do tema se distribuem "
                      f"entre os municípios {t.de_nome}: taxas e médias que o Diagnóstico Quantitativo da Amazônia Legal "
                      f"mapeia por município, no ano mais recente com dado para ao menos {MAPA_COBERTURA:.0%} dos "
                      "municípios. Os demais indicadores municipais podem ser mapeados no painel."))
    if t.D["al_parcial"]:
        itens.append(("Amazônia Legal", theme.INK,
                      "Soma ou média dos seus municípios; " + "; ".join(
                          f"{_e(u)} entra com {a} de {n} municípios" for u, (a, n) in t.D["al_parcial"].items()) + "."))
    # Amazônia Legal sem valor: explica os "sem classificação" do balanço e as frases sem a região
    com = [ln for ln in t.linhas if ln.tem_dado]
    sem_al = [ln for ln in com if fmt.isna(ln.refs.get(perfil.AMZ, float("nan")))]
    if "al" in t.op.refs and sem_al:
        outras = [t.com_art(n) for n, tt in t.refs_vis if tt != perfil.AMZ]
        itens.append(("Amazônia Legal sem valor", theme.INK,
                      f"Em {len(sem_al)} dos {len(com)} indicadores, a Amazônia Legal fica sem valor. Em parte deles, o "
                      "dado existe só por estado (como nas pesquisas da PNAD Contínua), e somar os estados incluiria o "
                      "Maranhão inteiro, que só em parte está na região. Nos demais, o valor da região teria de ser "
                      "recalculado a partir dos municípios, e a base não traz os componentes da conta ou a conta não "
                      "reproduz os valores publicados. Nesses casos, "
                      + (f"a comparação fica com {_e(lista(outras))}, e " if outras else "")
                      + "o balanço conta o indicador como “sem classificação” em relação à Amazônia Legal. O painel "
                        "informa o motivo na ficha de cada indicador."))
    linhas = [[_p(f'<font color="{c}"><b>{_e(r)}</b></font>', "celb"), _p(x, "pm")] for r, c, x in itens]
    caixa = Table([[_p("Como ler este relatório", "h2"), ""]] + linhas, colWidths=[78, LARG - 78])
    caixa.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), C("#F3EFDE")), ("SPAN", (0, 0), (1, 0)),
                               ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 1), (-1, -1), 3),
                               ("BOTTOMPADDING", (0, 1), (-1, -1), 3), ("BOTTOMPADDING", (0, -1), (-1, -1), 9),
                               ("LINEBELOW", (0, 1), (-1, -2), .4, C("#E3DDC5"))]))
    return [Spacer(1, 8), KeepTogether([caixa])]


def _resumo(t: Territorio) -> list:
    D, REG = t.D, t.D["registry"]
    sec = t.op.secoes
    if not {"resumo", "destaques", "como_ler"} & set(sec):
        return []
    com = [ln for ln in t.linhas if ln.tem_dado]
    outros = [t.com_art(n) for n, _ in t.refs_vis]
    # os nove eixos são do Diagnóstico Quantitativo da Amazônia Legal, não do PRDA (cujos eixos são outros)
    n_total = len({REG[k].axis for k in D["indicators"]})
    n_eix = len(t.eixos)
    eixos_txt = (f"nas {_extenso(n_total, True)} dimensões" if n_eix == n_total
                 else f"em {_extenso(n_eix, True)} das {_extenso(n_total, True)} dimensões")
    alvo = t.alvo
    texto = (f"Este relatório reúne <b>{len(com)} indicador{'es' if len(com) != 1 else ''}</b> com dados disponíveis "
             f"para <b>{_e(alvo)}</b>, organizados {eixos_txt} do Diagnóstico Quantitativo da Amazônia Legal. "
             "Cada indicador é apresentado no ano mais recente disponível"
             + (f" e, quando há dado comparável, confrontado com {_e(lista(outros))}." if outros else "."))
    if t.comparar:
        nome_c = t.comparar[0][0]
        if t.plvl == "Estado":  # "o estado do Ceará", "o estado de Rondônia": concorda com qualquer UF
            quem, entre = f"o estado {t.de(nome_c)}", "os estados"
        else:
            quem, entre = f"o município de {nome_c}", "os municípios"
        texto += (f" Como referência adicional, foi selecionado <b>{_e(quem)}</b> para comparação. Essa escolha é "
                  f"feita pelo usuário e não representa benchmark ou indicação de similaridade entre {entre}.")
    out = [Marca("resumo"), _p("Resumo", "h1"), _p(texto)]
    if "resumo" not in sec:
        return out + (_destaques(t) if "destaques" in sec else []) + (_como_ler(t) if "como_ler" in sec else [])
    # números-chave
    cartoes = []
    for c in CHAVE:
        k = next((x for x in (c if isinstance(c, tuple) else (c,)) if t.por_k.get(x) and t.por_k[x].tem_dado), None)
        if k is None:
            continue
        ln = t.por_k[k]
        ik = REG[k]
        if ik.additive and ln.comp is not None:
            sub = (f"{ik.ano(ln.ano)} · {_participacao(ln.comp)} do total {de(t.comp_nome)}"
                   + (" (só os municípios na região)" if _so_parte(t, ln) else ""))
        else:
            refs = [f"{n.replace('Amazônia Legal', 'AL')}: {_fv(ik, ln.refs[tt])}" for n, tt in t.refs
                    if n in ("Amazônia Legal", "Brasil") and not fmt.isna(ln.refs.get(tt, float("nan")))]
            sub = f"{ik.ano(ln.ano)} · " + " · ".join(refs)
        if ln.estado_inteiro:  # parte na Amazônia Legal pedida, mas o indicador só existe para o estado todo
            sub += " · estado inteiro"
        cartoes.append([_p(_e(ik.label.upper()), "kl"), _p(_valor_chave(ik, ln.valor), "kv"), _p(_e(sub), "ks")])
    if cartoes:
        n_col = 3
        cel = [Table([[x] for x in c], colWidths=[LARG / n_col - 14]) for c in cartoes]
        for x in cel:
            x.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 1),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
        grade = [cel[i:i + n_col] + [""] * (n_col - len(cel[i:i + n_col])) for i in range(0, len(cel), n_col)]
        tg = Table(grade, colWidths=[LARG / n_col] * n_col)
        estilo = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 10),
                  ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]
        for i in range(len(cel)):
            r, cc = divmod(i, n_col)
            estilo += [("BACKGROUND", (cc, r), (cc, r), CARTAO), ("BOX", (cc, r), (cc, r), 2.5, colors.white)]
        tg.setStyle(TableStyle(estilo))
        out += [_p(f"Números-chave {_e(t.de_alvo)}", "h2"), tg]

    # balanço por eixo: melhor | pior | sem classificação de desempenho, para a Amazônia Legal e para o Brasil
    sem = _p("Sem classif.", "cabr")
    cab1 = [_p("Dimensão", "cab"), _p("Indic. com dado", "cabr"),
            _p(f"Em relação {_e(_ao(t.comp_nome))}", "cab"), "", "", "",
            _p("Em relação ao Brasil", "cab"), "", "", ""]
    cab2 = ["", "", "", _p("Melhor", "cabr"), _p("Pior", "cabr"), sem, "", _p("Melhor", "cabr"), _p("Pior", "cabr"), sem]
    linhas = [cab1, cab2]
    for eixo in t.eixos:
        ls = [ln for ln in t.do_eixo(eixo) if ln.tem_dado]
        if not ls:
            continue
        sa = [ln.situacao for ln in ls]
        sb = [_sit_brasil(REG[ln.k], ln) for ln in ls]
        linha = [_p(_e(eixo), "cel"), _p(str(len(ls)), "celr")]
        for sit in (sa, sb):
            m, pi = sit.count(1), sit.count(-1)
            n0 = len(sit) - m - pi
            linha += [BarraPlacar(m, pi, n0, 52),
                      _p(f'<font color="{theme.MELHOR}"><b>{m}</b></font>', "celr"),
                      _p(f'<font color="{theme.PIOR}"><b>{pi}</b></font>', "celr"),
                      _p(f'<font color="{theme.MUTED}"><b>{n0}</b></font>', "celr")]
        linhas.append(linha)
    larg_g = 52 + 3 * 30
    tp = Table(linhas, colWidths=[LARG - 44 - 2 * larg_g, 44] + [52, 30, 30, 30] * 2, repeatRows=2)
    tp.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 1), INK), ("SPAN", (2, 0), (5, 0)), ("SPAN", (6, 0), (9, 0)),
                            ("SPAN", (0, 0), (0, 1)), ("SPAN", (1, 0), (1, 1)),
                            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ROWBACKGROUNDS", (0, 2), (-1, -1),
                                                                     [colors.white, C("#FBF8EE")]),
                            ("LINEBELOW", (0, 2), (-1, -1), .4, LINHA), ("TOPPADDING", (0, 0), (-1, -1), 3),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 3), ("LEFTPADDING", (0, 0), (-1, -1), 3),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 3), ("LINEBEFORE", (2, 0), (2, -1), .6, colors.white),
                            ("LINEBEFORE", (6, 0), (6, -1), .6, colors.white)]))
    quem = ("da parte do estado na Amazônia Legal" if t.parte and t.plvl == "Estado"
            else {"Estado": "do estado", "Município": "do município"}.get(t.plvl, "do território"))
    refs_bal = [t.com_art(n) for n in dict.fromkeys([t.comp_nome, "Brasil"]) if n]
    out += [_p("Balanço dos indicadores por dimensão", "h2"),
            _p(f"Para cada dimensão, os indicadores são classificados, quando aplicável, conforme a situação {quem} em "
               "relação a cada referência: <b>melhor</b>, <b>pior</b> ou <b>sem classificação de desempenho</b>. Esta "
               "última categoria reúne indicadores de magnitude ou sem polaridade definida, além daqueles para os "
               "quais não há valor comparável da referência ou cujo valor é igual ao dela. Todos os indicadores "
               "permanecem apresentados e analisados ao longo do relatório.", "pm"),
            _p(f"A análise abaixo considera a comparação {_e(t.de_alvo)} com {_e(lista(refs_bal))}, conforme a "
               "polaridade definida para cada indicador.", "pm"),
            Spacer(1, 4), tp]
    return out + (_destaques(t) if "destaques" in sec else []) + (_como_ler(t) if "como_ler" in sec else [])


def _pontos(t: Territorio, linhas, n: int):
    """Pontos fortes e de atenção entre `linhas`: indicadores de desempenho (polaridade definida, sem leitura de
    magnitude), com dado recente, entre as três melhores ou piores posições dos estados da Amazônia Legal (relatório de
    estado) ou no terço mais ou menos bem posicionado (relatório de município). Até `n` de cada lado, os mais extremos
    primeiro. Usado nos destaques do resumo (todos os eixos) e na abertura de cada eixo."""
    REG = t.D["registry"]
    desde = dt.date.today().year - ANOS_DESTAQUE  # dado mais antigo que isso não vira destaque (série encerrada etc.)
    cand = []
    for ln in linhas:
        ik, pos = REG[ln.k], t.pos(ln)
        if (not ln.tem_dado or not _desempenho(ik) or not pos or pos[2] < 3 or pos[1] / pos[2] > .2
                or ln.ano < desde):
            continue
        cand.append(((pos[0] - 1) / (pos[2] - 1), ln, pos))
    if t.plvl == "Estado":
        # entre os estados da Amazônia Legal: as três melhores e as três piores posições, como diz o texto; com
        # menos de 7 estados com dado, as duas pontas se tocariam e o indicador não vira destaque
        cand = [x for x in cand if x[2][2] >= 7]
        topo = lambda x: x[2][0] <= 3                       # noqa: E731  posição mostrada: "2º de 9", "=3º de 9"
        base = lambda x: x[2][0] >= x[2][2] - 2             # noqa: E731  "7º de 9" a "9º de 9"
    else:  # municípios do estado (dezenas ou centenas): o terço mais bem e o terço menos bem posicionado
        topo = lambda x: x[0] <= 1 / 3                      # noqa: E731
        base = lambda x: x[0] >= 2 / 3                      # noqa: E731
    fortes = [x for x in sorted(cand, key=lambda x: (x[0], x[2][0])) if topo(x)][:n]
    fracos = [x for x in sorted(cand, key=lambda x: (-x[0], -x[2][0])) if base(x)][:n]
    return fortes, fracos, desde


def _faixas(t: Territorio) -> tuple[str, str, str]:
    """(onde, faixa de cima, faixa de baixo), para os textos dos pontos fortes e de atenção."""
    if t.plvl == "Estado":
        return ("entre as três melhores ou as três piores posições dos estados da Amazônia Legal",
                "entre as três melhores posições", "entre as três piores posições")
    # pos_nome: "entre os municípios do Pará" → "dos municípios do Pará"
    return (f"no terço mais bem posicionado ou no terço menos bem posicionado d{t.pos_nome.removeprefix('entre ')}",
            "no terço mais bem posicionado", "no terço menos bem posicionado")


def _tabela_pontos(t: Territorio, fortes, fracos, titulo: str = "h2", sufixo: str = "") -> Table:
    """Duas colunas: pontos fortes (verde) e pontos de atenção (vermelho)."""
    REG = t.D["registry"]
    _, faixa_top, faixa_bas = _faixas(t)

    def itens(lista_, vazio):
        if not lista_:
            return [_p(vazio, "pm")]
        return [_p(f"<b>{_e(REG[ln.k].label)}</b>: {_e(_fv(REG[ln.k], ln.valor))} em {REG[ln.k].ano(ln.ano)} · "
                   f"{_e(_pos(REG[ln.k], pos))}", "cel") for _, ln, pos in lista_]

    td = Table([[_p(f'<font color="{theme.MELHOR}">Pontos fortes{sufixo}</font>', titulo),
                 _p(f'<font color="{theme.PIOR}">Pontos de atenção{sufixo}</font>', titulo)],
                [itens(fortes, f"Nenhum indicador {faixa_top}."), itens(fracos, f"Nenhum indicador {faixa_bas}.")]],
               colWidths=[LARG / 2] * 2)
    td.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                            ("RIGHTPADDING", (0, 0), (0, -1), 12)]))
    return td


def _destaques(t: Territorio) -> list:
    fortes, fracos, desde = _pontos(t, t.linhas, 5)
    sujeito = (f"a parte {t.de_nome} na Amazônia Legal" if t.parte and t.plvl == "Estado" else t.nome_art)
    onde = _faixas(t)[0]
    return [KeepTogether([_p("Destaques", "h2"),
                          _p(f"Os destaques apresentam, de cada lado, até cinco indicadores com polaridade definida "
                             f"em que {_e(sujeito)} se encontra {onde}, considerando dados de {desde} em diante e "
                             "priorizando as posições mais extremas. Indicadores de magnitude, "
                             "totais, contagens, participações e aqueles sem polaridade definida não são considerados.",
                             "pm"),
                          Spacer(1, 2), _tabela_pontos(t, fortes, fracos)])]


def _pontos_eixo(t: Territorio, linhas) -> list:
    """Até três pontos fortes e três de atenção do eixo, com o mesmo critério dos destaques do resumo."""
    fortes, fracos, desde = _pontos(t, linhas, 3)
    onde = _faixas(t)[0]
    if not fortes and not fracos:
        return [_p(f"Nenhum indicador desta dimensão está {onde}, com dado de {desde} em diante.", "pm"), Spacer(1, 4)]
    return [KeepTogether([_tabela_pontos(t, fortes, fracos, "fn", " da dimensão"),
                          _p(f"Até três de cada lado: indicadores com polaridade definida {onde}, com dado de {desde} em "
                             "diante; mesmo critério dos destaques do resumo.", "pm")]), Spacer(1, 6)]


def _colunas(t: Territorio):
    """(cabeçalho, largura, alinhamento) de cada coluna da tabela dos eixos."""
    refs = [(n.replace("Região ", ""), 46) for n, _ in t.refs_vis]
    pos = {"Estado": "Posição na AL", "Município": "Posição no estado"}.get(t.plvl, "Posição no Brasil")
    fixas = [("Ano", 27)] + [("Valor", 49)] + refs + [(pos, 58), (f"× {t.comp_nome}", 52), ("Variação", 52),
                                                       ("Evolução", 38)]
    return [("Indicador", LARG - sum(w for _, w in fixas))] + fixas


def _eixo(t: Territorio, eixo: str) -> list:
    D, REG = t.D, t.D["registry"]
    ls = t.do_eixo(eixo)
    # zero em toda a série do território (ex.: petróleo em mar num estado sem produção no mar): vai para uma nota, sem ficha
    nulos = [ln for ln in ls if ln.tem_dado and ln.serie is not None and (ln.serie.valor == 0).all()]
    com = [ln for ln in ls if ln.tem_dado and ln not in nulos]
    sem = [REG[ln.k].label for ln in ls if not ln.tem_dado]
    fora = t.fora_do_nivel(eixo)
    cor = _cor_eixo(D, eixo)
    letra = "#FFFFFF" if theme.text_on(cor) == "#FFFFFF" else theme.INK
    n = _num_eixo(eixo)
    titulo = eixo.split(". ", 1)[-1]
    faixa = Table([[_p(f'<font color="{letra}" size="8"><b>DIMENSÃO {n}</b></font>', "p")],
                   [_p(f'<font color="{letra}" size="15"><b>{_e(titulo)}</b></font>', "h1")]], colWidths=[LARG])
    faixa.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), C(cor)), ("LEFTPADDING", (0, 0), (-1, -1), 12),
                               ("TOPPADDING", (0, 0), (-1, 0), 9), ("BOTTOMPADDING", (0, -1), (-1, -1), 10),
                               ("TOPPADDING", (0, 1), (-1, 1), 0), ("BOTTOMPADDING", (0, 0), (-1, 0), 0)]))
    out = [Marca(f"eixo:{eixo}"), faixa, Spacer(1, 6)]
    abertura = ABERTURA_EIXO.get(n) or _desc_eixo(D, eixo)
    sa = [ln.situacao for ln in com + nulos]
    n_com = len(com) + len(nulos)  # como no balanço: os que só registram zero também têm dado
    consid = (f"foram considerados {n_com} indicadores com dados disponíveis" if n_com != 1
              else "foi considerado 1 indicador com dados disponíveis")
    texto1 = (_e(abertura) + " " if abertura else "") + \
        f"Para fins do Diagnóstico Quantitativo da Amazônia Legal, {consid} para {_e(t.alvo)}."
    ref = _e(t.com_art(t.comp_nome))
    m, pi = sa.count(1), sa.count(-1)

    def qtd(k: int, sit: str, cor: str) -> str:
        if not k:
            return f"nenhum apresenta situação {sit}"
        return f'<font color="{cor}"><b>{k}</b></font> apresenta{"m" if k != 1 else ""} situação {sit}'
    texto2 = (f"Entre os indicadores com polaridade e referência comparável para {ref}, "
              f"{qtd(m, 'melhor', theme.MELHOR)} e {qtd(pi, 'pior', theme.PIOR)}." if m or pi else
              f"Nenhum indicador desta dimensão tem classificação de desempenho em relação {_e(_ao(t.comp_nome))}.")
    out += [_p(texto1, "p")] + ([Spacer(1, 2), _p(texto2, "p")] if t.comp_nome else []) + [Spacer(1, 4)]
    if "destaques" in t.op.secoes:
        out += _pontos_eixo(t, com + nulos)
    if com and "tabela" in t.op.secoes:
        cols = _colunas(t)
        # nome composto que não cabe na coluna (ex.: "Centro-Oeste"): quebra no hífen, não no meio da palavra
        cab = [_p(_e(nome).replace("-", "-<br/>") if "-" in nome and pdfmetrics.stringWidth(nome, "Mont-B", 6.1) > w - 6
                  else _e(nome), "cab" if i == 0 else "cabr") for i, (nome, w) in enumerate(cols)]
        linhas = [cab]
        for ln in com:
            ik = REG[ln.k]
            # minigráfico: a série da ficha, sem o ano de outra fonte (ex.: Censo 2022) e com o corte na mudança de método
            outra_fonte = ik.year_source[0] if ik.year_source else None
            mini = [(int(a), float(v)) for a, v in zip(ln.serie.ano, ln.serie.valor) if a != outra_fonte]
            q = data.QUEBRAS.get(ln.k)
            valor = _e(_fv(ik, ln.valor)) + ('<br/><font size="5.6" color="%s">estado inteiro</font>' % theme.MUTED
                                            if ln.estado_inteiro else "")
            pos = t.pos(ln)
            linha = [[_p(f"<b>{_e(ik.label)}</b>", "cel"), _p(_e(ik.unit), "celm")], _p(_e(ik.ano(ln.ano)).replace("/", "/<br/>"), "celr"),
                     _p(f"<b>{valor}</b>", "celr")]
            linha += [_p(_e(_fv(ik, ln.refs.get(tt, float("nan")))), "celr") for _, tt in t.refs_vis]
            linha += [_p(_e(_pos(ik, pos)) if pos else "—", "celr"), _p(_fmt_comp(ik, ln), "celr"),
                      _p(_fmt_var(ik, ln), "celr"),
                      Minigrafico(mini, cols[-1][1] - 6, quebra=q[0] if q else None) if len(mini) > 1
                      else _p("—", "celc")]
            linhas.append(linha)
        tab = Table(linhas, colWidths=[w for _, w in cols], repeatRows=1)
        tab.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), INK), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                 ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, C("#FBF8EE")]),
                                 ("LINEBELOW", (0, 1), (-1, -1), .4, LINHA),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                                 ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                                 ("LEFTPADDING", (0, 0), (0, -1), 5), ("ALIGN", (-1, 1), (-1, -1), "CENTER")]))
        out += [tab, Spacer(1, 10)]
    if set(FICHA) & set(t.op.secoes):
        out += [_ficha(t, ln) for ln in com]
    notas = []
    if nulos:
        notas.append(f"<b>Zero em todos os anos para {_e(t.nome_art)}</b>: "
                     + _e("; ".join(f"{REG[ln.k].label} ({ln.serie.ano.min()}–{REG[ln.k].ano(ln.serie.ano.max())})"
                                    for ln in nulos)) + ".")
    if sem:
        notas.append(f"<b>Sem registro na fonte para {_e(t.nome_art)}</b>: {_e('; '.join(sem))}.")
    if fora:
        nivel = {"Estado": "estados", "Município": "municípios", "Grande Região": "Grandes Regiões"}.get(t.plvl, "este nível")
        notas.append(f"<b>Não existem para {nivel}</b>: {_e('; '.join(fora))}.")
    if notas:
        out += [Spacer(1, 6)] + [_p(x, "pm") for x in notas]
    return out


def _desempenho(ik) -> bool:
    """O ranking do indicador é de desempenho: tem direção desejável e não é de leitura de magnitude. Nos totais, a
    posição acompanha o tamanho do território (o estado mais populoso tem mais leitos, vínculos, casos...); nas
    contagens e participações marcadas como magnitude (rotas, participação nas exportações), também. Nos dois casos a
    posição é lida como magnitude, mesmo quando o indicador tem polaridade."""
    return bool(ik.polarity) and not ik.magnitude


def _pos(ik, pos) -> str:
    """Posição conforme a natureza do indicador: de desempenho, "3º de 9 em desempenho"; descritivos e totais, só de
    magnitude ("1º maior valor entre 9"), para não ser lida como "melhor". A ordem de magnitude é sempre do maior para
    o menor valor."""
    p, emp, n = pos
    n_txt = f"{n:,}".replace(",", ".")
    if _desempenho(ik):
        return f"{'=' if emp > 1 else ''}{p}º de {n_txt} em desempenho"
    if ik.polarity < 0:  # a posição do perfil conta do menor para o maior: reordena do maior para o menor
        p = n - p - emp + 2
    return f"{'=' if emp > 1 else ''}{p}º maior valor entre {n_txt}"


def _categoria(ik) -> tuple[str, str]:
    """(rótulo curto, cor) da leitura do indicador: maior = melhor, menor = melhor, total (magnitude) ou sem
    polaridade (descritivo)."""
    if ik.additive:
        return "Total (soma) · leitura de magnitude", theme.MUTED
    if ik.magnitude:
        return "Valor absoluto ou participação · leitura de magnitude", theme.MUTED
    if ik.polarity > 0:
        return "Maior valor = melhor situação", theme.MELHOR
    if ik.polarity < 0:
        return "Menor valor = melhor situação", theme.MELHOR
    return "Sem polaridade · leitura descritiva", theme.MUTED


VEZES_MIN = 3  # a partir de 3 vezes o valor da referência, "8,4 vezes o valor" lê melhor que "736,7% acima"
MIL_VEZES = 1000  # a partir daí, "mais de mil vezes o valor" (o número exato não acrescenta)


def _quase_zero(ik, vr: float) -> bool:
    """A referência só aparece com algum algarismo porque ganhou casas decimais (IPA 0,0001): é praticamente zero."""
    return vr != 0 and not re.search(r"[1-9]", ik.fmt(vr))


def _dif(ik, v: float, vr: float) -> tuple[str, float] | None:
    """Texto da diferença de v para vr ("3,3 p.p. acima", "23,1% abaixo", "8,4 vezes o valor") e o sinal dela, para a
    cor; None quando os dois aparecem iguais no relatório. A variação % fica de fora quando a base é pequena: com o
    valor 3 vezes maior (ou mais), vira "N vezes o valor" (acima de mil, "mais de mil vezes o valor"); com base que só
    não aparece como zero por causa das casas decimais, "quase zero"; com base zero, "com valor"."""
    if fmt.isna(v) or fmt.isna(vr) or _fv(ik, v) == _fv(ik, vr):
        return None
    d = ik.diff(v, vr)
    if ik.delta == "pct" and (v < 0 or vr < 0):  # % sobre base negativa não tem leitura: diferença em valor
        return f"{_fv(ik, abs(v - vr))} {'acima' if v > vr else 'abaixo'}", v - vr
    if ik.delta == "pct":
        if vr == 0:
            return ("com valor, onde a referência registra zero", d if not fmt.isna(d) else 1)
        if v > 0 and vr > 0 and _quase_zero(ik, vr):
            return ("quase zero", 1)  # "21.064 vezes o valor (0,0001)" não informa: a referência é praticamente nula
        if v > 0 and vr > 0 and v / vr >= MIL_VEZES:
            return ("mais de mil vezes o valor", 1)  # "19.797 vezes o valor (1)" só impressiona, não informa
        if v > 0 and vr > 0 and v / vr >= VEZES_MIN:
            return (f"{fmt.num(v / vr, 0 if v / vr >= 100 else 1)} vezes o valor", 1)
        if v > 0 and vr > 0 and vr / v >= 10:
            return (f"{_pct(v / vr * 100)} do valor", -1)
    # casas decimais suficientes para a diferença não sair "0,0" quando os valores mostrados diferem
    dec = ik.diff_decimals
    while round(abs(d), dec) == 0 and dec < 4:
        dec += 1
    num = fmt.num(abs(d), dec)
    txt = f"{num}%" if ik.delta == "pct" else f"{num}\u00a0{ik.delta_unit}"
    return f"{txt} {'acima' if d > 0 else 'abaixo'}", d


def _ao(nome: str) -> str:
    art = ARTIGO.get(nome) or ("a" if nome.startswith("Região ") else "")
    return {"a": "à", "o": "ao"}.get(art, "a") + " " + nome


def _so_parte(t: Territorio, ln) -> bool:
    """O valor mostrado é do estado inteiro, mas a participação no total da Amazônia Legal conta só os municípios dele
    que ficam na região (estado só em parte nela)."""
    return bool(ln.comp_sufixo) and (ln.estado_inteiro or not t.parte)


def _participacao(comp: float) -> str:
    """Participação no total: "12,4%", ou "menos de 0,1%" quando não é zero mas arredondaria para 0,0%."""
    return "menos de 0,1%" if 0 < comp < .05 else _pct(comp)


def _nominal(ik) -> bool:
    """Valor em reais correntes: a variação no tempo inclui a inflação."""
    return ik.kind == "moeda" and "constante" not in ik.unit.lower()


def _pares(t: Territorio) -> tuple[str, str]:
    """(plural, complemento) dos territórios do ranking: ("estados", "da Amazônia Legal"), ("municípios", "do estado")."""
    return {"Estado": ("estados", "da Amazônia Legal"), "Município": ("municípios", "do estado")
            }.get(t.plvl, ("territórios", "do mesmo tipo no Brasil"))


def _leitura(t: Territorio, ln, ik, valores: dict) -> str:
    """Frases sobre o indicador: comparação com as referências, posição, variação e territórios comparados."""
    cor = lambda sit: {1: theme.MELHOR, -1: theme.PIOR}.get(sit, theme.TEXT)  # noqa: E731
    frases = []
    zero = ln.valor == 0
    if ln.estado_inteiro:
        frases.append("Valor do estado inteiro: " + (f"a estimativa só para a parte na Amazônia Legal não é usada, "
                                                     f"porque {_e(ln.motivo_inteiro)}." if ln.motivo_inteiro else
                                                     "o indicador não existe só para a parte na Amazônia Legal."))
    if ik.additive:
        if ln.comp is not None and not zero and _tipo_ref(t.comp_tid or "") in t.op.refs:
            if _so_parte(t, ln):  # valor do estado inteiro, participação só dos municípios dele na região
                frases.append(f"Os municípios {_e(t.de_nome)} na Amazônia Legal "
                              + (f"não somam nada ao total {_e(de(t.comp_nome))}." if ln.comp == 0 else
                                 f"somam <b>{_participacao(ln.comp)} do total</b> {_e(de(t.comp_nome))}."))
            else:
                frases.append(f"Corresponde a <b>{_participacao(ln.comp)} do total</b> {_e(de(t.comp_nome))}"
                              f"{_e(ln.comp_sufixo)}.")
    elif not ik.magnitude:  # contagens e participações de leitura de magnitude não se comparam com as referências
        refs = [(n, ln.refs.get(tt, float("nan"))) for n, tt in t.refs_vis]
        refs = [(n, vr) for n, vr in refs if not fmt.isna(vr)]
        if zero and any(vr != 0 for _, vr in refs):  # sem "100% abaixo": o valor zero e o das referências
            frases.append("Registra zero, contra " + lista(f"{_e(_fv(ik, vr))} {_e(t.de(n))}" for n, vr in refs) + ".")
        else:
            partes, vezes, zeros = [], [], []
            for n, vr in refs:
                dif = _dif(ik, ln.valor, vr)
                if dif is None:
                    partes.append(f"igual {_e(t.ao(n))} ({_e(_fv(ik, vr))})")
                elif dif[0].startswith("com valor"):  # a referência registra zero: sem % sobre base nula
                    partes.append(f"com valor, enquanto {_e(com_artigo(n))} registra zero")
                elif dif[0] == "quase zero":
                    zeros.append(f"{_e(com_artigo(n))} ({_e(_fv(ik, vr))})")
                else:
                    txt, d = dif
                    item = (f'<font color="{cor(ik.situacao(d))}"><b>{_e(txt)}</b></font> {_e(t.de(n))} '
                            f'({_e(_fv(ik, vr))})')
                    (vezes if " vezes " in txt or txt.endswith(" do valor") else partes).append(item)
            if partes:
                frases.append("Está " + lista(partes) + ".")
            if vezes:  # "Equivale a 8,4 vezes o valor da Amazônia Legal", e não "Está 8,4 vezes o valor"
                frases.append(("Também equivale a " if partes else "Equivale a ") + lista(vezes) + ".")
            if zeros:
                z = lista(zeros)
                frases.append(f"{z[:1].upper() + z[1:]} {'registram' if len(zeros) > 1 else 'registra'} valor próximo "
                              "de zero.")
    # Amazônia Legal pela soma dos estados (dado só estadual): o Maranhão entra inteiro, e isso precisa ficar dito
    usa_al = (ik.additive and ln.comp is not None and not zero) or (
        not ik.magnitude and not fmt.isna(ln.refs.get(perfil.AMZ, float("nan"))) and "al" in t.op.refs)
    if usa_al and perfil.al_por_estados(t.D, ln.k) and t.D["al_parcial"]:
        conta = ("a média dos nove estados, ponderada," if t.D["registry"][ln.k].agg_note.startswith("Média dos estados")
                 else "a soma dos nove estados,")
        frases.append(f"Aqui, a Amazônia Legal é {conta} com o Maranhão inteiro, porque o dado só existe por estado.")
    pos = t.pos(ln)
    if pos:
        plural, compl = _pares(t)
        if zero and pos[1] > 1 and not _desempenho(ik):  # empate no zero: a "posição" não diz nada
            frases.append(f"Valor zero, como o de mais {pos[1] - 1} dos {pos[2]} {plural} {compl}.")
        elif _desempenho(ik):
            frases.append(f"Posição <b>{_e(_pos(ik, pos))}</b> {_e(t.pos_nome)} (1º = melhor situação).")
        else:  # descritivo, total ou contagem: a posição é só de tamanho, sem juízo de desempenho
            frases.append(f"Posição <b>{_e(_pos(ik, pos))}</b>, comparando {_e(t.pos_nome.replace('entre ', '', 1))}: "
                          "indica só a magnitude, não melhor ou pior desempenho"
                          + (", porque os totais crescem com o tamanho do território." if ik.additive else "."))
    # variação desde o primeiro ano comparável; em reais correntes, avisa que inclui a inflação
    corrente = " em valores correntes, sem descontar a inflação" if _nominal(ik) else ""
    q = data.QUEBRAS.get(ln.k)
    quebrou = bool(q) and ln.ano >= q[0] and ln.serie is not None and bool((ln.serie.ano < q[0]).any())
    if not fmt.isna(ln.variacao):
        r = round(ln.variacao, ik.diff_decimals)
        sit = cor(ik.situacao(ln.variacao))
        if r == 0:
            frases.append(f"Em {ln.ano0}, também era zero." if zero and ln.valor0 == 0
                          else f"Desde {ln.ano0}, ficou estável ({_e(ik.fmt_diff(0))}).")
        elif ik.delta == "pct" and (ln.valor0 <= 0 or ln.valor < 0):  # % sobre base nula/negativa: os dois valores
            sit = cor(ik.situacao(1 if ln.valor > ln.valor0 else -1))
            frases.append(f'Desde {ln.ano0}, passou de {_e(_fv(ik, ln.valor0))} para <font color="{sit}"><b>'
                          f"{_e(_fv(ik, ln.valor))}</b></font>{corrente}.")
        elif ik.delta == "pct" and ln.valor0 > 0 and ln.valor / ln.valor0 >= VEZES_MIN:  # base pequena: em vezes
            frases.append(f'Desde {ln.ano0}, <font color="{sit}"><b>multiplicou-se por '
                          f"{fmt.num(ln.valor / ln.valor0, 0 if ln.valor / ln.valor0 >= 100 else 1)}</b></font>"
                          f"{corrente}.")
        else:
            seta = "▲" if r > 0 else "▼"
            frases.append(f'Desde {ln.ano0}, variou <font color="{sit}"><b>{seta} '
                          f"{_e(ik.fmt_diff(ln.variacao).replace('-', '−'))}</b></font>{corrente}.")
        if quebrou:
            frases.append(f"Os anos antes de {q[0]} ficam fora da comparação: {_e(q[2])}.")
    elif ln.ano0 is not None and ln.ano0 < ln.ano and ik.no_change:  # a série não se compara entre os anos
        frases.append(f"A variação desde {ln.ano0} não se compara: {_e(ik.no_change)}.")
    elif ln.ano0 is not None and ln.ano0 < ln.ano and ln.valor0 == 0:  # base zero: sem %, os dois valores
        frases.append(f"Em {ln.ano0}, também era zero." if zero
                      else f"Desde {ln.ano0}, passou de {_e(_fv(ik, 0))} para <b>{_e(_fv(ik, ln.valor))}</b>{corrente}.")
    elif ln.ano0 == ln.ano:
        frases.append(f"Só há um ano com dado comparável: {_e(q[2])}." if quebrou
                      else "Só há um ano com dado comparável para o território.")
    # anos tirados da base por erro na fonte (`descartar` no config) que valem para o território
    nivel = "Município" if t.parte and not ln.estado_inteiro else t.plvl
    for x in t.D["meta"][ln.k].get("discarded", []):
        if (not x["uf"] or x["uf"] == t.uf) and (not x["nivel"] or x["nivel"] == nivel):
            frases.append(f"Sem o dado de {x['anos']}: {_e(x['motivo'])}.")
    comp = {n: v for n, v in valores.items() if not fmt.isna(v)}
    if len(comp) > 2:
        hi, lo = max(comp, key=comp.get), min(comp, key=comp.get)
        frases.append(f"Entre os territórios comparados, o maior valor é {_e(t.de(hi))} ({_e(_fv(ik, comp[hi]))}) e o "
                      f"menor, {_e(t.de(lo))} ({_e(_fv(ik, comp[lo]))}).")
    elif len(comp) == 2:
        (n1, v1), (n2, v2) = comp.items()
        dif = _dif(ik, v1, v2)
        nome2 = com_artigo_uf(n2, t._uf_estado.get(n2))
        if dif is None:
            frases.append(f"Igual {_e(t.ao(n2))} ({_e(_fv(ik, v2))}).")
        elif dif[0].startswith("com valor"):
            frases.append(f"{_e(nome2[:1].upper() + nome2[1:])} registra zero.")
        elif dif[0] == "quase zero":
            frases.append(f"{_e(nome2[:1].upper() + nome2[1:])} registra valor próximo de zero ({_e(_fv(ik, v2))}).")
        elif v1 == 0:  # sem "100% abaixo": o valor do comparado
            frases.append(f"{_e(nome2[:1].upper() + nome2[1:])} registra {_e(_fv(ik, v2))}.")
        elif " vezes " in dif[0] or dif[0].endswith(" do valor"):
            frases.append(f"Equivale a <b>{_e(dif[0])}</b> {_e(t.de(n2))} ({_e(_fv(ik, v2))}).")
        else:
            frases.append(f"Em relação {_e(t.ao(n2))} ({_e(_fv(ik, v2))}), está <b>{_e(dif[0])}</b>.")
    if ik.caveat:
        frases.append(f"<b>Atenção.</b> {_e(ik.caveat)}.")
    texto = " ".join(frases)
    return re.sub(r"(p\.p\.)((?:</[a-z]+>)*)\.", r"\1\2", texto)  # sem "p.p.." no fim das frases


def _ficha(t: Territorio, ln) -> Flowable:
    """Ficha de um indicador: nome e valor, texto de leitura, gráfico da evolução e gráfico de comparação."""
    REG, sec = t.D["registry"], t.op.secoes
    ik = REG[ln.k]
    principal, s = t.series(ln.k)
    # quem entra nos gráficos: o território, os comparados e, fora das leituras de magnitude, as referências
    quem = [(t.titulo if not t.parte else t.nome, principal, theme.INK, True, False)]
    quem += [(n, c, PALETA_COMP[i % len(PALETA_COMP)], False, False) for i, (n, c) in enumerate(t.comparar)]
    if not ik.magnitude:
        quem += [(n, r, COR_REF[_tipo_ref(r)], False, _tipo_ref(r) == "brasil") for n, r in t.refs_vis]
    ult = s[s.ano == ln.ano]
    no_ano = dict(zip(ult.tid, ult.valor))  # valor de cada um no ano do relatório
    valores = {n: no_ano.get(tid, float("nan")) for n, tid, *_ in quem[:1 + len(t.comparar)]}

    valor = _e(_fv(ik, ln.valor))
    cat, cat_cor = _categoria(ik)
    cab = Table([[[_p(f"<b>{_e(ik.label)}</b>", "fn"),
                   _p(f'{_e(ik.unit)} · <font color="{cat_cor}"><b>{cat}</b></font>', "fu")],
                  _p(f'<font name="Mont-XB" size="15" color="{theme.INK}">{valor}</font>'
                     f'<font size="7" color="{theme.MUTED}">  {_e(ik.ano(ln.ano))}</font>', "fv")]],
                colWidths=[LARG - 24 - 150, 150])
    cab.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    corpo = [cab]
    if "texto" in sec:
        txt = _leitura(t, ln, ik, valores)
        if txt:
            corpo.append(_p(txt, "ft"))
    graficos, largs, extra = [], [], []
    visiveis = set()  # séries com dado em algum dos gráficos: só elas entram na legenda
    serie_ok = s[s.tid == principal].valor.notna().sum() > 1
    if "evolucao" in sec and serie_ok:
        linhas = []
        # ano de outra fonte (ex.: Censo 2022): fora da linha, desenhado à parte como losango, como no painel
        fora = ik.year_source[0] if ik.year_source else None
        for nome, tid, cor, grossa, trac in quem:
            st_ = s[(s.tid == tid) & s.valor.notna()]
            sx, av = st_[st_.ano != fora], st_[st_.ano == fora]
            if not sx.empty:
                visiveis.add(nome)
                linhas.append({"anos": list(sx.ano), "vals": list(sx.valor), "cor": cor, "grossa": grossa,
                               "tracejada": trac, "avulso": (int(fora), float(av.valor.iloc[0])) if len(av) else None})
        if any(ln["avulso"] for ln in linhas):
            extra.append((f"{ik.year_source[1]} (outra fonte)", linhas[0]["cor"], False, False, "losango"))
        q = data.QUEBRAS.get(ln.k)
        graficos.append([_p("Evolução", "fg"), GraficoEvolucao(linhas, ik, LARG * .56, 86, q[0] if q else None)])
        largs.append(LARG * .56 + 4)
    if "comparacao" in sec and len(quem) > 1:
        itens = [(nome, no_ano.get(tid, float("nan")), cor, grossa) for nome, tid, cor, grossa, _ in quem]
        visiveis |= {nome for nome, v, *_ in itens if not fmt.isna(v)}
        w = LARG - 24 - sum(largs) - (8 if largs else 0)
        graficos.append([_p(f"Comparação em {_e(ik.ano(ln.ano))}", "fg"),
                         GraficoBarras(itens, ik, w, max(40, min(86, 12 * len(itens) + 6)))])
        largs.append(w)
    legenda = [(nome, cor, grossa, trac) for nome, _, cor, grossa, trac in quem if nome in visiveis] + extra
    if graficos:
        g = Table([graficos], colWidths=largs)
        g.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 4)]))
        corpo.append(g)
        corpo.append(Legenda(legenda, LARG - 24))
        if ik.additive and t.refs_vis:
            corpo.append(_p("Total (soma): " + _e(lista(n for n, _ in t.refs_vis)) + " ficam fora dos gráficos, porque a "
                            "escala é muito maior.", "fu"))
        elif ik.magnitude and t.refs_vis:
            corpo.append(_p("Leitura de magnitude: " + _e(lista(n for n, _ in t.refs_vis)) + " ficam fora dos gráficos e "
                            "da comparação, porque o valor delas não se compara diretamente com o de um "
                            f"{'estado' if t.plvl == 'Estado' else 'território'}: {_motivo_magnitude(ik)}.", "fu"))
    elif "evolucao" in sec and not serie_ok and "texto" not in sec:
        corpo.append(_p("Só há um ano com dado para o território.", "fu"))
    caixa = Table([[x] for x in corpo], colWidths=[LARG])
    caixa.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), C("#FCFAF2")), ("BOX", (0, 0), (-1, -1), .5, LINHA),
                               ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                               ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                               ("TOPPADDING", (0, 0), (-1, 0), 9), ("BOTTOMPADDING", (0, -1), (-1, -1), 9)]))
    return KeepTogether([caixa, Spacer(1, 8)])


def _motivo_magnitude(ik) -> str:
    """Por que um indicador de leitura de magnitude (sem ser soma) não se compara com as referências."""
    if ik.kind == "percentual":
        return "é uma participação no total do país, que soma 100% no Brasil"
    if "rota" in ik.unit.lower() or "hidrovia" in ik.unit.lower():
        return "rotas e hidrovias ligam mais de um território e se contam em cada ponta"
    return "é uma quantidade que cresce com o tamanho do território, não uma taxa"


def _fora_al(t: Territorio) -> frozenset:
    """Relatório da parte do estado na região: os municípios de fora, que não entram nos valores (nos mapas, em cinza
    claro e fora das faixas). No relatório do estado inteiro, todos contam e nenhum fica de fora."""
    D = t.D
    if not t.parte or t.uf not in D["al_parcial"]:
        return frozenset()
    L = D["long"]
    mu = L[(L.nivel == "Município") & (L.uf == t.uf)].drop_duplicates("cod")
    return frozenset(int(c) for c in mu.loc[~mu.al.fillna(False).astype(bool), "cod"])


def _painel_mapa(t: Territorio, k: str, fora_al: frozenset):
    """[título, mapa, legenda] de um indicador nos municípios do estado, no último ano com dado para pelo menos
    MAPA_COBERTURA deles; None quando nenhum ano chega lá."""
    D, REG = t.D, t.D["registry"]
    if k not in REG or "Município" not in D["meta"][k]["levels"]:
        return None
    ik = REG[k]
    todos = [m for m in _geo("mun") if m // 100000 == t.cod]
    conta = [m for m in todos if m not in fora_al]  # os municípios que entram no relatório (na parcela, só os da AL)
    ano = s = None
    for a in reversed(data.years_with_data(D, k)):
        sa = data.snapshot(D, "Município", k, a, ufs=[t.uf])
        sa = sa[sa.cod.isin(conta)]
        if sa.valor.notna().sum() >= MAPA_COBERTURA * len(conta) and len(sa) > 3:
            ano, s = a, sa
            break
    if ano is None:
        return None
    s = s.set_index("cod").valor
    b = data.bands(s)
    cores = {int(c): SEQ[min(int(i) * (len(SEQ) - 1) // max(int(b.max()), 1), len(SEQ) - 1)] for c, i in b.items()}
    cores = {m: cores.get(m, C("#E8E4D4")) for m in todos}
    faixas = data.band_ranges(s)
    n_f = max(int(b.max()), 1)
    leg = [[Amostra(SEQ[min(i * (len(SEQ) - 1) // n_f, len(SEQ) - 1)]),
            _p(f"{_e(_fv(ik, lo))} a {_e(_fv(ik, hi))} <font color='{theme.MUTED}'>({n})</font>", "celm")]
           for i, (lo, hi, n) in enumerate(faixas)]
    tl = Table(leg, colWidths=[12, LARG / 2 - 40])
    tl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                            ("TOPPADDING", (0, 0), (-1, -1), .5), ("BOTTOMPADDING", (0, 0), (-1, -1), .5)]))
    return [_p(f"<b>{_e(ik.label)}</b> · {_e(ik.ano(ano))}", "cel"),
            Mapa("mun", cores, LARG / 2 - 20, 165, apagados=fora_al), tl]


def _mapas_eixo(t: Territorio, eixo: str) -> list:
    """Relatório de estado, no fim de cada eixo: até dois mapas de como indicadores centrais do tema se distribuem
    entre os municípios (faixas de valor; mais escuro = maior)."""
    fora_al = _fora_al(t)
    paineis = []
    for k in MAPAS_EIXO.get(_num_eixo(eixo), []):
        if k not in t.sel or len(paineis) == 2:
            continue
        pn = _painel_mapa(t, k, fora_al)
        if pn:
            paineis.append(pn)
    if not paineis:
        return []
    cel = []
    for pn in paineis:
        x = Table([[c] for c in pn], colWidths=[LARG / 2 - 14])
        x.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 2)]))
        cel.append(x)
    tg = Table([cel + [""] * (2 - len(cel))], colWidths=[LARG / 2] * 2)
    tg.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    nota = ("Faixas com número parecido de municípios (entre parênteses, quantos em cada uma); mais escuro = valor "
            "maior; cinza: sem dado."
            + (f" Em cinza claro, os {len(fora_al)} municípios fora da Amazônia Legal, que não entram nos valores "
               "nem nas faixas deste relatório." if fora_al else ""))
    return [CondPageBreak(255), KeepTogether([_p(f"Distribuição entre os municípios {_e(t.de_nome)}", "h2"),
                                               _p(nota, "pm"), Spacer(1, 4), tg])]


URL_PAINEL = "https://painel-sudam.streamlit.app/"


def _fechamento(t: Territorio) -> list:
    """Fecho do relatório: é uma síntese; o conjunto completo está no painel."""
    de = {"Estado": "da parte do estado na Amazônia Legal" if t.parte else "do estado",
          "Município": "do município"}.get(t.plvl, "do território")
    caixa = Table([[_p("Para consultar mais", "h2")],
                   [_p(f"Este relatório apresenta uma síntese dos principais indicadores e recortes territoriais {de}. "
                       "Para consultar o conjunto completo de indicadores, séries históricas, mapas e possibilidades de "
                       "comparação, acesse o <b>Painel do Diagnóstico Quantitativo da Amazônia Legal</b>: "
                       f'<link href="{URL_PAINEL}" color="{theme.INK}"><u>{URL_PAINEL.removeprefix("https://")}</u></link>.',
                       "p")]],
                  colWidths=[LARG])
    caixa.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), C("#F3EFDE")), ("LEFTPADDING", (0, 0), (-1, -1), 10),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, 0), 2),
                               ("BOTTOMPADDING", (0, -1), (-1, -1), 8)]))
    return [CondPageBreak(80), Spacer(1, 10), KeepTogether([caixa])]


def _anexo(t: Territorio) -> list:
    D, REG = t.D, t.D["registry"]
    linhas = [[_p("Indicador", "cab"), _p("Unidade", "cab"), _p("Fonte", "cab")]]
    for eixo in t.eixos:
        for ln in t.do_eixo(eixo):
            if ln.tem_dado:
                m = D["meta"][ln.k]
                linhas.append([_p(_e(REG[ln.k].label), "cel"), _p(_e(REG[ln.k].unit), "celm"),
                               _p(_e(m.get("source", "—")), "celm")])
    tab = Table(linhas, colWidths=[LARG * .38, LARG * .2, LARG * .42], repeatRows=1)
    tab.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), INK), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                             ("LINEBELOW", (0, 1), (-1, -1), .3, LINHA), ("TOPPADDING", (0, 0), (-1, -1), 2),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    return [Marca("fontes"), _p("Fontes dos indicadores", "h1"),
            _p("Unidade e fonte de cada indicador presente no relatório. As fichas técnicas completas (fórmula, "
               "periodicidade, regra de agregação e observações) estão na aba Sobre o Painel.", "p"), Spacer(1, 4), tab]


# --------------------------------------------------------------------------- #
# montagem
# --------------------------------------------------------------------------- #
def gerar(D: dict, op: Opcoes) -> bytes:
    """PDF do relatório descrito em `op` (território, comparados, referências, indicadores e partes)."""
    _fontes()
    t = Territorio(D, op)
    gerado = dt.date.today().strftime("%d/%m/%Y")

    def historia() -> list:
        hist = [Spacer(1, 1), NextPageTemplate("corpo"), PageBreak()]
        resumo = _resumo(t)
        hist += resumo
        for i, eixo in enumerate(e for e in t.eixos if any(ln.tem_dado for ln in t.do_eixo(e))):
            # o 1º eixo só pula de página se faltar espaço: quando o "Como ler" do resumo não cabe na página dele, o
            # eixo começa logo abaixo, sem deixar uma página quase vazia. Os demais começam em página nova, menos
            # quando a página atual só tem a sobra de poucas linhas das notas do eixo anterior (até 80 pt usados): aí
            # começam logo abaixo dela, em vez de deixar essa sobra sozinha numa página
            quebra = CondPageBreak(H * .45) if i == 0 else CondPageBreak(H - TOPO - RODAPE - 80)
            hist += ([quebra] if resumo or i else []) + _eixo(t, eixo)
            if t.plvl == "Estado" and "mapas" in op.secoes:  # como o tema se distribui entre os municípios
                hist += _mapas_eixo(t, eixo)
        hist += _fechamento(t)  # fecha o corpo do relatório, antes do anexo das fontes
        return hist + (([PageBreak()] + _anexo(t)) if "fontes" in op.secoes else [])

    # 1ª montagem: só descobre em que página começa cada seção; a 2ª desenha o sumário da capa com elas
    rascunho = Documento(io.BytesIO(), t, gerado)
    rascunho.build(historia())
    buf = io.BytesIO()
    doc = Documento(buf, t, gerado)
    doc.sumario = rascunho.paginas
    doc.build(historia())
    return buf.getvalue()


def n_paginas(pdf: bytes) -> int:
    return len(re.findall(rb"/Type /Page[^s]", pdf))


def estimar_paginas(por_eixo: list[int], secoes, estado: bool) -> int:
    """Páginas aproximadas, antes de gerar: capa, resumo, fichas (3 por página com gráficos, 6 só com texto),
    tabelas, mapas e fontes."""
    sec = set(secoes)
    graf = bool({"evolucao", "comparacao"} & sec)
    por_pag = 3 if graf else 6 if "texto" in sec else 0
    p = 1 + (1 if {"resumo", "destaques"} & sec else 0)
    for n in por_eixo:
        p += max(1, (math.ceil(n / por_pag) if por_pag else 0) + (math.ceil(n / 24) if "tabela" in sec else 0))
    p += (math.ceil(len(por_eixo) / 2) if estado and "mapas" in sec else 0)  # meia página de mapas por eixo
    p += math.ceil(sum(por_eixo) / 45) if "fontes" in sec else 0
    return p
