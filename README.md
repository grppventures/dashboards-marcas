# Dashboards de marca (relatórios de patrocínio)

Relatório online para cada marca patrocinadora acompanhar a temporada:
calendário de eventos, status de entrega, links do pós-evento e das fotos,
volume performado, volume × público e cruzamentos (formato de bar, produto em
destaque, local, mês, eventos recorrentes).

Os dados saem da planilha **[ACOMPANHAMENTO] Marca: …** de cada marca.

## Como funciona

```
template/index.html        página do dashboard (igual para todas as marcas)
jackdaniels/index.html     cópia do template para a marca
jackdaniels/data.json      dados da planilha (ou data.enc, se a marca tiver senha)
jackdaniels/marca.png      logo da marca (você sobe)
assets/trupe.png           logo da Trupe (você sobe, vale para todas)
scripts/publicar.py        lê a planilha e grava na pasta da marca
```

Link da marca: `https://grppventures.github.io/dashboards-marcas/jackdaniels/`

### Aberto ou com senha
- **Sem senha (padrão):** os dados ficam em `data.json`. Como o repositório é
  público, qualquer pessoa que achar o link ou o repositório vê os números e os
  links das pastas do Drive.
- **Com senha:** preencha `"senha"` da marca no `marcas.json`. O link continua
  limpo; a página pede a senha uma vez e os dados ficam cifrados (`data.enc`, AES-GCM).

## Logos

- **Trupe:** suba `assets/trupe.png` (ou `trupe.svg`). Vale para todos os dashboards.
- **Marca:** suba `<pasta-da-marca>/marca.png` (ex.: `jackdaniels/marca.png`; também aceita `marca.svg` / `marca.jpg`).

Se o arquivo não existir, o dashboard mostra um espaço reservado com o nome.
PNG com fundo transparente, até ~150 px de largura útil, fica melhor (o fundo é escuro).

## Colunas lidas da planilha

A linha de cabeçalho precisa ter **Evento** e **Data**. As demais são reconhecidas
pelo nome (sem diferenciar acento/maiúsculas): Marca, Local, PAX, Pós Evento,
Fotos, Formato, Volume Consumido UN, Volume Percapta, Destaques do Cardápio.
Os links das colunas *Pós Evento* e *Fotos* (link ou chip do Drive) viram botões.

### Aba SKUs (opcional)

Uma aba chamada **SKUs** na mesma planilha, uma linha por SKU por evento:

| Evento | Data | Grupo | SKU | Garrafas |
|---|---|---|---|---|
| Retronejo | 27/06 | Jack Daniel's | Jack Daniel's N7 | 160 |
| Lúcio | 29/08 | Outras marcas Brown-Forman | El Jimador | 104 |
| Retronejo | 27/06 | Bar players | Vodka | 592 |

Evento e Data precisam ser iguais aos da aba principal. O grupo com o nome da
marca aparece no botão "Por SKU"; os demais grupos entram em "Todos os SKUs do evento"
e no quadro "Garrafas por SKU" da aba Análises. Sem a aba, os botões não aparecem.

### Aba Perfil (opcional)

| Evento | Data | Faixa etária | Ticket médio (R$) | % Feminino | % Masculino |
|---|---|---|---|---|---|
| Retronejo | 27/06 | 20-30 | 367,73 | 58 | 42 |

Alimenta a seção "Perfil do público × consumo" da aba Insights (idade média =
ponto médio da faixa etária). Sem a aba, a seção não aparece.

### Cabeçalho do dashboard
Mostra eventos entregues, público, volume geral e o volume de até 4 SKUs, definidos
em `kpi_skus` no `marcas.json` (sem isso, usa os 4 SKUs de maior volume).
Garrafas de 1 L: volume em litros = garrafas; per capita em ml = litros × 1.000 ÷ público.

### Tipo de ativação (coluna na aba principal)
Coluna **Tipo de Ativação**: "Ativação completa" ou "Welcome Shot". Eventos de welcome shot
(experimentação, 1 a 2 caixas) entram no total entregue e na tabela, em bloco separado,
mas ficam fora de todos os cruzamentos, médias e insights. Linhas sem data são ignoradas
(servem para anotações abaixo da tabela).

Opcionais: **Status** (se preenchida, manda: "Entregue", "Agendado", "Em produção")
e **Observação**.

Sem coluna Status, o status é automático:
- data futura → **Agendado**
- data passada com link de pós-evento → **Entregue**
- data passada sem link de pós-evento → **Pós em produção**

“Por 1.000 pessoas” = garrafas ÷ público × 1.000 (mesma conta da coluna Volume Percapta).

## Atualizar os dados

**Automático:** o GitHub Actions roda todo dia às 07:17 e também pode ser
disparado na aba *Actions → Publicar dashboards de marca → Run workflow*.

Segredos do repositório (*Settings → Secrets and variables → Actions*):
- `MARCAS_CONFIG`: conteúdo do `marcas.json` (marcas, contratos, planilhas, pastas). Veja `marcas.exemplo.json`.
- `GCP_WIF_PROVIDER` e `GCP_SERVICE_ACCOUNT`: login no Google sem chave (mesma federação e conta leitora
  usadas pelo repositório de dashboards de festas). O provedor precisa aceitar este repositório, e a conta
  precisa ser leitora das planilhas, da planilha de estoque e do Drive compartilhado dos pós-eventos.
- `INGRESSE_CLIENT_ID`, `INGRESSE_CLIENT_SECRET`, `INGRESSE_ORG_ID`: os mesmos do repositório de festas.
  Trazem ingressos pagos e ticket médio; faixa etária e sexo continuam vindo do pós-evento.
- `MARCAS_SENHAS` (opcional): `{"slug-da-marca": "senha"}` para proteger um dashboard.

### De onde vem cada número
| Dado | Fonte |
|---|---|
| Lista de eventos | planilha de acompanhamento (JD, Smirnoff Ice) ou pasta de pós-eventos (Johnnie Walker) |
| Público, faixa etária, sexo, ticket | pós-evento (.pptx); ticket e público pagante também pela Ingresse |
| Consumo por SKU | fechamento da planilha de estoque (aba Fechamento Eventos); sem fechamento, o pós-evento |
| RTD, cerveja e destilados do bar | mesmo fechamento, com grupo e litragem da aba Validação de dados |
| Fotos | link "MÍDIAS CLICAR AQUI" do pós-evento (ou coluna Fotos da planilha) |
| Bar vendido (top bebidas, faturamento, fatia da marca) | DPEN: produtos vendidos da sessão do evento, guardados em `dados/dpen/<marca>.json` |

### Bar vendido · DPEN
A DPEN não tem API aberta. Para cada bar vendido, abra o evento no portal.dpen.com.br → Ver Sessão →
"Carregar Produtos Vendidos", copie a lista num arquivo texto (`PRODUTO|QTD|TOTAL`, uma por linha) e rode:
```bash
python scripts/dpen.py importar --marca diageo --evento "Boiler Deck" --data 2026-12-18 --arquivo boiler.txt
```
Só o resumo (top 5 por quantidade e por faturamento, faturamento total e da marca) vai para o repositório.

**Manual (no computador):**
```bash
pip install cryptography google-auth requests
export GOOGLE_APPLICATION_CREDENTIALS=conta-servico.json
python scripts/publicar.py --marca jack-daniels
git add -A && git commit -m "Atualiza" && git push
```

## Marcas com mais de um contrato (ex.: Diageo)

Link: `https://grppventures.github.io/dashboards-marcas/diageo/` — no topo, uma aba por contrato
(`?c=johnnie-walker`, `?c=smirnoff-ice`). Cada contrato no `marcas.json` diz de onde vêm os dados:

- `"fonte": {"tipo": "pasta", "pasta_id": "..."}`: cada pós-evento (.pptx ou Google Slides) da pasta vira
  um evento; um deck com várias capas (ex.: Campos do Jordão) vira vários eventos.
- `"fonte": {"tipo": "planilha", "planilha_id": "...", "decks": true}`: a planilha define os eventos e o
  volume; o pós-evento linkado em cada linha completa perfil do público, SKUs e mídias.
- Do pós-evento saem: público, faixa etária, ticket médio, % feminino/masculino, tabelas de consumo e o
  link "MÍDIAS CLICAR AQUI" (`scripts/posevento.py`). Nomes de SKU padronizados e tamanho de cada garrafa
  (para o per capita em ml) em `scripts/fontes.py` (CATALOGO).
- Outras chaves do contrato: `ignorar_skus`, `somente_skus`, `ml_padrao`, `unidade`, `kpi_skus` (com `regex`
  para somar famílias, ex. todas as Johnnie Walker), `sku_ref` (SKU de referência dos insights de idade), `logo`.
- A conta de serviço precisa ser **leitora do Drive compartilhado** onde estão os pós-eventos.
- Logos por contrato: `diageo/marca-johnnie-walker.png`, `diageo/marca-smirnoff-ice.png`.

## Nova marca

```bash
python scripts/publicar.py --nova-marca heineken "Heineken" <ID_DA_PLANILHA>            # aberto
python scripts/publicar.py --nova-marca heineken "Heineken" <ID_DA_PLANILHA> --senha xyz # com senha
python scripts/publicar.py --marca heineken
python scripts/publicar.py --links      # mostra os links
```
A pasta (e o final do link) é o slug sem hífen (`heineken/`); dá para trocar pelo campo `"caminho"`.
Depois, cole o `marcas.json` atualizado no segredo `MARCAS_CONFIG` e suba o logo em `heineken/marca.png`.

> `marcas.json` está no `.gitignore` e não deve ir para o repositório: ele pode ter senhas.
