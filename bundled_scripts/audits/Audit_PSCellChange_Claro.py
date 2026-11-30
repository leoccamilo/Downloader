"""
MoB Tool Box - Audit PSCellChange
Complete analysis of 4G/5G pairs: missing TermPoints and neighbor relations.
Ported from audit_pscellchange.py in MoB.

Issues identified:
1. Missing TermPointToGNB: 4G eNB without TermPointToGNB for 5G anchor
2. Missing GUtranCellRelation: 4G cells without GUtranCellRelation for NR neighbors
3. Missing EUtranCellRelation 5G->4G: 5G cells without relation to 4G neighbors

Claro PR: MESMO conceito, MESMOS arquivos e MESMAS colunas da Vivo (pedido do
usuario, 15/10/2026 — nao acrescentar coluna nem aba). So as regras da rede mudam
(regras_claro / site_key):

  - site = nome antes do 1o '_' (CAR1028_2 -> CAR1028); setor = LETRA do nome.
    Vivo: eNB[1:4] + UF e ultimo digito com 4..9 -> 1..3;
  - UF = municipio (3 letras do no) e Regional = regiao operacional. Como a ilha
    inteira equivale a um estado da Vivo, a UF NAO entra na chave de casamentos
    entre no de origem e no alvo (na Vivo ela casava o estado; aqui descartaria
    todo par entre municipios);
  - sem os filtros de prefixo da Vivo ('T' = DSS, '5R'/'5Z'): na Claro 'T' e
    inicial de municipio e nao existem as celulas 5R/5Z;
  - PLMN 330/110 com MNC de 3 digitos (mnclength=3). Vivo: 724/11, mnclength=2;
  - TermPointToGNB com o NOME do no alvo (padrao da rede). Vivo: <mccmnc>-<gNBId>;
  - IP de X2: roteador NR (NR_ESS/NR_S1 em 3 nos). Vivo: RouterId == 'NR_X2';
  - band = bandList inteiro (a Claro tem n261, 3 digitos). Vivo: 2 ultimos digitos;
  - ExternalENodeBFunction do 5G = 'auto330_110_3_<eNBId>' (W42: 3.589 de 3.589).
    Vivo: 'auto<mcc>_<mnc>_2_<eNBId>'.
"""
from math import asin, cos, radians, sin, sqrt
import pandas as pd

import regras_claro as rc
import numpy as np
from pathlib import Path
from datetime import datetime

from typing import Tuple
EARTH_RADIUS_KM = 6371.0088


def haversine_km(src_coords: Tuple[float, float], tgt_coords: Tuple[float, float]) -> float:
    """Returns the great-circle distance between two lat/lon pairs in kilometers."""
    src_lat, src_lon = src_coords
    tgt_lat, tgt_lon = tgt_coords

    lat1 = radians(src_lat)
    lon1 = radians(src_lon)
    lat2 = radians(tgt_lat)
    lon2 = radians(tgt_lon)

    delta_lat = lat2 - lat1
    delta_lon = lon2 - lon1

    a = sin(delta_lat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(delta_lon / 2) ** 2
    c = 2 * asin(sqrt(a))
    return EARTH_RADIUS_KM * c

_PLMN = f"mcc={rc.MCC},mnc={rc.MNC},mnclength={rc.MNC_LENGTH}"


def _load_coordenadas(coord_path: Path, onedrive_dir: Path) -> pd.DataFrame:
    """Coordenada por site (CAR1028), do cadastro LTE; site 5G sem 4G vem do cellref_5g.

    Claro: a chave de site sai do nome da celula (regras_claro), sem Hotel de BTS.
    Mediana por site: celula com coordenada fora da curva nao puxa o site.
    """
    if not coord_path.exists():
        print(f"[!] Coordinates file not found: {coord_path}")
        out = pd.DataFrame(columns=["Site", "Latitude", "Longitude"])
    else:
        df = pd.read_csv(coord_path, encoding="ISO-8859-1", low_memory=False,
                         usecols=["eNB", "CELL", "Latitude", "Longitude"])
        df["Site"] = rc.site_da_celula_serie(df["CELL"].astype(str), df["eNB"].astype(str))
        for c in ("Latitude", "Longitude"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        out = (df.dropna(subset=["Latitude", "Longitude"])
               .groupby("Site", as_index=False)[["Latitude", "Longitude"]].median())

    nr = _load_coordenadas_nr(onedrive_dir)
    if not nr.empty:
        nr = nr[~nr["Site"].isin(set(out["Site"]))]
        out = pd.concat([out, nr]).drop_duplicates(subset="Site")
    return out


def _load_coordenadas_nr(onedrive_dir: Path) -> pd.DataFrame:
    """Coordenada por site, do cadastro 5G. So preenche o que falta no 4G."""
    path = onedrive_dir / "cellref_5g.xlsx"
    if not path.exists():
        return pd.DataFrame(columns=["Site", "Latitude", "Longitude"])
    try:
        df = pd.read_excel(path, usecols=["SiteID", "Cellname", "Latitude", "Longitude"])
    except Exception as exc:                       # cadastro fora do formato
        print(f"[!] cellref_5g not read ({exc}); distance only from the 4G cellref")
        return pd.DataFrame(columns=["Site", "Latitude", "Longitude"])

    for c in ("Latitude", "Longitude"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["SiteID", "Cellname", "Latitude", "Longitude"])
    if df.empty:
        return pd.DataFrame(columns=["Site", "Latitude", "Longitude"])
    df["Site"] = rc.site_da_celula_serie(df["Cellname"].astype(str), df["SiteID"].astype(str))
    return df.groupby("Site", as_index=False)[["Latitude", "Longitude"]].median()


def _calculate_distance(row) -> float:
    """Calculates distance in km between src and tgt using haversine."""
    try:
        if pd.isna(row["Latitude_src"]) or pd.isna(row["Longitude_src"]) or \
           pd.isna(row["Latitude_tgt"]) or pd.isna(row["Longitude_tgt"]):
            return None
        src_coords = (row["Latitude_src"], row["Longitude_src"])
        tgt_coords = (row["Latitude_tgt"], row["Longitude_tgt"])
        return round(haversine_km(src_coords, tgt_coords), 2)
    except Exception:
        return None


def _add_distance(df: pd.DataFrame, coordenadas: pd.DataFrame,
                  col_site_src: str, col_site_tgt: str) -> pd.DataFrame:
    """Adds Distance column by computing haversine between src and tgt sites."""
    df = pd.merge(df, coordenadas, left_on=col_site_src, right_on="Site", how="left") \
           .rename(columns={"Latitude": "Latitude_src", "Longitude": "Longitude_src"})
    df.drop(columns=["Site"], inplace=True, errors="ignore")

    df = pd.merge(df, coordenadas, left_on=col_site_tgt, right_on="Site", how="left") \
           .rename(columns={"Latitude": "Latitude_tgt", "Longitude": "Longitude_tgt"})
    df.drop(columns=["Site"], inplace=True, errors="ignore")

    df["Distance"] = df.apply(_calculate_distance, axis=1) if not df.empty else pd.Series(dtype=float)
    df.drop(columns=[col_site_src, col_site_tgt,
                     "Latitude_src", "Longitude_src",
                     "Latitude_tgt", "Longitude_tgt"], inplace=True, errors="ignore")
    df.drop_duplicates(inplace=True)
    return df


def _gfreq_cell_column(path: Path) -> str:
    """Nome da coluna da celula 4G no GUtranFreqRelation.txt.

    O pos-processamento grava `EUtranCellFDD`, mas dumps antigos/TDD podem trazer
    outro nome — mesma tolerancia do `data_loader.load_gutrans_freqrelation()`.
    """
    try:
        header = pd.read_csv(path, sep="\t", nrows=0, encoding="ISO-8859-1")
    except Exception:
        return ""
    for candidate in ("EUtranCellFDD", "EUtranCellTDD", "EUtranCell"):
        if candidate in header.columns:
            return candidate
    return ""


def _resolve_weekly_file(dumps_dir: Path, basename: str, semana: int) -> Path:
    """Tries file with week suffix, falls back to base name."""
    stem, suffix = basename.rsplit(".", 1)
    weekly = dumps_dir / f"{stem}_{semana}.{suffix}"
    if weekly.exists():
        return weekly
    return dumps_dir / basename


def run_audit(dumps_dir, onedrive_dir, output_dir, lte_coordinates) -> dict:
    """
    Runs the complete PSCellChange audit.

    Returns:
        dict with missing_termpoint_gnb, missing_gutrancellrelation,
        missing_eutran_5g_4g (counts) and output_files (paths).
    """
    dumps_dir, onedrive_dir, output_dir = Path(dumps_dir), Path(onedrive_dir), Path(output_dir)
    rc.exige_pasta_claro(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 60)
    print("AUDIT PSCELLCHANGE - Missing 4G/5G Pairs")
    print("=" * 60)

    semana_atual = int(datetime.today().strftime("%U")) + 1
    print(f"Current week: {semana_atual}")

    if not dumps_dir.exists():
        raise FileNotFoundError(f"Input folder not found: {dumps_dir}")

    # ======================================================================
    # ISSUE 1 — Missing TermPointToGNB (4G -> 5G)
    # ======================================================================
    print("\n" + "=" * 60)
    print("[1/3] Analyzing Missing TermPointToGNB (LTE->5G)...")
    print("=" * 60)

    df_missing_termpoint = pd.DataFrame()

    try:
        f_tgnodeb = _resolve_weekly_file(dumps_dir, "5G_TermPointToGNodeB.txt", semana_atual)
        if not f_tgnodeb.exists():
            print(f"[!] File not found: {f_tgnodeb}")
        else:
            TermpointToGNodeB = pd.read_csv(f_tgnodeb, sep="\t", encoding="ISO-8859-1", low_memory=False)
            cols_need = ["UF", "gNB", "Ancora", "operationalState"]
            TermpointToGNodeB = TermpointToGNodeB[[c for c in cols_need if c in TermpointToGNodeB.columns]]
            # (Vivo descartava par com gNB E Ancora comecando com 'T' = DSS; na Claro
            # 'T' e inicial de municipio.)
            TermpointToGNodeB["Site"] = rc.site_do_no_serie(TermpointToGNodeB["gNB"].astype(str))
            TermpointToGNodeB.drop_duplicates(inplace=True)

            # EUtranCell to build 4G site list
            f_eutran = dumps_dir / "EUtranCell_TDD_FDD.csv"
            if not f_eutran.exists():
                f_eutran = dumps_dir / "EUtranCell_TDD_FDD.txt"

            if not f_eutran.exists():
                print(f"[!] File not found: EUtranCell_TDD_FDD")
            else:
                sep = "," if str(f_eutran).endswith(".csv") else "\t"
                EutranCell = pd.read_csv(f_eutran, sep=sep, low_memory=False, encoding="ISO-8859-1",
                                         usecols=["UF", "eNB", "CELL", "cellId",
                                                  "administrativeState", "earfcndl", "CGI", "Tipo"])
                # LAA (B46) nunca e ancora de EN-DC: fora dos audits de PSCell.
                EutranCell = EutranCell.loc[~rc.eh_laa_serie(EutranCell["CELL"])]
                EutranCell["Site"] = rc.site_do_no_serie(EutranCell["eNB"].astype(str))
                EutranCell.drop(columns=["UF", "CELL", "cellId", "earfcndl", "CGI", "Tipo"], inplace=True)
                EutranCell.rename(columns={"administrativeState": "administrativeState_LTE"}, inplace=True)
                EutranCell.drop_duplicates(inplace=True)

                TermpointToGNodeB_par = pd.merge(TermpointToGNodeB, EutranCell, on="Site", how="left")
                TermpointToGNodeB_par.dropna(subset=["eNB"], inplace=True)

                # TermpointToGNB (4G-5G)
                f_tgnb = _resolve_weekly_file(dumps_dir, "5G_TermPointToGNB.txt", semana_atual)
                if not f_tgnb.exists():
                    print(f"[!] TermPointToGNB not found")
                else:
                    TermpointToGNB = pd.read_csv(f_tgnb, sep="\t", encoding="ISO-8859-1", low_memory=False,
                                                  usecols=["UF", "eNB", "Ancora",
                                                           "administrativeState", "operationalState"])
                    TermpointToGNB.rename(columns={
                        "administrativeState": "administrativeState_GNB",
                        "operationalState": "operationalState_GNB",
                        "eNB": "eNB_GNB"
                    }, inplace=True)
                    TermpointToGNB.drop(columns="UF", inplace=True)
                    TermpointToGNB.drop_duplicates(inplace=True)

                    par_4g_5g = pd.merge(TermpointToGNodeB_par, TermpointToGNB,
                                         left_on=["eNB", "Ancora"], right_on=["eNB_GNB", "Ancora"],
                                         how="left")
                    par_4g_5g.drop_duplicates(inplace=True)

                    # NRCellRelation
                    f_nrcell = _resolve_weekly_file(dumps_dir, "5G_NRCellRelation.txt", semana_atual)
                    if not f_nrcell.exists():
                        print("[!] NRCellRelation not found")
                    else:
                        nrcell = pd.read_csv(f_nrcell, sep="\t", encoding="ISO-8859-1", low_memory=False,
                                             usecols=["UF_src", "eNB_src", "NRCellCU", "eNB_tgt", "nRCellCUId"])
                        nrcell.dropna(subset=["eNB_tgt"], inplace=True)
                        nrcell.drop_duplicates(inplace=True)

                        termpoint_com_nr = pd.merge(par_4g_5g, nrcell,
                                                    left_on=["gNB", "Ancora"],
                                                    right_on=["eNB_src", "eNB_tgt"],
                                                    how="inner")
                        missing = termpoint_com_nr[termpoint_com_nr["eNB_GNB"].isna()]
                        missing1 = missing[["eNB", "Ancora"]].copy()
                        missing1["UF"] = rc.municipio_serie(missing1["eNB"])
                        missing1["Regional"] = missing1["UF"].map(rc.regiao)
                        missing1 = missing1[["Regional", "UF", "eNB", "Ancora"]]

                        # NRCellCU to enrich with IP
                        f_nrcellcu = _resolve_weekly_file(dumps_dir, "5G_NRCellCU.txt", semana_atual)
                        if f_nrcellcu.exists():
                            NR = pd.read_csv(f_nrcellcu, sep="\t", engine="python")
                            NR["gNB"] = NR["eNB"]
                            # Claro: TermPointToGNB com o NOME do no alvo (Vivo: <mccmnc>-<gNBId>).
                            NR["Termpoint"] = NR["gNB"]
                            NR1 = NR.loc[:, ["gNB", "gNBId", "Termpoint"]].drop_duplicates()

                            f_ip = dumps_dir / "AddressIPv4.txt"
                            if f_ip.exists():
                                ip = pd.read_csv(f_ip, sep="\t",
                                                 usecols=["eNB", "RouterId", "IP_address"])
                                # Claro: roteador de X2 (NR; NR_ESS/NR_S1). Vivo: 'NR_X2'.
                                ip = rc.ip_x2_por_no(ip).drop(columns="RouterId")
                                ip.rename(columns={"eNB": "gNB"}, inplace=True)
                                NR2 = pd.merge(NR1, ip, on="gNB", how="inner")
                                NR2["PLMN"] = _PLMN
                                missing2 = pd.merge(missing1, NR2,
                                                    left_on="Ancora", right_on="gNB",
                                                    how="inner")
                                missing2.drop(columns="Ancora", inplace=True)
                                missing2.sort_values(
                                    by=["Regional", "UF", "eNB", "IP_address", "gNB"],
                                    inplace=True)
                                missing2.drop_duplicates(inplace=True)

                                # Distance
                                coordenadas = _load_coordenadas(lte_coordinates, onedrive_dir)
                                missing2["Site_src"] = rc.site_do_no_serie(missing2["eNB"].astype(str))
                                missing2["Site_tgt"] = rc.site_do_no_serie(missing2["gNB"].astype(str))
                                missing2 = _add_distance(missing2, coordenadas, "Site_src", "Site_tgt")

                                df_missing_termpoint = missing2
                            else:
                                df_missing_termpoint = missing1
                        else:
                            df_missing_termpoint = missing1

                        print(f"[OK] {len(df_missing_termpoint)} records Missing TermPointToGNB")

    except Exception as e:
        print(f"[ERROR] Missing TermPointToGNB: {e}")
        raise RuntimeError("Falha no audit PSCell Change Claro") from e

    # ======================================================================
    # ISSUE 2 — Missing GUtranCellRelation (4G -> 5G)
    # ======================================================================
    print("\n" + "=" * 60)
    print("[2/3] Analyzing Missing GUtranCellRelation (4G->5G)...")
    print("=" * 60)

    df_missing_gutran = pd.DataFrame()

    try:
        f_eutran = dumps_dir / "EUtranCell_TDD_FDD.csv"
        if not f_eutran.exists():
            f_eutran = dumps_dir / "EUtranCell_TDD_FDD.txt"

        if not f_eutran.exists():
            print("[!] EUtranCell_TDD_FDD not found")
        else:
            sep = "," if str(f_eutran).endswith(".csv") else "\t"
            setores_lte = pd.read_csv(f_eutran, sep=sep, low_memory=False, encoding="ISO-8859-1",
                                      usecols=["UF", "eNB", "CELL", "cellId",
                                               "administrativeState", "earfcndl", "CGI", "Tipo"])
            setores_lte.rename(columns={"Tipo": "Tipo_Freq"}, inplace=True)
            # Claro: setor = letra do nome; site = nome ate o 1o '_'.
            setores_lte["Setor_src"] = rc.setor_serie(setores_lte["CELL"])
            setores_lte["Site_src"] = rc.site_da_celula_serie(setores_lte["CELL"], setores_lte["eNB"])
            # LAA (B46) e so SCell: nunca e a PCell que mede e adiciona a PSCell.
            setores_lte = setores_lte.loc[~rc.eh_laa_serie(setores_lte["CELL"])]

            f_nrcell = _resolve_weekly_file(dumps_dir, "5G_NRCellRelation.txt", semana_atual)
            if not f_nrcell.exists():
                print("[!] NRCellRelation not found")
            else:
                nrcell = pd.read_csv(f_nrcell, sep="\t", encoding="ISO-8859-1", low_memory=False,
                                     usecols=["UF_src", "eNB_src", "NRCellCU", "eNB_tgt", "nRCellCUId"])
                nrcell["Setor_src"] = rc.setor_serie(nrcell["NRCellCU"])
                nrcell["Setor_tgt"] = rc.setor_serie(nrcell["nRCellCUId"])
                nrcell.dropna(subset=["eNB_tgt"], inplace=True)
                nrcell["Site_src"] = rc.site_da_celula_serie(nrcell["NRCellCU"], nrcell["eNB_src"])
                nrcell.drop_duplicates(inplace=True)

                nrcell_fit = nrcell.copy()
                nrcell_fit.drop(columns=["UF_src", "eNB_src", "NRCellCU", "Setor_tgt"],
                                inplace=True, errors="ignore")
                nrcell_fit.drop_duplicates(inplace=True)

                lista_virtual = pd.merge(setores_lte, nrcell_fit,
                                         on=["Site_src", "Setor_src"], how="inner")
                lista_virtual.drop_duplicates(inplace=True)

                f_gutran = _resolve_weekly_file(dumps_dir, "5G_GUtranCellRelation.txt", semana_atual)
                if not f_gutran.exists():
                    print("[!] GUtranCellRelation not found")
                else:
                    GUtranCell = pd.read_csv(f_gutran, sep="\t", encoding="ISO-8859-1", low_memory=False,
                                             usecols=["UF", "eNB", "EUtranCell", "Neighbor", "nRCellCUId"])
                    GUtranCell.drop_duplicates(inplace=True)

                    missing_gutran = pd.merge(
                        lista_virtual, GUtranCell,
                        left_on=["UF", "eNB", "CELL", "eNB_tgt", "nRCellCUId"],
                        right_on=["UF", "eNB", "EUtranCell", "Neighbor", "nRCellCUId"],
                        how="left"
                    )
                    missing_gutran = missing_gutran[missing_gutran["Neighbor"].isna()]
                    missing_gutran.drop_duplicates(inplace=True)

                    cols_drop = ["Setor_src_x", "Setor_src", "Site_src", "Setor_src_y", "Setor_tgt",
                                 "par", "EUtranCell", "Neighbor"]
                    missing_gutran.drop(columns=[c for c in cols_drop if c in missing_gutran.columns],
                                        inplace=True)

                    # NRCellDU
                    f_nrdu = _resolve_weekly_file(dumps_dir, "5G_NRCellDU.txt", semana_atual)
                    if f_nrdu.exists():
                        NRCellDU = pd.read_csv(f_nrdu, sep="\t", encoding="ISO-8859-1",
                                               usecols=["UF", "eNB", "nRCellDUId", "cellLocalId",
                                                        "ssbFrequency", "nRPCI", "bandList",
                                                        "administrativeState", "operationalState"])
                        NRCellDU1 = NRCellDU[
                            (NRCellDU["administrativeState"] == "UNLOCKED") &
                            (NRCellDU["operationalState"] == "ENABLED")
                        ].rename(columns={"eNB": "gNB"})
                        # (Vivo tirava as celulas 5R/5Z, que nao existem na Claro.)
                        NRCellDU2 = NRCellDU1.copy()
                        NRCellDU2["physicalLayerCellIdGroup"] = NRCellDU2["nRPCI"] // 3
                        NRCellDU2["physicalLayerSubCellId"] = NRCellDU2["nRPCI"] % 3
                        # Claro: banda inteira (n261 tem 3 digitos). Vivo: 2 ultimos digitos.
                        NRCellDU2.rename(columns={"bandList": "band"}, inplace=True)
                        NRCellDU2["band"] = NRCellDU2["band"].astype("Int64").astype(str)

                        f_nrcu = _resolve_weekly_file(dumps_dir, "5G_NRCellCU.txt", semana_atual)
                        if f_nrcu.exists():
                            NRCellCU = pd.read_csv(f_nrcu, sep="\t", encoding="ISO-8859-1",
                                                   usecols=["UF", "eNB", "gNBId",
                                                            "pLMNId_mcc", "pLMNId_mnc"])
                            NRCellCU.drop_duplicates(inplace=True)
                            NRCellCU.rename(columns={"eNB": "gNB"}, inplace=True)
                            setores_nr = pd.merge(NRCellDU2, NRCellCU, on=["UF", "gNB"], how="inner")

                            lte_nr = pd.merge(missing_gutran, setores_nr,
                                              left_on=["eNB_tgt", "nRCellCUId"],
                                              right_on=["gNB", "nRCellDUId"],
                                              how="inner", suffixes=["_lte", "_nr"])
                            lte_nr = lte_nr[
                                (lte_nr["administrativeState_lte"] == "UNLOCKED") &
                                (lte_nr["administrativeState_nr"] == "UNLOCKED")
                            ]
                            lte_nr["gNB_aux"] = lte_nr["gNB"]
                            lte_nr.rename(columns={"gNB_aux": "Ancora", "UF_lte": "UF"}, inplace=True)
                            lte_nr.drop(columns=["administrativeState_lte"], inplace=True, errors="ignore")

                            # GUtranFreqRelation
                            # A GUtranFreqRelation e um MO POR CELULA 4G (filho da
                            # EUtranCell), e o ID pode variar entre celulas do MESMO
                            # eNB. A CELULA entra na chave, senao o missing duplica.
                            f_freq = _resolve_weekly_file(dumps_dir, "GUtranFreqRelation.txt", semana_atual)
                            if f_freq.exists():
                                cell_col = _gfreq_cell_column(f_freq)
                                usecols = ["UF", "eNB", "GUtranSyncSignalFrequency",
                                           "GUtranFrequency", "GUtranFreqRelationId"]
                                if cell_col:
                                    usecols.append(cell_col)
                                else:
                                    print("[!] GUtranFreqRelation.txt sem coluna de celula "
                                          "(EUtranCellFDD/TDD): o ID pode sair duplicado")
                                GFreq = pd.read_csv(f_freq, sep="\t", usecols=usecols,
                                                    encoding="ISO-8859-1")
                                GFreq.rename(columns={"GUtranFrequency": "ssbFrequency"}, inplace=True)

                                merge_keys = ["UF", "eNB", "ssbFrequency"]
                                if cell_col:
                                    GFreq.rename(columns={cell_col: "CELL"}, inplace=True)
                                    merge_keys.insert(2, "CELL")
                                GFreq.drop_duplicates(inplace=True)

                                # Rede so deveria ter 1 GUtranFreqRelation por
                                # (celula, frequencia). Se houver mais, mantem a 1a
                                # pra nao duplicar o missing, mas avisa no log.
                                if cell_col:
                                    antes = len(GFreq)
                                    GFreq = GFreq.drop_duplicates(subset=merge_keys, keep="first")
                                    if len(GFreq) < antes:
                                        print(f"[!] {antes - len(GFreq)} GUtranFreqRelation "
                                              "repetida(s) na mesma celula/frequencia — mantida a 1a")

                                lte_nr1 = pd.merge(lte_nr, GFreq, on=merge_keys, how="left")
                            else:
                                lte_nr1 = lte_nr

                            # ExternalGUtranCell
                            f_ext = dumps_dir / "5G_ExternalGUtranCell.txt"
                            if f_ext.exists():
                                ExtGUtran = pd.read_csv(f_ext, sep="\t",
                                                        usecols=["UF", "eNB", "ExternalGNodeBFunction", "eNB_tgt"])
                                ExtGUtran.rename(columns={"eNB_tgt": "gNB"}, inplace=True)
                                ExtGUtran.drop_duplicates(inplace=True)
                                lte_nr2 = pd.merge(lte_nr1, ExtGUtran, on=["UF", "eNB", "gNB"], how="left")
                            else:
                                lte_nr2 = lte_nr1
                                lte_nr2["ExternalGNodeBFunction"] = ""

                            # Type — pela CHAVE DE SITE, nao pelo nome do no.
                            _site_src = rc.site_da_celula_serie(lte_nr2["CELL"], lte_nr2["eNB"])
                            _site_tgt = rc.site_da_celula_serie(lte_nr2["nRCellDUId"], lte_nr2["gNB"])
                            _mesmo_setor = (rc.setor_serie(lte_nr2["CELL"]) ==
                                            rc.setor_serie(lte_nr2["nRCellDUId"]))
                            cond_co_site = (_site_src == _site_tgt)
                            cond_co_setor = cond_co_site & _mesmo_setor
                            lte_nr2["Tipo"] = np.select([cond_co_setor, cond_co_site],
                                                        ["co_setor", "co_site"],
                                                        default="inter_site")
                            lte_nr2["Regional"] = lte_nr2["UF"].map(rc.regiao)

                            lte_nr2.sort_values(by=["Regional", "UF", "eNB", "CELL", "gNB", "nRCellDUId"],
                                                inplace=True)
                            # UF = municipio (3 letras) e MUNICIPIO = nome, da celula 4G de origem.
                            lte_nr2["MUNICIPIO"] = lte_nr2["UF"].map(rc.nome_municipio)

                            cols_order = [
                                "UF", "MUNICIPIO", "eNB", "CELL", "Ancora", "Tipo", "gNB",
                                "GUtranSyncSignalFrequency", "ssbFrequency", "band", "gNBId",
                                "nRCellDUId", "cellLocalId", "nRPCI", "physicalLayerCellIdGroup",
                                "physicalLayerSubCellId", "pLMNId_mcc", "pLMNId_mnc",
                                "administrativeState_nr", "ExternalGNodeBFunction",
                                "GUtranFreqRelationId", "Regional", "Tipo_Freq"
                            ]
                            lte_nr2 = lte_nr2[[c for c in cols_order if c in lte_nr2.columns]]
                            lte_nr2.drop_duplicates(inplace=True)
                            lte_nr2.sort_values(by=["UF", "eNB", "gNB", "nRCellDUId", "CELL"], inplace=True)

                            # Distance — reusa a chave de site do Tipo.
                            coordenadas = _load_coordenadas(lte_coordinates, onedrive_dir)
                            lte_nr2["Site_src"] = _site_src
                            lte_nr2["Site_tgt"] = _site_tgt
                            lte_nr2 = _add_distance(lte_nr2, coordenadas, "Site_src", "Site_tgt")

                            df_missing_gutran = lte_nr2
                            print(f"[OK] {len(df_missing_gutran)} records Missing GUtranCellRelation")

    except Exception as e:
        print(f"[ERROR] Missing GUtranCellRelation: {e}")
        raise RuntimeError("Falha no audit PSCell Change Claro") from e

    # ======================================================================
    # ISSUE 3 — Missing EUtranCellRelation (5G -> 4G)
    # ======================================================================
    print("\n" + "=" * 60)
    print("[3/3] Analyzing Missing EUtranCellRelation (5G->4G)...")
    print("=" * 60)

    df_missing_eutran = pd.DataFrame()

    try:
        f_eutranrel = _resolve_weekly_file(dumps_dir, "5G_EUtranCellRelation.txt", semana_atual)
        if not f_eutranrel.exists():
            print(f"[!] File not found: {f_eutranrel}")
        else:
            EUtranCellRel = pd.read_csv(f_eutranrel, sep="\t", encoding="ISO-8859-1",
                                         usecols=["UF", "eNB", "CELL", "ExternalENodeBFunction",
                                                  "ExternalEUtranCell", "eNB_tgt", "CELL_tgt",
                                                  "CGI", "earfcndl_tgt"])
            EUtranCellRel.rename(columns={"eNB": "gNB", "CELL": "nRCell"}, inplace=True)
            # Claro: a UF (municipio) do gNB nao entra no casamento abaixo.
            EUtranCellRel.drop(columns="UF", inplace=True)

            f_nrcell = _resolve_weekly_file(dumps_dir, "5G_NRCellRelation.txt", semana_atual)
            if not f_nrcell.exists():
                print("[!] NRCellRelation not found")
            else:
                nrcell = pd.read_csv(f_nrcell, sep="\t", encoding="ISO-8859-1", low_memory=False,
                                     usecols=["UF_src", "eNB_src", "NRCellCU", "eNB_tgt", "nRCellCUId"])
                nrcell.rename(columns={"eNB_src": "gNB_src", "eNB_tgt": "gNB_tgt"}, inplace=True)
                nrcell["Setor_src"] = rc.setor_serie(nrcell["NRCellCU"])
                nrcell["Setor_tgt"] = rc.setor_serie(nrcell["nRCellCUId"])
                # Chave de pareamento 5G->4G: <site>_<setor>. Os DOIS lados do merge
                # mudam juntos (o outro fica logo abaixo).
                nrcell["eNB_aux"] = (rc.site_da_celula_serie(nrcell["nRCellCUId"], nrcell["gNB_tgt"])
                                     + "_" + nrcell["Setor_tgt"])

                f_eutran = dumps_dir / "EUtranCell_TDD_FDD.csv"
                if not f_eutran.exists():
                    f_eutran = dumps_dir / "EUtranCell_TDD_FDD.txt"

                if f_eutran.exists():
                    sep = "," if str(f_eutran).endswith(".csv") else "\t"
                    setores_lte = pd.read_csv(f_eutran, sep=sep, low_memory=False, encoding="ISO-8859-1",
                                              usecols=["UF", "eNB", "CELL", "cellId",
                                                       "administrativeState", "earfcndl", "CGI", "Tipo"])
                    setores_lte.rename(columns={"Tipo": "Tipo_Freq"}, inplace=True)
                    setores_lte["Setor_src"] = rc.setor_serie(setores_lte["CELL"])
                    setores_lte["Site_src"] = rc.site_da_celula_serie(setores_lte["CELL"], setores_lte["eNB"])
                    # LAA (B46) nunca e ancora: relacao 5G->4G para ela nao serve ao EN-DC.
                    setores_lte = setores_lte.loc[~rc.eh_laa_serie(setores_lte["CELL"])]
                    setores_lte["eNB_aux"] = (setores_lte["Site_src"]
                                              + "_" + setores_lte["Setor_src"])

                    virtual_5g_4g = pd.merge(nrcell, setores_lte, on="eNB_aux", how="inner")
                    virtual_5g_4g.drop_duplicates(inplace=True)
                    virtual_5g_4g.rename(columns={"gNB_src": "gNB"}, inplace=True)
                    # Como na Vivo: UF/MUNICIPIO/Regional da celula 4G alvo.
                    virtual_5g_4g["Regional"] = virtual_5g_4g["UF"].map(rc.regiao)
                    virtual_5g_4g["MUNICIPIO"] = virtual_5g_4g["UF"].map(rc.nome_municipio)
                    virtual_5g_4g = virtual_5g_4g[
                        ["Regional", "UF", "MUNICIPIO", "gNB", "NRCellCU", "eNB", "CELL",
                         "cellId", "earfcndl", "CGI", "administrativeState"]
                    ]
                    virtual_5g_4g["Tipo"] = (
                        rc.site_da_celula_serie(virtual_5g_4g["NRCellCU"], virtual_5g_4g["gNB"]) ==
                        rc.site_da_celula_serie(virtual_5g_4g["CELL"], virtual_5g_4g["eNB"])
                    ).replace({True: "co_site", False: "inter_site"})

                    missing_5g_4g = pd.merge(
                        virtual_5g_4g, EUtranCellRel,
                        left_on=["gNB", "NRCellCU", "eNB", "CELL"],
                        right_on=["gNB", "nRCell", "eNB_tgt", "CELL_tgt"],
                        how="left"
                    )
                    missing_5g_4g = missing_5g_4g[missing_5g_4g["nRCell"].isna()]
                    missing_5g_4g.rename(columns={"CGI_x": "CGI"}, inplace=True)

                    # Claro: 'auto330_110_3_<eNBId>' (padrao da rede). Vivo: 'auto<mcc>_<mnc>_2_<eNBId>'.
                    missing_5g_4g["ExternalENodeBFunction"] = (
                        "auto" + rc.MCC + "_" + rc.MNC + "_" + str(rc.MNC_LENGTH) + "_" +
                        missing_5g_4g["CGI"].astype(str).str.split("-").str[1]
                    )
                    missing_5g_4g = missing_5g_4g[
                        ["Regional", "UF", "MUNICIPIO", "gNB", "NRCellCU", "eNB", "CELL",
                         "cellId", "earfcndl", "CGI", "ExternalENodeBFunction",
                         "administrativeState", "Tipo"]
                    ]
                    missing_5g_4g.drop_duplicates(inplace=True)

                    # Como na Vivo: cellLocalId da celula 5G de origem e o
                    # ExternalENodeBFunction que o gNB JA tem para o eNB alvo (o
                    # gerador de .mos reusa o existente em vez de duplicar).
                    f_du = _resolve_weekly_file(dumps_dir, "5G_NRCellDU.txt", semana_atual)
                    if f_du.exists():
                        du = pd.read_csv(f_du, sep="\t", encoding="ISO-8859-1", dtype=str,
                                         usecols=["eNB", "nRCellDUId", "cellLocalId"])
                        du = du.rename(columns={"eNB": "gNB", "nRCellDUId": "NRCellCU"}).drop_duplicates()
                        du = du.loc[~du.duplicated(["gNB", "NRCellCU"], keep=False)]
                        du["cellLocalId"] = pd.to_numeric(du["cellLocalId"], errors="coerce").astype("Int64")
                        missing_5g_4g = missing_5g_4g.merge(du, on=["gNB", "NRCellCU"], how="left",
                                                            validate="many_to_one")
                    else:
                        missing_5g_4g["cellLocalId"] = pd.NA
                    cgi = missing_5g_4g["CGI"].astype(str).str.split("-")
                    missing_5g_4g["eNodeBId"] = cgi.str[1]
                    missing_5g_4g["pLMNId_mcc"] = cgi.str[0].str[:3]
                    missing_5g_4g["pLMNId_mnc"] = cgi.str[0].str[3:]   # 330110 -> 110
                    f_ext = _resolve_weekly_file(dumps_dir, "5G_ExternalENodeBFunction.txt", semana_atual)
                    chaves = ["gNB", "eNodeBId", "pLMNId_mcc", "pLMNId_mnc"]
                    if f_ext.exists():
                        ext = pd.read_csv(f_ext, sep="\t", encoding="ISO-8859-1", dtype=str,
                                          usecols=lambda c: c in {"eNB", "gNB", "ExternalENodeBFunction",
                                                                  "eNodeBId", "pLMNId_mcc", "pLMNId_mnc"})
                        if "gNB" not in ext:
                            ext = ext.rename(columns={"eNB": "gNB"})
                        ext = ext.rename(columns={"ExternalENodeBFunction": "externalENodeBFunctionId_MO"})
                        ext = ext[chaves + ["externalENodeBFunctionId_MO"]].dropna().drop_duplicates()
                        # Dois externals para o mesmo eNB alvo: ambiguo, nao escolher um.
                        ext = ext.loc[~ext.duplicated(chaves, keep=False)]
                        missing_5g_4g = missing_5g_4g.merge(ext, on=chaves, how="left", validate="many_to_one")
                    else:
                        missing_5g_4g["externalENodeBFunctionId_MO"] = pd.NA
                    missing_5g_4g = missing_5g_4g.drop(columns=["eNodeBId", "pLMNId_mcc", "pLMNId_mnc"])

                    # Distance — mesma chave do Tipo.
                    coordenadas = _load_coordenadas(lte_coordinates, onedrive_dir)
                    missing_5g_4g["Site_src"] = rc.site_da_celula_serie(missing_5g_4g["NRCellCU"],
                                                           missing_5g_4g["gNB"])
                    missing_5g_4g["Site_tgt"] = rc.site_da_celula_serie(missing_5g_4g["CELL"],
                                                            missing_5g_4g["eNB"])
                    missing_5g_4g = _add_distance(missing_5g_4g, coordenadas, "Site_src", "Site_tgt")

                    df_missing_eutran = missing_5g_4g
                    print(f"[OK] {len(df_missing_eutran)} records Missing EUtranCellRelation 5G->4G")

    except Exception as e:
        print(f"[ERROR] Missing EUtranCellRelation: {e}")
        raise RuntimeError("Falha no audit PSCell Change Claro") from e

    # ======================================================================
    # SAVE RESULTS
    # ======================================================================
    print("\n" + "=" * 60)
    print("Saving results...")

    output_file1 = output_dir / "Missing_TermPointToGNB_PSCellChange.xlsx"
    output_file2 = output_dir / "Missing_GUtranCellRelation_PSCellChange.csv"
    output_file3 = output_dir / "Missing_EUtranCellRelation_5g_4g_PSCellChange.xlsx"

    if not df_missing_termpoint.empty:
        df_missing_termpoint.to_excel(output_file1, index=False, engine="openpyxl")
        print(f"[OK] {output_file1.name} ({len(df_missing_termpoint)} rows)")
    else:
        pd.DataFrame(columns=["Regional", "UF", "eNB", "gNB", "gNBId",
                               "Termpoint", "IP_address", "PLMN", "Distance"]
                     ).to_excel(output_file1, index=False, engine="openpyxl")
        print(f"[OK] {output_file1.name} (empty)")

    if not df_missing_gutran.empty:
        df_missing_gutran.to_csv(output_file2, encoding="ISO-8859-1", index=None)
        print(f"[OK] {output_file2.name} ({len(df_missing_gutran)} rows)")
    else:
        pd.DataFrame(columns=[
            "UF", "MUNICIPIO", "eNB", "CELL", "Ancora", "Tipo", "gNB",
            "GUtranSyncSignalFrequency", "ssbFrequency", "band", "gNBId",
            "nRCellDUId", "cellLocalId", "nRPCI", "physicalLayerCellIdGroup",
            "physicalLayerSubCellId", "pLMNId_mcc", "pLMNId_mnc",
            "administrativeState_nr", "ExternalGNodeBFunction",
            "GUtranFreqRelationId", "Regional", "Tipo_Freq", "Distance"
        ]).to_csv(output_file2, encoding="ISO-8859-1", index=None)
        print(f"[OK] {output_file2.name} (empty)")

    if not df_missing_eutran.empty:
        df_missing_eutran.to_excel(output_file3, index=False, engine="openpyxl")
        print(f"[OK] {output_file3.name} ({len(df_missing_eutran)} rows)")
    else:
        pd.DataFrame(columns=[
            "Regional", "UF", "MUNICIPIO", "gNB", "NRCellCU", "eNB", "CELL",
            "cellId", "earfcndl", "CGI", "ExternalENodeBFunction",
            "administrativeState", "Tipo", "cellLocalId", "externalENodeBFunctionId_MO", "Distance"
        ]).to_excel(output_file3, index=False, engine="openpyxl")
        print(f"[OK] {output_file3.name} (empty)")

    print("=" * 60)
    print("[OK] AUDIT PSCELLCHANGE COMPLETE!")
    print("=" * 60)

    return {
        "missing_termpoint_gnb":       len(df_missing_termpoint),
        "missing_gutrancellrelation":   len(df_missing_gutran),
        "missing_eutran_5g_4g":         len(df_missing_eutran),
        "output_files": {
            "Missing_TermPointToGNB_PSCellChange":          str(output_file1),
            "Missing_GUtranCellRelation_PSCellChange":       str(output_file2),
            "Missing_EUtranCellRelation_5g_4g_PSCellChange": str(output_file3),
        },
    }


if __name__ == "__main__":
    import sys

    _, _, first_mo, *remaining = sys.argv
    lte_coordinates, nr_cellref, first_output = map(Path, remaining[-5:-2])
    run_audit(Path(first_mo).parent, nr_cellref.parent, first_output.parent, lte_coordinates)
