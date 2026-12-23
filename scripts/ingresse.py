"""
Público pagante e ticket médio pela API Partner Reports da Ingresse (mesma integração do
repositório dashboards-festas). Só números agregados saem daqui: nenhum dado de comprador.

Segredos do GitHub: INGRESSE_CLIENT_ID, INGRESSE_CLIENT_SECRET e INGRESSE_ORG_ID.
Faixa etária e sexo NÃO vêm por esta API; continuam saindo do pós-evento.
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from posevento import _norm

AUTH_HOST = os.environ.get("INGRESSE_AUTH_HOST", "https://auth.prod.ingresse.com")
API_HOST = os.environ.get("INGRESSE_API_HOST", "https://apigw-partner-bff.prod.ingresse.com")
ORG_ID = os.environ.get("INGRESSE_ORG_ID", "")  # segredo do GitHub
UA = "dashboards-marcas/1.0 (grppventures; +https://github.com/grppventures)"
_token = None
_eventos = None


def configurada():
    return bool(os.environ.get("INGRESSE_CLIENT_ID") and os.environ.get("INGRESSE_CLIENT_SECRET") and ORG_ID)


def _http(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def _tok():
    global _token
    if _token and _token[1] > time.time() + 60:
        return _token[0]
    corpo = urllib.parse.urlencode({"grant_type": "client_credentials",
                                    "client_id": os.environ["INGRESSE_CLIENT_ID"],
                                    "client_secret": os.environ["INGRESSE_CLIENT_SECRET"]}).encode()
    r = _http(f"{AUTH_HOST}/realms/ingresse/protocol/openid-connect/token", corpo, {"Content-Type": "application/x-www-form-urlencoded"})
    _token = (r["access_token"], time.time() + int(r.get("expires_in", 300)))
    return _token[0]


def _get(path, params):
    qs = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    return _http(f"{API_HOST}{path}?{qs}", headers={"Authorization": f"Bearer {_tok()}", "Accept": "application/json"})


def eventos():
    global _eventos
    if _eventos is None:
        lista, page = [], 1
        while True:
            r = _get(f"/v1/reports/organizations/{ORG_ID}/events", {"page": page, "page_size": 200})
            lista += r.get("items", [])
            if not r.get("items") or len(lista) >= r.get("total", 0):
                break
            page += 1
        _eventos = lista
    return _eventos


def achar(nome, data_iso):
    """Evento da Ingresse com nome parecido e sessão na mesma data."""
    alvo = _norm(nome)
    cands = []
    for e in eventos():
        datas = [d.get("date", "")[:10] for d in e.get("dates") or []]
        if data_iso in datas and (alvo in _norm(e.get("title", "")) or _norm(e.get("title", "")) in alvo):
            cands.append(e)
    return cands[0] if len(cands) == 1 else None


def resumo(evento):
    """Ingressos pagos e ticket médio (pedidos com status pago; cortesias fora do ticket)."""
    qtd = receita = 0
    cursor = None
    path = f"/v1/reports/organizations/{ORG_ID}/events/{evento['id']}/orders"
    while True:
        r = _get(path, {"limit": 200, "cursor": cursor})
        for o in r.get("items", []):
            if (o.get("order_status") or "").upper() != "COMPLETED" or (o.get("payment_status") or "").upper() == "FREE":
                continue
            for it in o.get("items") or []:
                qtd += it.get("item_quantity") or 0
                receita += (it.get("item_total_value") or 0) / 100
        cursor = r.get("next_cursor")
        if not r.get("has_more") or not cursor:
            break
    return {"ingressos_pagos": qtd, "ticket_medio": round(receita / qtd, 2) if qtd else None}


def completar(eventos_dash):
    """Preenche ticket médio (e público, se faltar) dos eventos que a Ingresse encontrar."""
    if not configurada():
        return eventos_dash
    try:
        eventos()
    except (urllib.error.URLError, KeyError) as erro:
        print(f"  ! Ingresse indisponível: {erro}")
        return eventos_dash
    for e in eventos_dash:
        ev = achar(e["evento"], e.get("data"))
        if not ev:
            continue
        try:
            r = resumo(ev)
        except urllib.error.URLError as erro:
            print(f"  ! Ingresse {e['evento']}: {erro}")
            continue
        e["ingresse"] = r
        p = e.get("perfil") or {}
        if p.get("ticket") is None and r["ticket_medio"]:
            e["perfil"] = {**p, "ticket": r["ticket_medio"]}
        if not e.get("pax") and r["ingressos_pagos"]:
            e["pax"] = r["ingressos_pagos"]
    return eventos_dash
