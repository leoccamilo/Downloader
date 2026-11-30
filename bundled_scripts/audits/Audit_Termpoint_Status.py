"""Export the legacy LOCKED and DISABLED TermPoint reports."""
from pathlib import Path
import sys

import pandas as pd


CAMILO = Path("C:/Camilo")
OUTPUT = Path("C:/Vivo Reports/5G/5G Mobilidade")


def read_tsv(filename):
    path = Path(filename)
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(path, sep="\t", encoding=encoding, low_memory=False)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Could not read {path}")


def keep(frame, columns):
    return frame.reindex(columns=[column for column in columns if column in frame.columns])


def main():
    if len(sys.argv) > 1:
        _, gnodeb_path, gnb_path, locked_path, disabled_path = sys.argv[1:]
    else:
        gnodeb_path, gnb_path = CAMILO / "5G_TermPointToGNodeB.txt", CAMILO / "5G_TermPointToGNB.txt"
        locked_path, disabled_path = OUTPUT / "Termpoint_LOCKED.xlsx", OUTPUT / "TermpointToGNB_DISABLED.xlsx"
    Path(locked_path).parent.mkdir(parents=True, exist_ok=True)
    gnodeb = read_tsv(gnodeb_path)
    gnb = read_tsv(gnb_path)
    locked_gnodeb = gnodeb.loc[gnodeb["administrativeState"].astype(str).str.strip().eq("LOCKED")]
    locked_gnb = gnb.loc[gnb["administrativeState"].astype(str).str.strip().eq("LOCKED")]
    disabled_gnb = gnb.loc[gnb["operationalState"].astype(str).str.strip().eq("DISABLED")]
    locked_gnodeb = keep(locked_gnodeb, ["Regional", "UF", "MUNICIPIO", "gNB", "termPointToGNodeB", "Ancora", "administrativeState", "usedIpAddress"])
    gnb_columns = ["Regional", "UF", "MUNICIPIO", "eNB", "Ancora", "administrativeState", "operationalState", "termPointToGNBId", "usedIpAddress"]
    with pd.ExcelWriter(locked_path, engine="openpyxl") as writer:
        locked_gnodeb.to_excel(writer, sheet_name="TermPointToGnodeB", index=False)
        keep(locked_gnb, gnb_columns).to_excel(writer, sheet_name="TermPointToGNB", index=False)
    keep(disabled_gnb, gnb_columns).to_excel(disabled_path, index=False)
    print(f"TermPointToGNodeB LOCKED: {len(locked_gnodeb)}")
    print(f"TermPointToGNB LOCKED: {len(locked_gnb)}")
    print(f"TermPointToGNB DISABLED: {len(disabled_gnb)}")


if __name__ == "__main__":
    main()
