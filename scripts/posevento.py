"""
Leitor dos pós-eventos (.pptx) da Trupe.

Extrai de cada deck: nome, data e formato do evento (título "PÓS EVENTO - NOME DD/MM (FORMATO)"),
local, público (PAX), faixa etária, ticket médio, % feminino/masculino, as tabelas de consumo
(SKU → quantidade) e o link da pasta de mídias ("MÍDIAS CLICAR AQUI").

Funciona com o arquivo .pptx (python-pptx) ou com o texto que o Google Drive gera do deck
(markdown com tabelas), para os dois caminhos darem o mesmo resultado.
"""
import re
import unicodedata

MESES = {m: i + 1 for i, m in enumerate(
    ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"])}


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def _num(t):
    t = re.sub(r"[^\d,.]", "", str(t or ""))
    if not t:
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return int(v) if v.is_integer() else v


# ---------------------------------------------------------------- fontes → blocos
def blocos_pptx(caminho):
    """Lista de blocos na ordem dos slides: ('texto', str, [links]) ou ('tabela', [[células]])."""
    from pptx import Presentation
    out = []

    def visitar(shapes):
        for sh in shapes:
            if sh.shape_type == 6 and hasattr(sh, "shapes"):  # grupo
                visitar(sh.shapes)
                continue
            if getattr(sh, "has_table", False) and sh.has_table:
                out.append(("tabela", [[c.text.strip() for c in r.cells] for r in sh.table.rows]))
            elif getattr(sh, "has_text_frame", False) and sh.has_text_frame and sh.text_frame.text.strip():
                links = [r.hyperlink.address for p in sh.text_frame.paragraphs for r in p.runs
                         if r.hyperlink and r.hyperlink.address]
                try:
                    if sh.click_action and sh.click_action.hyperlink and sh.click_action.hyperlink.address:
                        links.append(sh.click_action.hyperlink.address)
                except Exception:
                    pass
                for linha in sh.text_frame.text.split("\n"):
                    if linha.strip():
                        out.append(("texto", linha.strip(), links))

    for slide in Presentation(caminho).slides:
        visitar(slide.shapes)
    return out


def blocos_texto(md):
    """Mesmo formato, a partir do texto que o Drive gera (read_file_content)."""
    out, tabela = [], None
    for linha in md.splitlines():
        l = linha.strip()
        if l.startswith("|"):
            cel = [c.strip() for c in l.strip("|").split("|")]
            if all(re.fullmatch(r":?-+:?", c) for c in cel if c):
                continue
            tabela = tabela or []
            tabela.append(cel)
            continue
        if tabela is not None:
            out.append(("tabela", tabela))
            tabela = None
        if not l:
            continue
        links = re.findall(r"\]\((https?://[^)]+)\)", l)
        texto = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", l).replace("\\!", "!")
        out.append(("texto", texto, links))
    if tabela is not None:
        out.append(("tabela", tabela))
    return out


# ---------------------------------------------------------------- blocos → dados
def _ler_um(blocos, ano_padrao=None, cabecalho=None):
    textos = [b[1] for b in blocos if b[0] == "texto"]
    d = {"evento": None, "data": None, "formato": None, "local": None, "pax": None, "faixa": None,
         "idade_min": None, "idade_max": None, "idade_media": None, "ticket": None, "fem": None, "masc": None,
         "midias": None, "consumo": [], "marcas_cardapio": None, "marca_capa": None}

    # título: "PÓS EVENTO - NOME DD/MM (FORMATO)"
    for i, t in enumerate(textos):
        m = re.match(r"p[oó]s[\s-]*evento\s*[-–:]\s*(.+?)(?:\s+(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?)?\s*(?:\((.+?)\))?\s*$", t, re.I)
        if m:
            d["evento"] = re.sub(r"\s+", " ", m.group(1)).strip().title()
            if m.group(2):
                d["_dia_mes"] = (int(m.group(2)), int(m.group(3)))
            d["formato"] = (m.group(5) or "").strip().title() or None
            if i > 0 and not re.search(r"\d", textos[i - 1]):
                d["marca_capa"] = textos[i - 1].strip()
            if i + 1 < len(textos) and not textos[i + 1].startswith("@"):
                d["marcas_cardapio"] = textos[i + 1].strip()
            break

    # data por extenso ("21 DE AGOSTO DE 2026") → ano; e o local vem logo antes dela
    for i, t in enumerate(textos):
        m = re.match(r"^(\d{1,2})\s+de\s+([a-zçã]+)\s+(?:de\s+)?(\d{4})$", t.strip(), re.I)
        if m and _norm(m.group(2)) in MESES:
            dia, mes, ano = int(m.group(1)), MESES[_norm(m.group(2))], int(m.group(3))
            d["data"] = f"{ano:04d}-{mes:02d}-{dia:02d}"
            if i >= 1 and not re.search(r"\d", textos[i - 1]):
                d["local"] = textos[i - 1].strip().title()
                if i >= 2 and not re.search(r"\d", textos[i - 2]) and (not d["evento"] or (cabecalho or {}).get("multi")):
                    d["evento"] = textos[i - 2].strip().title()
            break
    if d.get("_dia_mes"):
        d["dia_mes_titulo"] = list(d["_dia_mes"])
    if not d["data"] and d.get("_dia_mes") and ano_padrao:
        dia, mes = d["_dia_mes"]
        d["data"] = f"{int(ano_padrao):04d}-{mes:02d}-{dia:02d}"

    # público, faixa, ticket, sexo
    numeros = []
    for t in textos:
        s = t.strip()
        if re.fullmatch(r"\d{1,3}(\.\d{3})+|\d{2,6}", s):
            numeros.append(_num(s))
        m = re.match(r"^(\d{1,2})\s*(?:-|–|a)\s*(\d{1,2})(?:\s*anos)?$", s, re.I)
        if m and d["faixa"] is None:
            a, b = sorted((int(m.group(1)), int(m.group(2))))
            d.update(faixa=f"{a}-{b}", idade_min=a, idade_max=b, idade_media=(a + b) / 2)
        m = re.match(r"^R\$\s*([\d.,]+)$", s)
        if m and d["ticket"] is None:
            d["ticket"] = _num(m.group(1))
        m = re.match(r"^([\d.,]+)\s*%\s*fem", s, re.I)
        if m and d["fem"] is None:
            d["fem"] = _num(m.group(1))
        m = re.match(r"^([\d.,]+)\s*%\s*masc", s, re.I)
        if m and d["masc"] is None:
            d["masc"] = _num(m.group(1))
    if numeros:
        d["pax"] = max(numeros)  # o deck às vezes tem "00" (posts) perto do PAX

    # mídias
    for b in blocos:
        if b[0] == "texto" and re.search(r"m[ií]dias", b[1], re.I) and b[2]:
            d["midias"] = next((u for u in b[2] if "drive.google" in u or "photos" in u), b[2][0])
            break

    # tabelas de consumo: o rótulo é o texto logo antes da tabela ("CONSUMO DO BAR", "DIAGEO", "BAR PLAYERS"…)
    ultimo = []
    for b in blocos:
        if b[0] == "texto":
            ultimo = (ultimo + [b[1]])[-3:]
            continue
        linhas = b[1]
        cab = _norm(" ".join(linhas[0])) if linhas else ""
        if "drink" in cab or any("drink" in _norm(x) for x in ultimo[-1:]):
            tipo = "drinks"
        else:
            tipo = "consumo"
        unidade = "unidades" if "unidade" in cab else "garrafas" if "garrafa" in cab else None
        rotulo = " / ".join(x for x in ultimo if x)
        itens = []
        for r in linhas[1:]:
            if len(r) < 2:
                continue
            nome, valor = r[0].strip(), _num(r[-1])
            if not nome or valor is None or _norm(nome).startswith("total"):
                continue
            itens.append({"sku": re.sub(r"\s+", " ", nome).strip(), "qtd": valor})
        if itens:
            d["consumo"].append({"rotulo": rotulo, "tipo": tipo, "unidade": unidade, "itens": itens})
        ultimo = []
    d.pop("_dia_mes", None)
    if cabecalho:
        for k in ("marca_capa", "marcas_cardapio"):
            d[k] = d[k] or cabecalho.get(k)
        f = cabecalho.get("formatos", {}).get(_norm(d["evento"]))
        d["formato"] = d["formato"] or f
    return d


def ler(blocos, ano_padrao=None):
    """Lista de eventos do deck. Decks com várias capas (ex.: Campos do Jordão) viram vários eventos."""
    datas = [i for i, b in enumerate(blocos) if b[0] == "texto"
             and re.match(r"^\d{1,2}\s+de\s+[a-zçã]+\s+(?:de\s+)?\d{4}$", b[1].strip(), re.I)]
    capas = [i for i, b in enumerate(blocos) if b[0] == "texto" and _norm(b[1]) == "capa do evento"]
    if len(datas) < 2 or len(capas) < 2:
        return [_ler_um(blocos, ano_padrao)]
    topo = _ler_um(blocos[:capas[0]], ano_padrao)
    formatos = {}
    for b in blocos[:capas[0]]:
        m = b[0] == "texto" and re.match(r"^\d{1,2}/\d{1,2}\s*-\s*(.+?)\s*\((.+?)\)$", b[1].strip())
        if m:
            formatos[_norm(m.group(1))] = m.group(2).strip().title()
    cab = {"multi": True, "marca_capa": topo.get("marca_capa"), "marcas_cardapio": topo.get("marcas_cardapio"), "formatos": formatos}
    midias = next((b[2][0] for b in blocos if b[0] == "texto" and re.search(r"m[ií]dias", b[1], re.I) and b[2]), None)
    out = []
    for k, ini in enumerate(capas):
        fim = capas[k + 1] if k + 1 < len(capas) else len(blocos)
        d = _ler_um(blocos[ini:fim], ano_padrao, cab)
        d["midias"] = d["midias"] or midias
        d["deck_compartilhado"] = True
        out.append(d)
    return out


def ler_pptx(caminho, ano_padrao=None):
    return ler(blocos_pptx(caminho), ano_padrao)


def ler_texto(md, ano_padrao=None):
    return ler(blocos_texto(md), ano_padrao)
