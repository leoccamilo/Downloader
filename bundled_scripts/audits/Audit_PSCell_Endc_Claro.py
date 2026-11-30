"""Audit de parâmetros ENDC da Claro."""
import sys

import pandas as pd

from audit_exports import write_audit_excel
from regras_claro import municipio_serie


def read_disabled(path, columns, flag):
    frame = pd.read_csv(path, sep="\t", usecols=columns, encoding="ISO-8859-1",
                        low_memory=False, dtype={flag: "string"})
    return frame.loc[frame[flag].str.strip().str.casefold().isin(["false", "0"])].copy()


def run(gnb_path, enb_path, relations_path, output):
    usage = "endcDataUsageReportEnabled"
    gnb = read_disabled(gnb_path, ["eNB", "ManagedElement", "gNBId", usage], usage)
    gnb["eNB"] = gnb["eNB"].fillna(gnb["ManagedElement"])
    gnb["UF"] = municipio_serie(gnb["eNB"])
    enb = read_disabled(enb_path, ["UF", "eNB", usage], usage)
    allowed = "isEndcAllowed"
    relation_columns = ["Regional", "UF", "eNB", "EUtranCell", "Neighbor", "nRCellCUId",
                        allowed, "ExternalGNodeBFunction", "ExternalGUtranCell"]
    relations = read_disabled(relations_path, relation_columns, allowed).dropna(subset=["Neighbor"])
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        write_audit_excel(gnb[["UF", "eNB", "gNBId", usage]], writer,
                          sheet_name="GNBCUUPFunction", index=False)
        # Mesma ordem de colunas da aba ENBFUNC da Vivo.
        write_audit_excel(enb[["eNB", usage, "UF"]], writer, sheet_name="ENBFUNC", index=False)
        write_audit_excel(relations[relation_columns], writer, sheet_name=allowed, index=False)


if __name__ == "__main__":
    run(*sys.argv[2:])
