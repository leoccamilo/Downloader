"""Audit TermPoint IPv4 addresses against AddressIPv4 NR_X2 references."""
from pathlib import Path
import sys

import pandas as pd
import regras_claro as rc


CAMILO = Path("C:/Camilo")
PROCESSED = Path("C:/Dumps/LTE_Total")
OUTPUT = Path("C:/Vivo Reports/5G/5G Mobilidade")


def read_tsv(path):
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(path, sep="\t", encoding=encoding, low_memory=False)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Could not read {path}")


def keep(frame, columns):
    return frame.reindex(columns=[column for column in columns if column in frame.columns]).drop_duplicates()


def incorrect(frame, references, node_column, ip_column, operator):
    keys = [] if operator == "claro" else ["UF"]
    joined = frame.merge(references, left_on=[*keys, node_column], right_on=[*keys, "eNB"], how="inner")
    return joined.loc[joined[ip_column].fillna("").astype(str).ne(joined["IP_address"].fillna("").astype(str))].copy()


def main():
    if len(sys.argv) > 1:
        operator, addresses_path, gnodeb_path, gnb_path, output = sys.argv[1:]
    else:
        operator, addresses_path = "vivo", PROCESSED / "AddressIPv4.txt"
        gnodeb_path, gnb_path = CAMILO / "5G_TermPointToGNodeB.txt", CAMILO / "5G_TermPointToGNB.txt"
        output = OUTPUT / "Audit_IPAddress.xlsx"
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    addresses = read_tsv(addresses_path)
    required = {"eNB", "IP_address", "RouterId"} if operator == "claro" else {"UF", "eNB", "IP_address", "Router"}
    if absent := required.difference(addresses.columns):
        raise ValueError("AddressIPv4 missing columns: " + ", ".join(sorted(absent)))
    if operator == "claro":
        references = rc.ip_x2_por_no(addresses)[["eNB", "IP_address"]]
    else:
        references = addresses.loc[addresses["Router"].astype(str).str.strip().eq("NR_X2"), ["UF", "eNB", "IP_address"]]
    gnodeb = read_tsv(gnodeb_path)
    gnb = read_tsv(gnb_path).rename(columns={"ipAddress": "ipv4Address"})
    bad_gnodeb = incorrect(gnodeb, references, "Ancora", "ipv4Address", operator).rename(columns={"ipv4Address": "ipv4Address_atual", "IP_address": "ipv4Address_sugerido"})
    bad_gnb = incorrect(gnb, references, "Ancora", "ipv4Address", operator).rename(columns={"ipv4Address": "ipv4Address_atual", "IP_address": "ipv4Address_sugerido", "eNB_x": "eNB"})
    gnodeb_columns = ["Regional", "MO", "UF", "gNB", "termPointToGNodeB", "ExternalGNBCUCPFunction", "Ancora", "administrativeState", "availabilityStatus", "ipv4Address_atual", "ipv6Address", "operationalState", "termPointToGNodeBId", "usedIpAddress", "usedPLMNId_mcc", "usedPLMNId_mnc", "eNB", "ipv4Address_sugerido"]
    gnb_columns = ["UF", "eNB", "Ancora", "administrativeState", "availabilityStatus", "operationalState", "createdBy", "termPointToGNBId", "ipv4Address_atual", "ipv4Address_sugerido"]
    if operator == "claro":
        gnb_columns.insert(3, "ExternalGNodeBFunction")
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        keep(bad_gnodeb, gnodeb_columns).to_excel(writer, sheet_name="TermpointToGNodeB", index=False)
        keep(bad_gnb, gnb_columns).to_excel(writer, sheet_name="TermpointToGNB", index=False)
    print(f"TermPointToGNodeB incorrect IPs: {len(bad_gnodeb)}")
    print(f"TermPointToGNB incorrect IPs: {len(bad_gnb)}")


if __name__ == "__main__":
    main()
