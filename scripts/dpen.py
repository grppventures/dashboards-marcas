"""Bar vendido · DPEN (portal.dpen.com.br).

A DPEN não oferece API pública: os produtos vendidos de cada sessão saem da tela
"Carregar Produtos Vendidos" (ou do botão Exportar) do dashboard do evento.
Este módulo guarda só o resumo agregado de cada evento em dados/dpen/<marca>.json
(top bebidas, faturamento e fatia da marca) e junta esse resumo aos eventos na publicação.

Importar um evento (arquivo texto com uma linha "PRODUTO|QTD|TOTAL" por produto,
e opcionalmente uma linha "#sessao ...|consumido N|transacionado N|clientes N"):

    python3 scripts/dpen.py importar --marca diageo --evento "Mimosa" --data 2026-11-28 --arquivo mimosa.txt
"""
import argparse
import json
import re
import unicodedata
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PASTA = RAIZ / "dados" / "dpen"

# o que não é bebida alcoólica (cashless, comida, água, refrigerante, energético puro, suco…)
NAO_ALCOOL = re.compile(
    r"^(cartao|cashless|chapelaria|agua|pepsi|coca|guarana|suco|tonica|red bull|energy drink|zero$|pomelo|"
    r"pizza|fatia|brotinho|burger|tt burger|combo|batata|pao|st\.? pierre|corona cero)", re.I)
# itens do portfólio Diageo (drinks assinados com a marca contam; "vodka + red bull" sem marca, não)
DIAGEO = re.compile(
    r"ketel|tanqueray|fitzgerald|black label|johnnie|jhonnie|penicil|ciroc|smirnoff|don julio|gordon|"
    r"red label|old parr|white horse|bulleit|baileys|guinness|j&b|buchanan", re.I)


def _norm(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().strip()


def ler_texto(txt):
    meta, itens = {}, []
    for linha in txt.splitlines():
        linha = linha.strip()
        if not linha:
            continue
        if linha.startswith("#"):
            for parte in linha[1:].split("|"):
                k, _, v = parte.strip().partition(" ")
                meta[k] = v.strip()
            continue
        nome, qtd, total = [p.strip() for p in linha.split("|")[:3]]
        itens.append({"produto": nome, "qtd": int(float(qtd)), "total": float(total)})
    return meta, itens


def resumo(itens, meta=None, marca_re=DIAGEO, top=5):
    meta = meta or {}
    bebidas = [dict(i, marca=bool(marca_re.search(i["produto"]))) for i in itens
               if not NAO_ALCOOL.search(_norm(i["produto"]))]
    fat_total = sum(i["total"] for i in itens)
    fat_bebidas = sum(i["total"] for i in bebidas)
    fat_marca = sum(i["total"] for i in bebidas if i["marca"])
    por_qtd = sorted(bebidas, key=lambda i: (-i["qtd"], -i["total"]))
    por_fat = sorted(bebidas, key=lambda i: -i["total"])
    return {
        "sessao": meta.get("sessao"),
        "faturamento": round(float(meta.get("consumido") or fat_total), 2),
        "faturamento_bebidas": round(fat_bebidas, 2),
        "faturamento_marca": round(fat_marca, 2),
        "doses_bebidas": sum(i["qtd"] for i in bebidas),
        "doses_marca": sum(i["qtd"] for i in bebidas if i["marca"]),
        "clientes": int(meta["clientes"]) if meta.get("clientes") else None,
        "top": [{k: i[k] for k in ("produto", "qtd", "total", "marca")} for i in por_qtd[:top]],
        "top_faturamento": [{k: i[k] for k in ("produto", "qtd", "total", "marca")} for i in por_fat[:top]],
        "top_marca": [{k: i[k] for k in ("produto", "qtd", "total")} for i in por_qtd if i["marca"]][:top],
    }


def _arquivo(marca):
    return PASTA / f"{marca}.json"


def carregar(marca):
    f = _arquivo(marca)
    return json.loads(f.read_text()) if f.exists() else {}


def chave(evento, data):
    return f"{_norm(evento)}|{data}"


def aplicar(eventos, marca):
    base = carregar(marca)
    if not base:
        return eventos
    for e in eventos:
        r = base.get(chave(e.get("evento", ""), e.get("data", "")))
        if r:
            e["dpen"] = r
    return eventos


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    imp = sub.add_parser("importar")
    imp.add_argument("--marca", required=True)
    imp.add_argument("--evento", required=True)
    imp.add_argument("--data", required=True, help="AAAA-MM-DD, a mesma data do evento no dashboard")
    imp.add_argument("--arquivo", required=True)
    a = ap.parse_args()
    meta, itens = ler_texto(Path(a.arquivo).read_text())
    r = resumo(itens, meta)
    base = carregar(a.marca)
    base[chave(a.evento, a.data)] = {"evento": a.evento, "data": a.data, **r}
    PASTA.mkdir(parents=True, exist_ok=True)
    _arquivo(a.marca).write_text(json.dumps(dict(sorted(base.items())), ensure_ascii=False, indent=1))
    pct = r["faturamento_marca"] / r["faturamento_bebidas"] if r["faturamento_bebidas"] else 0
    print(f"✓ {a.evento} {a.data}: R$ {r['faturamento']:,.0f} consumidos · marca {pct:.0%} das bebidas · top: "
          + ", ".join(f"{i['produto']} ({i['qtd']})" for i in r["top"]))


if __name__ == "__main__":
    main()
