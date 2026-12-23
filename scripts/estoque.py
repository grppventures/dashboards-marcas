"""
Consumo real por evento a partir da planilha CONTROLE DE BEBIDAS (estoque).

  - aba "Fechamento Eventos": uma linha por produto por evento, coluna "Consumo";
  - aba "Validação de dados": cadastro de produtos com Grupo (RTD, cerveja, Vodka, Gin, Whisky…)
    e Litragem (litros por unidade).

Para cada evento do dashboard, acha o evento do estoque pela data (DD/MM no nome) e pelo nome,
e devolve o consumo agrupado: RTD por família (Smirnoff Ice, Skol Beats, Corote, Xeque Mate…),
cerveja e destilados, em unidades e litros, além dos itens de uma marca (para os SKUs).
"""
import csv
import difflib
import io
import re
from collections import defaultdict

from posevento import _norm, _num

FAMILIAS_RTD = [
    (r"smirnoff ice", "Smirnoff Ice"),
    (r"skol beats|^beats", "Skol Beats"),
    (r"corote", "Corote"),
    (r"xeque mate", "Xeque Mate"),
    (r"drinkiss", "Drinkiss"),
    (r"amstel vibes|brutal fruit|anna hard|mascate|biarritz|seagers", "Outros RTD de marca"),
]


def familia_rtd(produto):
    n = _norm(produto)
    for rx, nome in FAMILIAS_RTD:
        if re.search(rx, n):
            return nome
    return "Outros RTD"


def _linhas_csv(texto):
    return list(csv.reader(io.StringIO(texto)))


def carregar(consumo_rows, produtos_rows):
    """consumo_rows / produtos_rows: listas de listas (CSV ou API de valores do Sheets)."""
    cad = {}
    for r in produtos_rows[1:]:
        if len(r) > 1 and r[0].strip():
            cad[_norm(r[0])] = (r[1].strip(), _num(r[2]) if len(r) > 2 else None)
    # cabeçalho da aba de fechamento: a linha que tem "Evento" e "Consumo"
    ini, col = 0, {}
    for i, r in enumerate(consumo_rows[:5]):
        nomes = [_norm(x) for x in r]
        if "evento" in nomes and "consumo" in nomes:
            ini = i + 1
            col = {"evento": nomes.index("evento"), "produto": nomes.index("produto"), "consumo": nomes.index("consumo")}
            break
    eventos = defaultdict(lambda: defaultdict(float))
    for r in consumo_rows[ini:]:
        if len(r) <= col.get("consumo", 13):
            continue
        ev, prod = r[col["evento"]].strip(), r[col["produto"]].strip()
        if not ev or not prod:
            continue
        v = _num(r[col["consumo"]])
        if v:
            eventos[ev][prod] += v
    return {"cadastro": cad, "eventos": eventos}


def achar_evento(base, nome, data_iso):
    """Evento do estoque com o mesmo DD/MM e o nome mais parecido."""
    if not data_iso:
        return None
    import datetime as _dt
    alvo = _norm(nome)
    d0 = _dt.date.fromisoformat(data_iso)
    # mesma data primeiro; depois ±1 e ±2 dias (pós-eventos às vezes trazem a data trocada), exigindo nome parecido
    for desvio, corte in ((0, 0.6), (1, 0.8), (-1, 0.8), (2, 0.8), (-2, 0.8)):
        d = d0 + _dt.timedelta(days=desvio)
        achado = _melhor(base, alvo, f"{d.day:02d}/{d.month:02d}", corte)
        if achado:
            return achado
    return None


def _melhor(base, alvo, dm, corte):
    cands = [e for e in base["eventos"] if re.search(rf"(?<!\d){dm}(?!\d)", e)]
    if not cands:
        return None
    def nota(c):
        n = _norm(re.sub(r"\d{1,2}/\d{1,2}", "", c))
        return max(difflib.SequenceMatcher(None, alvo, n).ratio(), 1.0 if (alvo[:5] and alvo[:5] in n) or (n[:5] and n[:5] in alvo) else 0)
    melhor = max(cands, key=nota)
    return melhor if nota(melhor) >= corte else None


def resumo(base, ev_estoque, marca_regex=None):
    """Consumo agrupado do evento. Quantidades negativas (devoluções/ajustes) contam como zero."""
    if not ev_estoque:
        return None
    rtd = defaultdict(lambda: {"un": 0.0, "l": 0.0})
    cerveja = {"un": 0.0, "l": 0.0}
    destilados = defaultdict(lambda: {"un": 0.0, "l": 0.0})
    marca = []
    for prod, qtd in base["eventos"][ev_estoque].items():
        if qtd <= 0:
            continue
        grupo, litros = base["cadastro"].get(_norm(prod), ("?", None))
        g = _norm(grupo)
        l = qtd * (litros or 0)
        if g == "rtd":
            f = familia_rtd(prod)
            rtd[f]["un"] += qtd
            rtd[f]["l"] += l
        elif g in ("cerveja", "chopp"):
            cerveja["un"] += qtd
            cerveja["l"] += l
        elif g in ("vodka", "gin", "whisky", "tequila", "rum", "cachaca", "destilado", "licor"):
            destilados[grupo.strip().title()]["un"] += qtd
            destilados[grupo.strip().title()]["l"] += l
        if marca_regex and re.search(marca_regex, _norm(prod)):
            marca.append({"produto": prod, "un": qtd, "ml": round(litros * 1000) if litros else None})
    arred = lambda d: {k: round(v, 1) for k, v in d.items()}
    return {
        "evento_estoque": ev_estoque,
        "rtd": {k: arred(v) for k, v in sorted(rtd.items(), key=lambda kv: -kv[1]["l"])},
        "cerveja": arred(cerveja),
        "destilados": {k: arred(v) for k, v in destilados.items()},
        "marca": marca,
    }


def ler_planilha_estoque(sessao, planilha_id, aba_consumo="Fechamento Eventos", aba_produtos="Validação de dados"):
    r = sessao.get(f"https://sheets.googleapis.com/v4/spreadsheets/{planilha_id}/values:batchGet",
                   params={"ranges": [f"'{aba_consumo}'", f"'{aba_produtos}'"], "valueRenderOption": "FORMATTED_VALUE"}, timeout=120)
    r.raise_for_status()
    vr = r.json()["valueRanges"]
    return carregar(vr[0].get("values", []), vr[1].get("values", []))


def ler_csv_local(caminho_consumo, caminho_produtos):
    return carregar(_linhas_csv(open(caminho_consumo, encoding="utf-8").read()),
                    _linhas_csv(open(caminho_produtos, encoding="utf-8").read()))
