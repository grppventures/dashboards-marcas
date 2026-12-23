"""
Fontes de dados por contrato (marcas com mais de um contrato, como a Diageo).

Cada contrato diz de onde vêm os eventos:
  - "pasta":    cada pós-evento (.pptx ou Google Slides) de uma pasta do Drive é um evento;
  - "planilha": a planilha de acompanhamento lista os eventos; o pós-evento linkado em cada linha
                completa perfil do público, SKUs e link de mídias.

Os pós-eventos são lidos com scripts/posevento.py. O resultado de cada deck fica em cache
(.cache/decks/<id>-<modificação>.json), então só decks novos ou alterados são baixados de novo.
"""
import json
import os
import re
import sys
from pathlib import Path

import posevento

RAIZ = Path(__file__).resolve().parent.parent
CACHE = RAIZ / ".cache" / "decks"

# ---------------------------------------------------------------- catálogo de SKUs
# (regex no nome que vem do deck, nome padronizado, categoria, ml por unidade)
# Volumes por garrafa usados para o per capita em ml. Ajuste aqui se o tamanho mudar.
CATALOGO = [
    (r"smirnoff ice.*(green|apple)", "Smirnoff Ice Green Apple", "RTD", 269),
    (r"smirnoff ice.*rasp", "Smirnoff Ice Raspberry", "RTD", 269),
    (r"smirnoff ice.*tropic", "Smirnoff Ice Tropical", "RTD", 269),
    (r"smirnoff ice", "Smirnoff Ice Original", "RTD", 269),
    (r"black label", "Johnnie Walker Black Label", "Whisky", 1000),
    (r"gold label", "Johnnie Walker Gold Label", "Whisky", 750),
    (r"blue label", "Johnnie Walker Blue Label", "Whisky", 750),
    (r"red label", "Johnnie Walker Red Label", "Whisky", 1000),
    (r"blonde", "Johnnie Walker Blonde", "Whisky", 750),
    (r"old parr", "Old Parr", "Whisky", 1000),
    (r"ketel", "Ketel One", "Vodka", 1000),
    (r"ciroc.*(red|berry)", "Cîroc Red Berry", "Vodka", 750),
    (r"ciroc", "Cîroc", "Vodka", 750),
    (r"^smirnoff|vodka smirnoff", "Smirnoff", "Vodka", 998),
    (r"tanqueray.*royale", "Tanqueray Royale", "Gin", 700),
    (r"tanqueray", "Tanqueray", "Gin", 750),
    (r"gordon", "Gordon's", "Gin", 750),
    (r"don julio.*1942", "Don Julio 1942", "Tequila", 750),
    (r"don julio", "Don Julio Blanco", "Tequila", 750),
]


def sku_padrao(nome):
    n = posevento._norm(re.sub(r"\(.*?\)", "", nome))  # tira "(ÁREA VIP)", "(PISTA)"
    for rx, padrao, cat, ml in CATALOGO:
        if re.search(rx, n):
            return padrao, cat, ml
    return nome.strip().title(), "Outros", None


# ---------------------------------------------------------------- Google Drive
_sessao = None


def sessao():
    global _sessao
    if _sessao is None:
        from google.oauth2 import service_account
        from google.auth.transport.requests import AuthorizedSession
        escopo = ["https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/spreadsheets.readonly"]
        if not (os.environ.get("GOOGLE_SA_JSON") or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")):
            import google.auth  # GitHub Actions com federação de identidade (sem chave), como no dashboards-festas
            cred, _ = google.auth.default(scopes=escopo)
            _sessao = AuthorizedSession(cred)
            return _sessao
        if os.environ.get("GOOGLE_SA_JSON"):
            cred = service_account.Credentials.from_service_account_info(json.loads(os.environ["GOOGLE_SA_JSON"]), scopes=escopo)
        elif os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
            cred = service_account.Credentials.from_service_account_file(os.environ["GOOGLE_APPLICATION_CREDENTIALS"], scopes=escopo)
        else:
            sys.exit("Faltam as credenciais do Google (GOOGLE_SA_JSON ou GOOGLE_APPLICATION_CREDENTIALS).")
        _sessao = AuthorizedSession(cred)
    return _sessao


def listar_pasta(pasta_id):
    if DECKS_LOCAIS:  # teste: <pasta>/<pasta_id>.json com a listagem salva
        return json.loads((Path(DECKS_LOCAIS) / f"{pasta_id}.json").read_text())
    arquivos, token = [], None
    while True:
        r = sessao().get("https://www.googleapis.com/drive/v3/files", params={
            "q": f"'{pasta_id}' in parents and trashed = false",
            "fields": "nextPageToken, files(id, name, mimeType, modifiedTime)",
            "supportsAllDrives": "true", "includeItemsFromAllDrives": "true", "pageSize": 200, "pageToken": token,
        }, timeout=60)
        r.raise_for_status()
        j = r.json()
        arquivos += j.get("files", [])
        token = j.get("nextPageToken")
        if not token:
            return arquivos


def metadados(arquivo_id):
    r = sessao().get(f"https://www.googleapis.com/drive/v3/files/{arquivo_id}",
                     params={"fields": "id, name, mimeType, modifiedTime", "supportsAllDrives": "true"}, timeout=60)
    r.raise_for_status()
    return r.json()


def baixar_pptx(arq, destino):
    if arq["mimeType"] == "application/vnd.google-apps.presentation":
        url = f"https://www.googleapis.com/drive/v3/files/{arq['id']}/export"
        params = {"mimeType": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}
    else:
        url = f"https://www.googleapis.com/drive/v3/files/{arq['id']}"
        params = {"alt": "media", "supportsAllDrives": "true"}
    with sessao().get(url, params=params, timeout=300, stream=True) as r:
        r.raise_for_status()
        with open(destino, "wb") as f:
            for parte in r.iter_content(1 << 20):
                f.write(parte)


# ---------------------------------------------------------------- leitura de decks (com cache)
DECKS_LOCAIS = None  # pasta com <id>.pptx / <id>.md, para rodar sem Google (testes)


def ler_deck(arq_id, ano, arq=None):
    """Lista de eventos do deck (normalmente um)."""
    if DECKS_LOCAIS:
        for ext in ("pptx", "md"):
            for p in Path(DECKS_LOCAIS).rglob(f"{arq_id}.{ext}"):
                return posevento.ler_pptx(p, ano) if ext == "pptx" else posevento.ler_texto(p.read_text(), ano)
        return None
    arq = arq or metadados(arq_id)
    CACHE.mkdir(parents=True, exist_ok=True)
    chave = CACHE / f"{arq_id}-{re.sub(r'[^0-9]', '', arq.get('modifiedTime', ''))}.json"
    if chave.exists():
        return json.loads(chave.read_text())
    tmp = CACHE / f"{arq_id}.pptx"
    baixar_pptx(arq, tmp)
    try:
        dados = posevento.ler_pptx(tmp, ano)
    finally:
        tmp.unlink(missing_ok=True)
    chave.write_text(json.dumps(dados, ensure_ascii=False))
    return dados


# ---------------------------------------------------------------- deck → evento do dashboard
def _skus(d, contrato):
    """Itens das tabelas de consumo, padronizados e filtrados para o contrato."""
    ignorar = contrato.get("ignorar_skus")
    grupo = contrato.get("grupo_principal", contrato["nome"])
    soma = {}
    for tab in d.get("consumo", []):
        if tab["tipo"] != "consumo":
            continue
        for it in tab["itens"]:
            nome, cat, ml = sku_padrao(it["sku"])
            if ignorar and re.search(ignorar, posevento._norm(nome)):
                continue
            if contrato.get("somente_skus") and not re.search(contrato["somente_skus"], posevento._norm(nome)):
                continue
            k = soma.setdefault(nome, {"grupo": grupo, "sku": nome, "categoria": cat, "ml": ml, "garrafas": 0})
            k["garrafas"] += it["qtd"]
    return list(soma.values())


def _perfil(d):
    if d.get("idade_media") is None and d.get("ticket") is None:
        return None
    return {k: d.get(k) for k in ("faixa", "ticket", "fem", "masc", "idade_min", "idade_max", "idade_media")}


def _litros(skus, padrao_ml=None):
    tot, ok = 0, True
    for s in skus:
        ml = s.get("ml") or padrao_ml
        if not ml:
            ok = False
            continue
        tot += s["garrafas"] * ml / 1000
    return round(tot, 1) if ok or tot else None


def _data_do_deck(d, arq):
    """Decks são copiados uns dos outros e às vezes a capa fica com a data antiga.
    Ordem de confiança: DD/MM no nome do arquivo > DD/MM no título > data por extenso na capa."""
    ano = (d.get("data") or "2026")[:4]
    if d.get("deck_compartilhado"):
        return d.get("data")
    m = re.search(r"(?<!\d)(\d{1,2})/(\d{1,2})(?!\d)", arq.get("name", ""))
    dm = (int(m.group(1)), int(m.group(2))) if m else tuple(d.get("dia_mes_titulo") or ()) or None
    if dm:
        return f"{ano}-{dm[1]:02d}-{dm[0]:02d}"
    return d.get("data")


def evento_de_deck(d, contrato, arq):
    d = {**d, "data": _data_do_deck(d, arq)}
    skus = _skus(d, contrato)
    return {
        "evento": d["evento"] or arq.get("name", "").split(" - ")[0], "data": d["data"], "data_txt": "",
        "marca": contrato["nome"], "local": d.get("local") or "", "pax": d.get("pax"),
        "formato": d.get("formato") or "", "volume": sum(s["garrafas"] for s in skus) or None,
        "litros": _litros(skus, contrato.get("ml_padrao")), "percapta_planilha": None,
        "destaque": "", "status": "", "ativacao": "", "observacao": "",
        "pos_evento": {"nome": arq.get("name", ""), "url": f"https://drive.google.com/file/d/{arq['id']}/view"},
        "fotos": {"nome": "Mídias", "url": d["midias"]} if d.get("midias") else None,
        "skus": skus, "perfil": _perfil(d), "deck_id": arq["id"],
    }


# ---------------------------------------------------------------- contratos
def eventos_pasta(contrato, ano, arquivos=None):
    """Cada deck da pasta é um evento (ou mais, se o deck tiver várias capas)."""
    arquivos = arquivos if arquivos is not None else listar_pasta(contrato["fonte"]["pasta_id"])
    decks = [a for a in arquivos if a["mimeType"].endswith("presentationml.presentation")
             or a["mimeType"] == "application/vnd.google-apps.presentation"]
    # o mesmo deck às vezes existe em .pptx e em Google Slides: fica só o .pptx
    nomes_pptx = {posevento._norm(re.sub(r"\.pptx$", "", a["name"])) for a in decks if a["name"].lower().endswith(".pptx")}
    decks = [a for a in decks if a["name"].lower().endswith(".pptx") or posevento._norm(a["name"]) not in nomes_pptx]
    eventos = []
    for arq in decks:
        lidos = ler_deck(arq["id"], ano, arq)
        if not lidos:
            print(f"  ! não consegui ler {arq['name']}")
            continue
        for d in lidos:
            if not d.get("data"):
                print(f"  ! {arq['name']}: sem data, ignorado")
                continue
            eventos.append(evento_de_deck(d, contrato, arq))
    eventos.sort(key=lambda e: (e["data"], e["evento"]))
    return eventos


def completar_com_decks(eventos, contrato, ano):
    """Eventos vindos da planilha: o deck linkado completa perfil, SKUs e mídias."""
    for e in eventos:
        url = (e.get("pos_evento") or {}).get("url") or ""
        m = re.search(r"/d/([\w-]+)", url)
        if not m:
            continue
        arq = {"id": m.group(1), "name": (e.get("pos_evento") or {}).get("nome", "")}
        try:
            lidos = ler_deck(arq["id"], ano, None if DECKS_LOCAIS else metadados(arq["id"]))
        except Exception as erro:  # deck sem acesso: segue com o que a planilha tem
            print(f"  ! {e['evento']}: não li o pós-evento ({erro})")
            continue
        if not lidos:
            continue
        d = lidos[0] if len(lidos) == 1 else next((x for x in lidos if x.get("data") == e.get("data")), lidos[0])
        if not e.get("skus"):
            e["skus"] = _skus(d, contrato)
        if not e.get("perfil"):
            e["perfil"] = _perfil(d)
        if not e.get("fotos") and d.get("midias"):
            e["fotos"] = {"nome": "Mídias", "url": d["midias"]}
        e["deck_id"] = arq["id"]
    for e in eventos:
        soma = sum(s["garrafas"] for s in e.get("skus") or [])
        if e.get("skus") and e.get("volume") and soma != e["volume"]:
            print(f"  ! {e['evento']} {e['data']}: planilha diz {e['volume']}, pós-evento soma {soma} (vale a planilha)")
            e["divergencia"] = {"planilha": e["volume"], "pos_evento": soma}
    for e in eventos:
        if e.get("divergencia") and e.get("volume") and contrato.get("ml_padrao"):
            e["litros"] = round(e["volume"] * contrato["ml_padrao"] / 1000, 1)
        elif e.get("skus"):
            ml = contrato.get("ml_padrao")
            e["litros"] = _litros(e["skus"], ml)
        elif e.get("volume") and contrato.get("ml_padrao"):
            e["litros"] = round(e["volume"] * contrato["ml_padrao"] / 1000, 1)
    return eventos


# ---------------------------------------------------------------- estoque (consumo real)
def aplicar_estoque(eventos, contrato, base):
    """Liga cada evento ao fechamento do estoque: mercado do bar (RTD, cerveja, destilados) e,
    se o contrato pedir ("skus_do_estoque"), os SKUs da marca com a litragem do cadastro."""
    import estoque
    rx = contrato.get("somente_skus")
    sem = []
    for e in eventos:
        ev = estoque.achar_evento(base, e["evento"], e.get("data"))
        r = estoque.resumo(base, ev, rx)
        if not r:
            sem.append(e["evento"])
            continue
        e["mercado"] = {k: r[k] for k in ("evento_estoque", "rtd", "cerveja", "destilados")}
        if contrato.get("skus_do_estoque") and r["marca"]:
            soma = {}
            for it in r["marca"]:
                nome, cat, ml = sku_padrao(it["produto"])
                k = soma.setdefault(nome, {"grupo": contrato.get("grupo_principal", contrato["nome"]), "sku": nome,
                                           "categoria": cat, "ml": it["ml"] or ml, "garrafas": 0})
                k["garrafas"] += it["un"]
            for k in soma.values():
                k["garrafas"] = round(k["garrafas"])
            novos = list(soma.values())
            tot = sum(k["garrafas"] for k in novos)
            if e.get("volume") and abs(tot - e["volume"]) > 0.03 * e["volume"]:
                print(f"  ! {e['evento']} {e['data']}: informado {e['volume']} × estoque {tot} (vale o estoque)")
            if e.get("volume") and tot != e["volume"]:
                e["volume_informado"] = e["volume"]
            e["skus"] = novos
            e["volume"] = tot
            e.pop("divergencia", None)
            e["litros"] = _litros(novos, contrato.get("ml_padrao"))
    if sem:
        print(f"  · sem fechamento de estoque: {', '.join(sem)}")
    return eventos
