"""TermPointToGNB — distância entre o eNB de origem e o gNB alvo, Claro PR.

Mesmo cálculo, arquivo e colunas do TermpointToGNB_Distancia.ipynb da Vivo:
coordenada da origem = site do eNB no cellref LTE; coordenada do alvo = cellref_5g
pelo GNodeBID igual ao termPointToGNB_gNBId; distância haversine em km (2 casas).
Nada de classificar, sugerir deleção ou estimar alvo — o relatório só mede.

Só muda a regra da rede (skill claro-rede-pr):
- site do nó = nome até o 1º '_' (CAR1028_2 -> CAR1028). Vivo: MID(eNB, 2, 3) + UF;
- sem o filtro da Vivo de Âncora iniciada por 'T' (DSS): na Claro 'T' é inicial de
  município (TRU, TBA, TAL);
- Regional = região operacional; UF = município (3 letras); MUNICIPIO = nome.
- O cellref LTE da Claro é o EUtranCell_TDD_FDD.csv da pasta Cellref.

Versão anterior (até 30/11/2026) era o "Distance Report" do MoB, com classificação
LIXO/VALIDAR, troca de gNB ID deduzida por IP e corte de 100 km — removida a pedido
do usuário: o audit da Vivo no Downloader só calcula a distância.

    python Audit_TermPointToGNB_Distance_Claro.py claro <5G_TermPointToGNB.txt> \
        <EUtranCell_TDD_FDD.csv> <cellref_5g.xlsx> <saida.xlsx>
"""
import sys

import pandas as pd
from haversine import haversine, Unit

import regras_claro as rc

# Colunas do pós-processamento que não vão para relatório (decisão de 15/10/2026).
_COLUNAS_INTERNAS_CLARO = ["gNBId_tgt", "Fonte_alvo"]


def calculate_distance(row):
    coords = [row["Latitude_src"], row["Longitude_src"], row["Latitude_tgt"], row["Longitude_tgt"]]
    if any(pd.isna(v) for v in coords):
        return None
    return haversine((row["Latitude_src"], row["Longitude_src"]),
                     (row["Latitude_tgt"], row["Longitude_tgt"]), unit=Unit.KILOMETERS)


def run(termpoints_path, lte_cellref_path, nr_cellref_path, output):
    df = pd.read_csv(termpoints_path, sep="\t", encoding="ISO-8859-1", low_memory=False)
    df = df.drop(columns=[c for c in _COLUNAS_INTERNAS_CLARO if c in df.columns])
    df["Aux_LTE"] = rc.site_do_no_serie(df["eNB"].astype(str))

    # cellref LTE: coordenada da origem pelo site do eNB
    cellref = pd.read_csv(lte_cellref_path, encoding="ISO-8859-1", low_memory=False,
                          usecols=["MUNICIPIO", "eNB", "eNBId", "Longitude", "Latitude"])
    cellref = cellref.rename(columns={"MUNICIPIO": "CLUSTER", "eNB": "SiteID", "eNBId": "eNodeB_ID"})
    cellref = cellref[["CLUSTER", "SiteID", "eNodeB_ID", "Longitude", "Latitude"]].drop_duplicates()
    cellref["Aux_LTE"] = rc.site_do_no_serie(cellref["SiteID"].astype(str))
    df1 = pd.merge(df, cellref, on=["Aux_LTE"], how="left")
    df1 = df1.rename(columns={"Latitude": "Latitude_src", "Longitude": "Longitude_src"})
    df1 = df1.drop(columns=["SiteID", "eNodeB_ID"]).drop_duplicates(subset=["UF", "eNB", "termPointToGNB_gNBId"])

    # cellref_5g: coordenada do alvo pelo gNodeB ID do TermPoint
    nr = pd.read_excel(nr_cellref_path, usecols=["SiteID", "GNodeBID", "Longitude", "Latitude"])
    nr = nr[["SiteID", "GNodeBID", "Longitude", "Latitude"]].drop_duplicates()
    df1["termPointToGNB_gNBId"] = pd.to_numeric(df1["termPointToGNB_gNBId"], errors="coerce").astype("Int64")
    nr["GNodeBID"] = pd.to_numeric(nr["GNodeBID"], errors="coerce").astype("Int64")
    df2 = pd.merge(df1, nr, left_on=["termPointToGNB_gNBId"], right_on=["GNodeBID"], how="left")
    df2 = df2.drop_duplicates(subset=["UF", "eNB", "termPointToGNB_gNBId"])
    df2 = df2.rename(columns={"Latitude": "Latitude_tgt", "Longitude": "Longitude_tgt"})
    df2 = df2.drop(columns=["Aux_LTE", "SiteID", "GNodeBID"])

    df2["Distancia"] = df2.apply(calculate_distance, axis=1).astype(float).round(2)

    # Regional e MUNICIPIO nas posições do relatório da Vivo
    df2["Regional"] = df2["UF"].map(rc.regiao)
    colunas = [c for c in df2.columns if c not in ("Regional", "CLUSTER")]
    colunas.insert(2, "Regional")
    colunas.insert(4, "CLUSTER")
    df2 = df2[colunas].rename(columns={"CLUSTER": "MUNICIPIO"})
    df2.to_excel(output, index=False)
    print(f"TermPointToGNB: {len(df2):,} | com distância: {int(df2['Distancia'].notna().sum()):,}", flush=True)
    print("TermPointToGNB_Distancia, Done", flush=True)


if __name__ == "__main__":
    run(*sys.argv[2:])
