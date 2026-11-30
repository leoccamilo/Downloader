"""Missing TermPointToENB 4G -> 4G entre eNodeBs do mesmo site fisico da Claro PR.

Mesmo conceito, arquivo e colunas do Missing_TermpointToENB_4G_4G.ipynb da Vivo: todo
par de nos LTE diferentes do mesmo site precisa de um TermPointToENB ENABLED; o que
falta sai com o IP de X2 do no alvo e o PLMN, e com o estado do TermPoint quando ele
existe mas nao esta ENABLED. So muda a regra da rede (skill claro-rede-pr):

- site = nome da celula ate o 1o '_' (Vivo: MID(eNB, 2, 3) + UF);
- PLMN 330/110 com mnclength 3 (Vivo: 724/11, 2);
- o no alvo do TermPoint sai dos ATRIBUTOS do ExternalENodeBFunction (PLMN + eNBId),
  nunca do texto do id (o rotulo pode mentir);
- IP de X2 do LTE: Router LTE_S1, depois LTE e LTE_850 (regras_claro.ROTEADORES_X2_LTE,
  medido na rede). Vivo: LTE_X2, depois LTE_OAM.

    python Missing_TermPointToENB_Claro.py claro <EUtranCell_TDD_FDD.csv> <TermPointToENB.txt>
        <ExternalENodeBFunction.txt> <AddressIPv4.txt> <saida.xlsx>
"""
import sys

import pandas as pd

from audit_exports import write_audit_excel
import regras_claro as rc

COLUNAS = ['Regional', 'UF', 'MUNICIPIO', 'eNB_src', 'CGI_src', 'Tipo_src', 'Site', 'CGI_tgt',
           'Tipo_tgt', 'IP_address', 'Router', 'PLMN', 'operationalState_ancora', 'TermPointToENBId']


def read_table(path, columns, sep="\t"):
    wanted = set(columns)
    return pd.read_csv(path, sep=sep, encoding="ISO-8859-1", dtype="string",
                       usecols=lambda c: c in wanted, low_memory=False)


def _coalesce(df, *names):
    out = pd.Series(pd.NA, index=df.index, dtype="string")
    for n in names:
        if n in df:
            out = out.fillna(df[n])
    return out


def run(cells_path, termpoints_path, externals_path, addresses_path, output):
    # Um registro por no e Tipo (FDD/TDD), como o notebook da Vivo.
    cells = read_table(cells_path, ["eNB", "eNBId", "CELL", "CGI", "Tipo"], sep=",")
    cells = cells.dropna(subset=["eNB", "CELL", "CGI"])
    cells = cells.loc[cells["CGI"].str.startswith(rc.MCCMNC + "-")].copy()
    cells["Site"] = rc.site_da_celula_serie(cells["CELL"], cells["eNB"])
    cells["UF"] = rc.municipio_serie(cells["eNB"])
    cells["MUNICIPIO"] = cells["UF"].map(rc.nome_municipio)
    cells["CGI"] = cells["CGI"].str.rsplit("-", n=1).str[0]  # 330110-<eNBId>
    nodes = cells[["UF", "MUNICIPIO", "eNB", "CGI", "Tipo", "Site"]].drop_duplicates()

    pares = nodes.merge(nodes, on=["UF", "Site"], suffixes=("_src", "_tgt"))
    pares = pares.loc[pares["eNB_src"].ne(pares["eNB_tgt"])]
    pares = pares.drop_duplicates(subset=["UF", "eNB_src", "CGI_src", "eNB_tgt", "CGI_tgt"])

    # TermPoint -> no alvo pelos atributos do ExternalENodeBFunction.
    tp = read_table(termpoints_path, ["eNB", "ManagedElement", "ExternalENodeBFunction",
                                      "termPointToENBId", "TermPointToENBId", "operationalState"])
    tp["eNB"] = _coalesce(tp, "eNB", "ManagedElement")
    tp["TermPointToENBId"] = _coalesce(tp, "termPointToENBId", "TermPointToENBId")
    ext = read_table(externals_path, ["eNB", "ManagedElement", "ExternalENodeBFunctionId",
                                      "externalENodeBFunctionId", "eNodeBPlmnId_mcc",
                                      "eNodeBPlmnId_mnc", "eNodeBPlmnId_mncLength", "eNBId"])
    ext["eNB"] = _coalesce(ext, "eNB", "ManagedElement")
    ext["ExternalENodeBFunction"] = _coalesce(ext, "externalENodeBFunctionId", "ExternalENodeBFunctionId")
    plmn = (ext["eNodeBPlmnId_mcc"].eq(rc.MCC) & ext["eNodeBPlmnId_mnc"].eq(rc.MNC)
            & ext["eNodeBPlmnId_mncLength"].eq(str(rc.MNC_LENGTH)))
    ext = ext.loc[plmn].dropna(subset=["eNB", "ExternalENodeBFunction", "eNBId"])
    ext = ext[["eNB", "ExternalENodeBFunction", "eNBId"]].drop_duplicates()
    # External ambiguo nunca define o alvo.
    ext = ext.loc[~ext.duplicated(["eNB", "ExternalENodeBFunction"], keep=False)]
    tp = tp.merge(ext, on=["eNB", "ExternalENodeBFunction"], how="inner", validate="many_to_one")
    tp["CGI_tgt"] = rc.MCCMNC + "-" + tp["eNBId"]
    tp["_enabled"] = tp["operationalState"].fillna("").str.strip().str.upper().isin(["ENABLED", "1"])
    tp = tp.sort_values("_enabled", ascending=False).drop_duplicates(["eNB", "CGI_tgt"])
    tp = tp.rename(columns={"eNB": "eNB_src", "operationalState": "operationalState_ancora"})

    missing = pares.merge(tp[["eNB_src", "CGI_tgt", "_enabled", "operationalState_ancora", "TermPointToENBId"]],
                          on=["eNB_src", "CGI_tgt"], how="left", validate="many_to_one")
    missing = missing.loc[~missing["_enabled"].eq(True)].copy()

    ip = read_table(addresses_path, ["eNB", "RouterId", "IP_address"])
    ip = rc.ip_x2_por_no(ip, roteadores=rc.ROTEADORES_X2_LTE)
    ip = ip.rename(columns={"eNB": "eNB_tgt", "RouterId": "Router"})[["eNB_tgt", "IP_address", "Router"]]
    missing = missing.merge(ip, on="eNB_tgt", how="left")
    missing["PLMN"] = f"mcc={rc.MCC},mnc={rc.MNC},mnclength={rc.MNC_LENGTH}"
    missing["Regional"] = missing["UF"].map(rc.regiao)
    missing = missing.rename(columns={"MUNICIPIO_src": "MUNICIPIO"})
    write_audit_excel(missing[COLUNAS], output, index=False)
    print(f"Missing TermPointToENB: {len(missing):,}", flush=True)


if __name__ == "__main__":
    run(*sys.argv[2:])
