"""Relações de frequência LTE ausentes entre células ativas do mesmo site Claro.

Mesmo arquivo e colunas do Missing_EUtranFreqRelation_4G_4G.ipynb da Vivo. A Vivo
cobra as frequências do mesmo eNB; na Claro um site tem vários nós (_1, _2) e a TDD
costuma ficar em nó separado, então o "co-site" é o site físico do nome da célula.
"""
import sys

import pandas as pd

from audit_exports import write_audit_excel
from regras_claro import nome_municipio, site_da_celula_serie


def resolve_lte_frequencies(cells, relations_path, frequencies_path):
    relations = pd.read_csv(relations_path, sep="\t", encoding="ISO-8859-1", dtype="string",
                            usecols=["eNB", "EUtranCell", "ENodeBFunction", "eutranFrequencyRef"])
    relations = relations.loc[relations["ENodeBFunction"].notna()].rename(columns={"EUtranCell": "CELL"})
    relations = relations.merge(cells[["eNB", "CELL"]].drop_duplicates(), on=["eNB", "CELL"])
    relations["EUtranFrequencyId"] = relations["eutranFrequencyRef"].str.extract(
        r"(?:^|,)(?:vsData)?EUtranFrequency=([^,]+)", expand=False,
    )
    frequencies = pd.read_csv(frequencies_path, sep="\t", encoding="ISO-8859-1", dtype="string",
                              usecols=["eNB", "ENodeBFunction", "EUtranFrequencyId", "eUtranFrequencyId", "arfcnValueEUtranDl"])
    frequencies["EUtranFrequencyId"] = frequencies["EUtranFrequencyId"].fillna(frequencies.pop("eUtranFrequencyId"))
    freq_keys = ["eNB", "ENodeBFunction", "EUtranFrequencyId"]
    frequencies = frequencies.dropna(subset=freq_keys).drop_duplicates()
    frequencies["arfcnValueEUtranDl"] = pd.to_numeric(frequencies["arfcnValueEUtranDl"], errors="coerce").astype("Int64")
    resolved = relations.merge(frequencies, on=freq_keys, how="left", validate="many_to_one")
    resolved["earfcndl"] = resolved["arfcnValueEUtranDl"]
    unresolved = resolved["earfcndl"].isna()
    if unresolved.any():
        raise ValueError(f"{int(unresolved.sum())} relações LTE com EUtranFrequency sem EARFCN resolvido.")
    return resolved, frequencies


def run(cells_path, relations_path, frequencies_path, output):
    cell_columns = ["Regional", "UF", "eNB", "CELL", "earfcndl",
                    "administrativeState", "operationalState"]
    cells = pd.read_csv(cells_path, encoding="ISO-8859-1", usecols=cell_columns)
    cells = cells.loc[cells["administrativeState"].eq("UNLOCKED")
                      & cells["operationalState"].eq("ENABLED")].copy()
    cells["earfcndl"] = pd.to_numeric(cells["earfcndl"], errors="coerce").astype("Int64")
    cells["Site"] = site_da_celula_serie(cells["CELL"], cells["eNB"])
    cells = cells.dropna(subset=["earfcndl"]).loc[lambda df: df["Site"].ne("")]
    keys = ["eNB", "CELL"]
    expected = cells.drop(columns="earfcndl").merge(
        cells[["Site", "earfcndl"]].drop_duplicates(), on="Site",
    )

    resolved, _ = resolve_lte_frequencies(cells, relations_path, frequencies_path)
    comparison = keys + ["earfcndl"]
    joined = expected.merge(resolved[comparison].drop_duplicates(), how="left", on=comparison, indicator=True)
    missing = joined.loc[joined["_merge"].eq("left_only")].copy()
    missing["MUNICIPIO"] = missing["UF"].map(nome_municipio)
    # Colunas do relatorio da Vivo; earfcndl_EUtranFreqRelation sai vazia como la
    # (e a frequencia da relacao que nao existe).
    missing["earfcndl_EUtranFreqRelation"] = pd.NA
    order = ["Regional", "UF", "MUNICIPIO", "eNB", "CELL", "earfcndl"]
    missing = missing[order + ["earfcndl_EUtranFreqRelation"]].drop_duplicates().sort_values(order)
    write_audit_excel(missing, output, index=False)


if __name__ == "__main__":
    run(*sys.argv[2:])
