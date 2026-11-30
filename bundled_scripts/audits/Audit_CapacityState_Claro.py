"""Capacidade LTE instalada e licenciada por eNodeB Claro."""
import sys

import pandas as pd

from audit_exports import write_audit_excel
from regras_claro import nome_municipio


def run(capacity_path, cells_path, output):
    license_columns = [
        "eNB", "capacityStateId", "description", "grantedCapacityLevel",
        "licensedCapacityLimitReached", "licenseState", "serviceState",
    ]
    licenses = pd.read_csv(capacity_path, sep="\t", encoding="ISO-8859-1",
                           usecols=license_columns, low_memory=False)
    licenses = licenses.loc[licenses["capacityStateId"].eq("CXC4012367")].copy()
    cells = pd.read_csv(cells_path, encoding="ISO-8859-1", low_memory=False,
                        usecols=["eNB", "CELL", "Regional", "UF", "dlChannelBandwidth"])
    cells = cells.drop_duplicates(["eNB", "CELL"]).copy()
    cells["MUNICIPIO"] = cells["UF"].map(nome_municipio)
    cells["Banda_Total_Utilizada_MHz"] = pd.to_numeric(cells["dlChannelBandwidth"]) / 1000
    bandwidth = cells.groupby("eNB")["Banda_Total_Utilizada_MHz"].sum(min_count=1)
    geography = cells.drop_duplicates("eNB").set_index("eNB")[["Regional", "UF", "MUNICIPIO"]]
    report = licenses.join(geography.join(bandwidth), on="eNB")
    report["Sobra_de_Licença_MHz"] = (
        pd.to_numeric(report["grantedCapacityLevel"], errors="coerce") * 5
        - report["Banda_Total_Utilizada_MHz"]
    )
    columns = ["Regional", "MUNICIPIO", "UF", *license_columns,
               "Banda_Total_Utilizada_MHz", "Sobra_de_Licença_MHz"]
    write_audit_excel(report[columns], output, index=False)


if __name__ == "__main__":
    run(*sys.argv[2:])
