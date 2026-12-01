"""Claro LTE MOs / 5G MOs (relatorios_mos_claro.py) on a tiny Claro network as parser TXT.

Validated on the whole PR network (2026-12-01): same file names, sheets and columns as
C:/Vivo Reports (except tilt_setor_LTE, one Tilt_<carrier> per Claro LTE carrier) and
EUtranCell_TDD_FDD.csv identical to the Claro cellref (32 Vivo columns). See alteracoes.md.
"""
import csv
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

import regras_claro as rc  # noqa: E402
import relatorios_mos_claro as rel  # noqa: E402

NODE = "SJU1029_2"
CELL_A = "SJU1029_B66_4_RR_A_1"
CELL_B = "SJU1029_B04_4_RR_B_1"
NR_A = "SJU1029_N66_5_RR_A_1"
ME = f"SubNetwork=PR,MeContext={NODE},ManagedElement={NODE},vsDataENodeBFunction=1"

NETWORK = {
    "ENodeBFunction": [["eNB", "ManagedElement", "MO", "eNBId", "eNodeBPlmnId_mcc", "eNodeBPlmnId_mnc",
                        "alignTtiBundWUlTrigSinr", "allowMocnCellLevelCommonTac"],
                       [NODE, NODE, "ENodeBFunction", "771100", "330", "110", "OFF", "false"],
                       ["CAR1028_1", "CAR1028_1", "ENodeBFunction", "771200", "330", "110", "", "false"]],
    "EUtranCellFDD": [
        ["eNB", "eUtranCellFDDId", "cellId", "earfcndl", "dlChannelBandwidth", "tac",
         "physicalLayerCellIdGroup", "physicalLayerSubCellId", "administrativeState",
         "operationalState", "rachRootSequence", "crsGain", "cellRange", "primaryPlmnReserved",
         "primaryUpperLayerInd", "sectorCarrierRef"],
        [NODE, CELL_A, "11", "66786", "20000", "100", "10", "2", "UNLOCKED", "ENABLED", "100", "0", "15",
         "false", "ON", f"{ME},vsDataSectorCarrier=12"],
        [NODE, CELL_B, "12", "2175", "20000", "100", "10", "1", "UNLOCKED", "ENABLED", "110", "0", "15",
         "false", "ON", f"{ME},vsDataSectorCarrier=13"],
    ],
    "EUtranCellTDD": [["eNB", "eUtranCellTDDId", "cellId", "earfcn", "channelBandwidth", "sectorCarrierRef"]],
    # sectorCarrierId is a number on Claro; 99 serves no cell (spare).
    "SectorCarrier": [["eNB", "ManagedElement", "MO", "sectorCarrierId", "noOfTxAntennas"],
                      [NODE, NODE, "SectorCarrier", "12", "4"], [NODE, NODE, "SectorCarrier", "13", "4"],
                      [NODE, NODE, "SectorCarrier", "99", "2"]],
    # One RET serves B04 and B66 of sector B; FREE has no cell; a 3G cell only counts in FREQ.
    "RetSubUnit": [["eNB", "ManagedElement", "MO", "userLabel", "electricalAntennaTilt", "retSubUnitId"],
                   [NODE, NODE, "RetSubUnit", CELL_A, "40", "1"],
                   [NODE, NODE, "RetSubUnit", f"{CELL_B}-SJU1029_B66_4_RR_B_1", "60", "2"],
                   [NODE, NODE, "RetSubUnit", "FREE", "20", "3"],
                   [NODE, NODE, "RetSubUnit", "SJU1029_B02_3_RR_C_1", "30", "4"]],
    "TermPointToMme": [["eNB", "ManagedElement", "MO", "termPointToMmeId", "TermPointToMmeId",
                        "administrativeState"],
                       [NODE, NODE, "TermPointToMme", "vSGSN-MMESNT1", "", "UNLOCKED"]],
    "CellSleepFunction": [["eNB", "ManagedElement", "MO", "EUtranCell", "sleepMode"],
                          [NODE, NODE, "CellSleepFunction", CELL_A, "DEACTIVATED"]],
    "AddressIPv4": [["eNB", "ManagedElement", "MO", "Router", "usedAddress"],
                    [NODE, NODE, "AddressIPv4", "LTE_S1", "10.0.0.1/30"]],
    "CommonBeamforming": [["eNB", "ManagedElement", "MO", "NRSectorCarrier", "digitalTilt", "commonBeamformingId"],
                          [NODE, NODE, "CommonBeamforming", NR_A, "30", "1"]],
    "NRCellCU": [["eNB", "MO", "nRCellCUId", "cellLocalId", "nCI", "nRFrequencyRef", "serviceState"],
                 [NODE, "NRCellCU", NR_A, "1", "1685946369",
                  f"{ME},vsDataGNBCUCPFunction=1,vsDataNRNetwork=1,vsDataNRFrequency=432590-15", "IN_SERVICE"]],
    "NRCellDU": [["eNB", "MO", "nRCellDUId", "nRPCI"], [NODE, "NRCellDU", NR_A, "300"]],
    "GNBCUCPFunction": [["eNB", "ManagedElement", "MO", "gNBId", "gNBIdLength", "pLMNId_mcc", "pLMNId_mnc"],
                        [NODE, NODE, "GNBCUCPFunction", "771100", "22", "330", "110"]],
    "GNBDUFunction": [["eNB", "ManagedElement", "MO", "gNBId", "gNBDUId"], [NODE, NODE, "GNBDUFunction", "771100", "1"]],
    "NRSectorCarrier": [["eNB", "ManagedElement", "MO", "nRSectorCarrierId", "arfcnDL"],
                        [NODE, NODE, "NRSectorCarrier", NR_A, "432590"]],
    "TermPointToGNBDU": [["eNB", "ManagedElement", "MO", "termPointToGNBDUId", "operationalState"],
                         [NODE, NODE, "TermPointToGNBDU", "1", "ENABLED"]],
    "TermPointToGNBCUCP": [["eNB", "ManagedElement", "MO", "termPointToGNBCUCPId", "operationalState"],
                           [NODE, NODE, "TermPointToGNBCUCP", "1", "ENABLED"]],
}
# Process MOs output: the TermPoint target is already resolved by the Claro rules.
MOS = {
    "5G_TermPointToGNB": [["MO", "UF", "eNB", "Ancora", "termPointToGNBId", "ExternalGNodeBFunction"],
                          ["TermPointToGNB", "SJU", NODE, "CAR1028_1", "330110-0000000000771200", "CAR1028_1"]],
}
# Claro cellref: only cell A has physical fields.
CADASTRO_HEADER = ["eNB", "CELL", "Site_Name", "Latitude", "Longitude", "Azimute", "Altura", "SiteType"]
CADASTRO_ROWS = [[NODE, CELL_A, "SJU Test Site", "18.4", "-66.05", "30.0", "30.5", "Outdoor"]]


def write_txt(folder, tables):
    folder.mkdir(parents=True, exist_ok=True)
    for mo, rows in tables.items():
        with open(folder / f"{mo}.txt", "w", encoding="latin-1", newline="") as handle:
            csv.writer(handle, delimiter="\t", lineterminator="\r\n").writerows(rows)


class ClaroMosReportsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        base = Path(cls._tmp.name)
        cls.txt, cls.mos, cls.cad, cls.out = base / "Dumps", base / "MOs", base / "Cellref", base / "Relatorios"
        write_txt(cls.txt, NETWORK)
        write_txt(cls.mos, MOS)
        cls.cad.mkdir()
        with open(cls.cad / "EUtranCell_TDD_FDD.csv", "w", encoding="ISO-8859-1", newline="") as handle:
            csv.writer(handle).writerows([CADASTRO_HEADER] + CADASTRO_ROWS)
        with redirect_stdout(io.StringIO()) as cls.log:
            cls.files = rel.gerar(cls.txt, cls.mos, cls.out, cls.cad, semana=49)
        cls.lte, cls.nr = cls.out / "LTE" / "LTE MOs", cls.out / "5G" / "5G MOs"

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def read(self, name, folder=None, encoding="ISO-8859-1"):
        return pd.read_csv((folder or self.lte) / name, dtype=str, keep_default_na=False, encoding=encoding)

    def test_same_files_as_the_vivo_folders_without_nbiot(self):
        self.assertEqual(sorted(p.name for p in self.lte.iterdir()), sorted([
            "RetSubUnit.csv", "TermPointToMme.csv", "SectorCarrier.csv", "CellSleepFunction.csv",
            "ENodeBFunction_49.csv", "DT_Info_LTE_49.csv", "tilt_setor_LTE.csv", "EUtranCell_TDD_FDD.csv"]))
        self.assertEqual(sorted(p.name for p in self.nr.iterdir()),
                         ["5G_RET_CommonBeamforming.csv", "AddressIPv4.csv", "MOs_5G_W49.xlsx"])
        self.assertEqual(len(self.files), 11)

    def test_uf_is_the_municipality_and_regional_the_claro_region(self):
        mme = self.read("TermPointToMme.csv", encoding="utf-8")
        self.assertEqual(list(mme.columns[:2]), ["Regional", "eNB"])
        self.assertEqual((mme.loc[0, "UF"], mme.loc[0, "Regional"]), ("SJU", rc.regiao("SJU")))
        self.assertEqual(mme.loc[0, "Termpoint"], "vSGSN-MMESNT1")

    def test_sector_carrier_cell_comes_from_the_cell_reference(self):
        sc = self.read("SectorCarrier.csv").set_index("SectorCarrierId")
        self.assertEqual((sc.loc["12", "CELL"], sc.loc["12", "Banda"]), (CELL_A, "66"))
        self.assertEqual((sc.loc["13", "CELL"], sc.loc["13", "Banda"]), (CELL_B, "4"))
        self.assertEqual(sc.loc["99", "CELL"], "")  # spare: no cell points to it

    def test_ret_freq_is_the_carrier_of_the_labelled_cells(self):
        ret = self.read("RetSubUnit.csv")
        self.assertEqual(ret["FREQ"].tolist(), ["B66", "B04-B66", "FREE", "B02"])
        self.assertNotIn("retSubUnitId", ret.columns)

    def test_tilt_per_sector_letter_and_claro_carrier(self):
        tilt = self.read("tilt_setor_LTE.csv", encoding="utf-8")
        self.assertEqual(list(tilt.columns), ["Regional", "MUNICIPIO", "UF", "eNB", "Sector"]
                         + [f"Tilt_{p}" for p in rel.PORTADORAS_LTE])
        rows = tilt.set_index("Sector")
        self.assertEqual(sorted(rows.index), ["A", "B"])  # FREE and the 3G cell are not LTE sectors
        self.assertEqual((rows.loc["A", "Tilt_B66"], rows.loc["A", "Tilt_B04"]), ("40", ""))
        self.assertEqual((rows.loc["B", "Tilt_B04"], rows.loc["B", "Tilt_B66"]), ("60", "60"))

    def test_inventory_physical_fields_only_from_the_cellref(self):
        inv = self.read("EUtranCell_TDD_FDD.csv")
        self.assertEqual(list(inv.columns), rel.COLUNAS_EUTRANCELL)
        rows = inv.set_index("CELL")
        self.assertEqual((rows.loc[CELL_A, "Azimute"], rows.loc[CELL_A, "CGI"]), ("30.0", "330110-771100-11"))
        self.assertEqual(rows.loc[CELL_B, "Azimute"], "")  # not in the cellref: blank, never estimated
        dt = self.read("DT_Info_LTE_49.csv").set_index("CELL")
        self.assertEqual((dt.loc[CELL_A, "Banda"], dt.loc[CELL_B, "Banda"]), ("66", "4"))
        self.assertIn("LATITUDE", dt.columns)
        self.assertNotIn("physicalLayerCellIdGroup", dt.columns)

    def test_enodeb_function_keeps_the_vivo_notebook_filter(self):
        enb = self.read("ENodeBFunction_49.csv")
        self.assertEqual(enb.columns[0], "FileName")
        self.assertEqual(enb["eNB"].tolist(), [NODE])  # CAR1028_1 has no alignTtiBundWUlTrigSinr
        self.assertEqual(enb.loc[0, "MUNICÍPIO"], rc.nome_municipio("SJU"))

    def test_mos_5g_has_the_ten_vivo_sheets(self):
        book = pd.read_excel(self.nr / "MOs_5G_W49.xlsx", sheet_name=None)
        self.assertEqual(list(book), ["NRCellCU", "NRCellDU", "GNBCUCPFunction", "GNBDUFunction",
                                      "TermPointToENodeB", "TermPointToGNB", "TermPointToAmf",
                                      "TermPointToGNBDU", "TermPointToGNBCUCP", "NRSectorCarrier"])
        cu = book["NRCellCU"]
        self.assertEqual(list(cu.columns), rel.COLUNAS_NRCELLCU)
        self.assertEqual((cu.loc[0, "CGI"], int(cu.loc[0, "nRFrequency"])), ("330110-771100-1", 432590))
        self.assertEqual(book["TermPointToGNB"].loc[0, "Ancora"], "CAR1028_1")
        self.assertTrue(book["TermPointToAmf"].empty)  # NSA: no AMF, same header as Vivo
        self.assertEqual(list(book["TermPointToAmf"].columns), rel.COLUNAS_AMF)
        self.assertEqual(book["NRSectorCarrier"].columns[0], "Unnamed: 0")
        self.assertIn("nRSectorCarrierId.1", book["NRSectorCarrier"].columns)
        self.assertIn("caVlanPortRef.1", book["GNBDUFunction"].columns)
        # Small cluster (< 100 rows): the notebook threshold never drops the identifiers.
        self.assertEqual(book["NRCellDU"].loc[0, "eNB"], NODE)

    def test_never_writes_into_vivo_folders(self):
        with self.assertRaises(ValueError):
            rel.gerar(self.txt, self.mos, "C:/Vivo Reports", self.cad, semana=49)

    def test_without_cellref_the_physical_fields_stay_blank(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as log:
            rel.gerar(self.txt, self.mos, Path(tmp), None, semana=49)
            inv = pd.read_csv(Path(tmp) / "LTE" / "LTE MOs" / "EUtranCell_TDD_FDD.csv", dtype=str,
                              keep_default_na=False, encoding="ISO-8859-1")
        self.assertTrue((inv["Latitude"] == "").all())
        self.assertIn("no Claro cellref", log.getvalue())

    def test_week_follows_the_vivo_notebooks(self):
        from datetime import datetime
        self.assertEqual(rel.semana_atual(datetime(2026, 11, 30)), int(datetime(2026, 11, 30).strftime("%U")) + 1)


if __name__ == "__main__":
    unittest.main()
