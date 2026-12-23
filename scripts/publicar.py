#!/usr/bin/env python3
"""
Publica os dashboards de marca.

Para cada marca da configuração:
  1. lê a planilha de acompanhamento no Google Sheets (inclusive os links das células);
  2. monta o JSON do dashboard;
  3. grava os dados em <caminho>/ (ex.: jackdaniels/):
       - sem senha: <caminho>/data.json (aberto, qualquer um com o link vê);
       - com senha: <caminho>/data.enc (cifrado com AES-GCM; a página pede a senha);
  4. copia template/index.html para <caminho>/index.html.

Link da marca: https://grppventures.github.io/dashboards-marcas/<caminho>/
A configuração (marcas.json, no .gitignore, ou o segredo MARCAS_CONFIG do
GitHub Actions) guarda as senhas e nunca vai para o repositório.

Uso:
  python scripts/publicar.py                       # publica todas as marcas
  python scripts/publicar.py --marca jack-daniels  # publica uma marca
  python scripts/publicar.py --nova-marca heineken "Heineken" <ID_DA_PLANILHA> [--senha xyz]
  python scripts/publicar.py --links               # mostra o link de cada marca
  python scripts/publicar.py --marca x --grid-json resposta.json   # sem Google (teste)

Credenciais do Google (conta de serviço com acesso de leitura à planilha):
  variável GOOGLE_SA_JSON com o conteúdo do JSON, ou
  variável GOOGLE_APPLICATION_CREDENTIALS com o caminho do arquivo.
"""
import argparse
import base64
import datetime as dt
import json
import os
import re
import secrets
import shutil
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

RAIZ = Path(__file__).resolve().parent.parent
CONFIG_LOCAL = RAIZ / "marcas.json"
BASE_URL = os.environ.get("DASH_BASE_URL", "https://grppventures.github.io/dashboards-marcas")

# Cabeçalhos da planilha -> campo no JSON. A busca ignora acento, caixa e espaços.
COLUNAS = {
    "evento": ["evento"],
    "data": ["data"],
    "marca": ["marca"],
    "local": ["local"],
    "pax": ["pax", "publico"],
    "pos_evento": ["pos evento", "pos-evento", "relatorio"],
    "fotos": ["fotos", "midias"],
    "formato": ["formato"],
    "volume": ["volume consumido un", "volume consumido", "volume"],
    "percapta": ["volume percapta", "volume per capita", "percapta"],
    "destaque": ["destaques do cardapio", "destaque do cardapio", "destaque"],
    "status": ["status", "situacao"],
    "ativacao": ["tipo de ativacao", "ativacao", "tipo"],
    "observacao": ["observacao", "observacoes", "obs"],
}


# ---------------------------------------------------------------- utilidades
def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def numero(txt):
    """'4254' -> 4254 · '1.457' -> 1457 · '61,12' -> 61.12 · '' -> None"""
    if txt is None:
        return None
    if isinstance(txt, (int, float)):
        return txt
    t = str(txt).strip().replace("R$", "").replace(" ", "")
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


def data_iso(txt, ano):
    """'27/06' -> '2026-06-27' (usa o ano da configuração) · '27/06/2025' -> '2025-06-27'"""
    if not txt:
        return None
    m = re.match(r"^\s*(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", str(txt))
    if not m:
        return None
    d, mes, a = int(m.group(1)), int(m.group(2)), m.group(3)
    a = int(a) + (2000 if a and len(a) == 2 else 0) if a else int(ano)
    try:
        return dt.date(a, mes, d).isoformat()
    except ValueError:
        return None


def link_da_celula(cel):
    if cel.get("hyperlink"):
        return cel["hyperlink"]
    for run in cel.get("chipRuns") or []:
        uri = (run.get("chip") or {}).get("richLinkProperties", {}).get("uri")
        if uri:
            return uri
    for run in cel.get("textFormatRuns") or []:
        uri = ((run.get("format") or {}).get("link") or {}).get("uri")
        if uri:
            return uri
    return None


# ---------------------------------------------------------------- Google Sheets
CAMPOS_GRID = (
    "properties.title,sheets.properties.title,"
    "sheets.data.rowData.values(formattedValue,hyperlink,chipRuns,textFormatRuns.format.link)"
)


def ler_planilha(planilha_id, aba, extras=("SKUs", "Perfil")):
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession

    escopo = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
    if not (os.environ.get("GOOGLE_SA_JSON") or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")):
        import fontes
        s = fontes.sessao()
        cred = None
    elif os.environ.get("GOOGLE_SA_JSON"):
        cred = service_account.Credentials.from_service_account_info(
            json.loads(os.environ["GOOGLE_SA_JSON"]), scopes=escopo)
    else:
        cred = service_account.Credentials.from_service_account_file(
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"], scopes=escopo)
    if cred is not None:
        s = AuthorizedSession(cred)
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{planilha_id}"
    meta = s.get(url, params={"fields": "sheets.properties.title"}, timeout=60)
    if meta.status_code == 403:
        sys.exit(f"Sem acesso à planilha {planilha_id}. Compartilhe-a (leitor) com o e-mail da conta de serviço.")
    meta.raise_for_status()
    abas = [x["properties"]["title"] for x in meta.json()["sheets"]]
    principal = aba or abas[0]
    ranges = [f"'{principal}'"] + [f"'{x}'" for x in extras if x in abas and x != principal]
    r = s.get(url, params={"includeGridData": "true", "fields": CAMPOS_GRID, "ranges": ranges}, timeout=60)
    r.raise_for_status()
    return r.json()


def linhas_do_grid(resp, titulo=None):
    """Linhas de uma aba (pelo título; sem título = a primeira). Aceita a resposta
    da API ou a mesma resposta embrulhada em {"content": ...}."""
    if "content" in resp:
        resp = resp["content"]
    abas = resp["sheets"]
    if titulo is not None:
        abas = [x for x in abas if norm((x.get("properties") or {}).get("title")) == norm(titulo)]
    if not abas:
        return []
    linhas = []
    for bloco in abas[0].get("data", []):
        for row in bloco.get("rowData", []):
            linhas.append([{"t": (c.get("formattedValue") or "").strip(), "url": link_da_celula(c)}
                           for c in row.get("values", [])])
    return linhas


def eventos_da_planilha(linhas, ano, filtro_marca=None):
    # acha a linha de cabeçalho (a que tem "Evento" e "Data")
    cab_i, mapa = None, {}
    for i, row in enumerate(linhas):
        nomes = [norm(c["t"]) for c in row]
        if "evento" in nomes and "data" in nomes:
            cab_i = i
            for campo, aliases in COLUNAS.items():
                for j, n in enumerate(nomes):
                    if n in aliases and j not in mapa.values():
                        mapa[campo] = j
                        break
            break
    if cab_i is None:
        sys.exit("Não achei a linha de cabeçalho (precisa ter as colunas 'Evento' e 'Data').")

    def cel(row, campo):
        j = mapa.get(campo)
        return row[j] if j is not None and j < len(row) else {"t": "", "url": None}

    eventos = []
    for row in linhas[cab_i + 1:]:
        nome = cel(row, "evento")["t"]
        if not nome or not data_iso(cel(row, "data")["t"], ano):
            continue  # linhas sem data (anotações abaixo da tabela) não são eventos
        marca = cel(row, "marca")["t"]
        if filtro_marca and norm(marca) != norm(filtro_marca):
            continue
        pos, fotos = cel(row, "pos_evento"), cel(row, "fotos")
        eventos.append({
            "evento": nome,
            "data": data_iso(cel(row, "data")["t"], ano),
            "data_txt": cel(row, "data")["t"],
            "marca": marca,
            "local": cel(row, "local")["t"],
            "pax": numero(cel(row, "pax")["t"]),
            "formato": cel(row, "formato")["t"],
            "volume": numero(cel(row, "volume")["t"]),
            "percapta_planilha": numero(cel(row, "percapta")["t"]),
            "destaque": cel(row, "destaque")["t"],
            "status": cel(row, "status")["t"],
            "ativacao": cel(row, "ativacao")["t"],
            "observacao": cel(row, "observacao")["t"],
            "pos_evento": {"nome": pos["t"], "url": pos["url"]} if (pos["t"] or pos["url"]) else None,
            "fotos": {"nome": fotos["t"], "url": fotos["url"]} if fotos["url"] else None,
        })
    eventos.sort(key=lambda e: (e["data"] or "9999", e["evento"]))
    return eventos


def skus_da_planilha(linhas, ano):
    """Aba SKUs (formato longo): Evento | Data | Grupo | SKU | Garrafas.
    Devolve {(evento normalizado, data ISO): [{grupo, sku, garrafas}, ...]}."""
    cab_i, col = None, {}
    for i, row in enumerate(linhas):
        nomes = [norm(c["t"]) for c in row]
        if "evento" in nomes and "sku" in nomes:
            cab_i = i
            for campo, alias in (("evento", "evento"), ("data", "data"), ("grupo", "grupo"), ("sku", "sku"), ("garrafas", "garrafas")):
                if alias in nomes:
                    col[campo] = nomes.index(alias)
            break
    if cab_i is None or "garrafas" not in col:
        return {}
    out = {}
    for row in linhas[cab_i + 1:]:
        val = lambda k: row[col[k]]["t"] if k in col and col[k] < len(row) else ""
        ev, sku, g = val("evento"), val("sku"), numero(val("garrafas"))
        if not ev or not sku or g is None:
            continue
        chave = (norm(ev), data_iso(val("data"), ano))
        out.setdefault(chave, []).append({"grupo": val("grupo") or "Outros", "sku": sku, "garrafas": g})
    return out


def perfil_da_planilha(linhas, ano):
    """Aba Perfil: Evento | Data | Faixa etária | Ticket médio (R$) | % Feminino | % Masculino."""
    cab_i, col = None, {}
    for i, row in enumerate(linhas):
        nomes = [norm(c["t"]) for c in row]
        if "evento" in nomes and any(n.startswith("faixa") or n.startswith("ticket") for n in nomes):
            cab_i = i
            for j, n in enumerate(nomes):
                if len(n) > 30:  # notas/observações no cabeçalho não são colunas
                    continue
                k = ("evento" if n == "evento" else "data" if n == "data" else
                     "faixa" if n.startswith(("faixa", "idade")) else "ticket" if n.startswith("ticket") else
                     "fem" if "fem" in n else "masc" if "masc" in n else None)
                if k and k not in col:
                    col[k] = j
            break
    out = {}
    if cab_i is None:
        return out
    for row in linhas[cab_i + 1:]:
        val = lambda k: row[col[k]]["t"] if k in col and col[k] < len(row) else ""
        ev = val("evento")
        if not ev:
            continue
        idades = [int(x) for x in re.findall(r"\d{1,2}", val("faixa"))]
        p = {"faixa": val("faixa"), "ticket": numero(val("ticket")), "fem": numero(val("fem")), "masc": numero(val("masc"))}
        if len(idades) >= 2:
            p.update(idade_min=min(idades[:2]), idade_max=max(idades[:2]), idade_media=(idades[0] + idades[1]) / 2)
        out[(norm(ev), data_iso(val("data"), ano))] = p
    return out


# ---------------------------------------------------------------- publicação
def cifrar(payload: dict, chave_b64u: str) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    chave = base64.urlsafe_b64decode(chave_b64u + "=" * (-len(chave_b64u) % 4))
    iv = secrets.token_bytes(12)
    ct = AESGCM(chave).encrypt(iv, json.dumps(payload, ensure_ascii=False).encode(), None)
    return {"v": 1, "iv": b64u(iv), "ct": b64u(ct)}


PBKDF2_ITER = 250_000


def cifrar_com_senha(payload: dict, senha: str) -> dict:
    """Chave = PBKDF2-SHA256(senha, sal). A página deriva a mesma chave no navegador."""
    import hashlib
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    sal, iv = secrets.token_bytes(16), secrets.token_bytes(12)
    chave = hashlib.pbkdf2_hmac("sha256", senha.encode(), sal, PBKDF2_ITER, 32)
    ct = AESGCM(chave).encrypt(iv, json.dumps(payload, ensure_ascii=False).encode(), None)
    return {"v": 2, "kdf": "pbkdf2-sha256", "iter": PBKDF2_ITER, "salt": b64u(sal), "iv": b64u(iv), "ct": b64u(ct)}


def caminho(m):
    return (m.get("caminho") or re.sub(r"[^a-z0-9]", "", norm(m["slug"]))).strip("/")


def eventos_de_planilha(cfg, ano, grid=None):
    """Eventos de uma planilha de acompanhamento (+ abas SKUs e Perfil, se existirem)."""
    resp = grid if grid is not None else ler_planilha(cfg["planilha_id"], cfg.get("aba"))
    eventos = eventos_da_planilha(linhas_do_grid(resp, cfg.get("aba")), ano, cfg.get("filtro_marca"))
    skus = skus_da_planilha(linhas_do_grid(resp, "SKUs"), ano)
    perfil = perfil_da_planilha(linhas_do_grid(resp, "Perfil"), ano)
    for e in eventos:
        chave = (norm(e["evento"]), e["data"])
        e["skus"] = skus.get(chave, [])
        e["perfil"] = perfil.get(chave)
    return eventos


GRIDS_LOCAIS = {}  # (teste) id do contrato -> resposta salva da planilha
ESTOQUE_LOCAL = None  # (teste) pasta com fechamento.csv e validacao.csv
_ESTOQUE = {}


def base_estoque(cfg):
    """Fechamento do estoque (lido uma vez por execução)."""
    import estoque, fontes
    chave = cfg["planilha_id"]
    if chave not in _ESTOQUE:
        if ESTOQUE_LOCAL:
            _ESTOQUE[chave] = estoque.ler_csv_local(Path(ESTOQUE_LOCAL) / "fechamento.csv", Path(ESTOQUE_LOCAL) / "validacao.csv")
        else:
            _ESTOQUE[chave] = estoque.ler_planilha_estoque(fontes.sessao(), chave, cfg.get("aba_consumo", "Fechamento Eventos"),
                                                           cfg.get("aba_produtos", "Validação de dados"))
    return _ESTOQUE[chave]


def dados_contrato(c, ano, grid=None, estoque_cfg=None, marca=None):
    """Eventos e configuração de exibição de um contrato (ou de uma marca de contrato único)."""
    import fontes
    fonte = c.get("fonte") or {"tipo": "planilha", "planilha_id": c.get("planilha_id"), "aba": c.get("aba")}
    if fonte["tipo"] == "pasta":
        eventos = fontes.eventos_pasta(c, ano)
    else:
        if grid is None and GRIDS_LOCAIS.get(c.get("id")):
            grid = json.loads(Path(GRIDS_LOCAIS[c["id"]]).read_text())
        eventos = eventos_de_planilha({**fonte, "filtro_marca": c.get("filtro_marca")}, ano, grid)
        if fonte.get("decks"):
            eventos = fontes.completar_com_decks(eventos, c, ano)
    if c.get("ingresse", True):
        import ingresse
        eventos = ingresse.completar(eventos)
    estoque_cfg = c.get("estoque", estoque_cfg)
    if estoque_cfg and c.get("usar_estoque", True):
        eventos = fontes.aplicar_estoque(eventos, c, base_estoque(estoque_cfg))
    if marca:
        import dpen
        eventos = dpen.aplicar(eventos, marca)
    return {
        "id": c.get("id") or c.get("slug"), "nome": c["nome"], "cor": c.get("cor", "#c8892b"),
        "unidade": c.get("unidade", {"rotulo": "L", "nome": "garrafas de 1 L", "ml": 1000}),
        "grupo_principal": c.get("grupo_principal", c["nome"]),
        "kpi_skus": c.get("kpi_skus", []), "sku_ref": c.get("sku_ref"), "mercado": c.get("mercado"),
        "logo": c.get("logo"), "painel_mercado": c.get("painel_mercado"), "eventos": eventos,
    }


def publicar(m, grid=None):
    ano = m.get("ano", dt.date.today().year)
    payload = {
        "marca": {"nome": m["nome"], "cor": m.get("cor", "#c8892b"), "logo": m.get("logo")},
        "agencia": {"nome": m.get("agencia", "Trupe"), "instagram": m.get("instagram", "@trupe.ag")},
        "titulo": m.get("titulo", "Acompanhamento de patrocínio"),
        "periodo": m.get("periodo", ""),
        "ano": m.get("ano"),
        "atualizado_em": dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).isoformat(timespec="minutes"),
    }
    if m.get("contratos"):
        payload["contratos"] = [dados_contrato(c, ano, None, m.get("estoque"), m["slug"]) for c in m["contratos"]]
        n = sum(len(c["eventos"]) for c in payload["contratos"])
        resumo = " · ".join(f"{c['nome']} {len(c['eventos'])}" for c in payload["contratos"])
    else:
        unico = dados_contrato(m, ano, grid, m.get("estoque"), m["slug"])
        payload.update({k: v for k, v in unico.items() if k not in ("id", "nome", "cor")})
        payload["marca"]["cor"] = unico["cor"]
        n, resumo = len(unico["eventos"]), ""
    pasta = RAIZ / caminho(m)
    pasta.mkdir(parents=True, exist_ok=True)
    for velho in ("data.json", "data.enc"):
        (pasta / velho).unlink(missing_ok=True)
    if m.get("senha"):
        (pasta / "data.enc").write_text(json.dumps(cifrar_com_senha(payload, m["senha"])))
    elif m.get("chave"):  # modo antigo: chave no final do link, depois do "#"
        (pasta / "data.enc").write_text(json.dumps(cifrar(payload, m["chave"])))
    else:
        (pasta / "data.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1))
    shutil.copyfile(RAIZ / "template" / "index.html", pasta / "index.html")
    modo = "com senha" if m.get("senha") else "com chave no link" if m.get("chave") else "aberto"
    print(f"✓ {m['nome']}: {n} eventos{' (' + resumo + ')' if resumo else ''} → {caminho(m)}/ ({modo})")
    return payload




def carregar_config():
    """Segredo MARCAS_CONFIG (no GitHub Actions) ou marcas.json local (fora do git).
    Senhas também podem vir do segredo MARCAS_SENHAS = {"slug": "senha"}."""
    if os.environ.get("MARCAS_CONFIG"):
        cfg = json.loads(os.environ["MARCAS_CONFIG"])
    elif CONFIG_LOCAL.exists():
        cfg = json.loads(CONFIG_LOCAL.read_text())
    else:
        cfg = {"marcas": []}
    senhas = json.loads(os.environ.get("MARCAS_SENHAS") or "{}")
    for m in cfg["marcas"]:
        if senhas.get(m["slug"]):
            m["senha"] = senhas[m["slug"]]
    return cfg


def link(m):
    url = f"{BASE_URL}/{caminho(m)}/"
    if m.get("senha"):
        return f"{url}   (senha: {m['senha']})"
    return url + (f"#{m['chave']}" if m.get("chave") else "")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--marca", help="slug da marca (padrão: todas)")
    ap.add_argument("--grid-json", help="usar uma resposta salva do spreadsheets.get em vez de chamar o Google")
    ap.add_argument("--nova-marca", nargs=3, metavar=("SLUG", "NOME", "PLANILHA_ID"))
    ap.add_argument("--grid-contrato", action="append", default=[], metavar="ID=ARQUIVO", help="(teste) planilha salva de um contrato")
    ap.add_argument("--estoque-local", help="(teste) pasta com fechamento.csv e validacao.csv do estoque")
    ap.add_argument("--decks-locais", help="(teste) pasta com <id>.pptx/<id>.md em vez de baixar do Drive")
    ap.add_argument("--senha", help="com --nova-marca: protege o dashboard com esta senha")
    ap.add_argument("--links", action="store_true")
    a = ap.parse_args()

    cfg = carregar_config()
    if a.nova_marca:
        slug, nome, pid = a.nova_marca
        if any(x["slug"] == slug for x in cfg["marcas"]):
            sys.exit(f"Já existe a marca {slug}.")
        m = {"slug": slug, "nome": nome, "planilha_id": pid, "aba": None, "ano": dt.date.today().year,
             "cor": "#c8892b", "senha": a.senha}
        m["caminho"] = caminho(m)
        cfg["marcas"].append(m)
        CONFIG_LOCAL.write_text(json.dumps(cfg, ensure_ascii=False, indent=2))
        print(f"Marca criada em marcas.json. Pasta: {m['caminho']}/  Logo da marca: {m['caminho']}/marca.png")
        print("Lembre de atualizar o segredo MARCAS_CONFIG no GitHub com o novo marcas.json.")
        print("Link:", link(m))
        return
    marcas = [x for x in cfg["marcas"] if not a.marca or x["slug"] == a.marca]
    if not marcas:
        sys.exit("Nenhuma marca encontrada na configuração.")
    if a.links:
        for m in marcas:
            print(f"{m['nome']}: {link(m)}")
        return
    grid = json.loads(Path(a.grid_json).read_text()) if a.grid_json else None
    global ESTOQUE_LOCAL
    ESTOQUE_LOCAL = a.estoque_local
    for x in a.grid_contrato:
        k, v = x.split("=", 1)
        GRIDS_LOCAIS[k] = v
    if a.decks_locais:
        import fontes
        fontes.DECKS_LOCAIS = a.decks_locais
    for m in marcas:
        publicar(m, grid)


if __name__ == "__main__":
    main()
