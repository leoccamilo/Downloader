"""Claro audits keep the Vivo concept and layout; only the network rules change.

Guards for the review of 2026-11-30 (skill claro-rede-pr): no invented
classification, physical site from the cell name, LTE X2 router measured on the
network and the same sheets / columns as the Vivo reports.
"""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import tempfile
import unittest

import pandas as pd

from bundled_sources import AUDIT_SCRIPTS
import regras_claro as rc

sys.path.insert(0, str(AUDIT_SCRIPTS))

import Audit_sCellCandidate_Claro as scell  # noqa: E402
import Audit_TermPointToGNB_Distance_Claro as distance  # noqa: E402
import Missing_Neighbor_4G_4G as city  # noqa: E402

# Columns of the Vivo Audit_sCellCandidate.xlsx (C:/Vivo Reports, 2026-11-30).
VIVO_SCELL = ['Regional', 'UF', 'MUNICIPIO', 'eNB_src', 'CELL_src', 'earfcndl_src', 'Freq_tgt',
              'EUtranCellRelationId', 'sCellCandidate', 'sCellCandidate_esperado', 'coverageIndicator',
              'coverageIndicator_esperado', 'linha_comando', 'eNB_tgt', 'CELL_tgt', 'earfcndl_tgt', 'CGI']


class LteX2RouterTests(unittest.TestCase):
    def test_lte_x2_prefers_lte_s1_and_nr_never_uses_it(self):
        ip = pd.DataFrame({'eNB': ['A_1', 'A_1', 'B_1', 'C_1'],
                           'RouterId': ['vr_OAM', 'LTE_S1', 'LTE', 'NR'],
                           'IP_address': ['1', '2', '3', '4']})
        lte = rc.ip_x2_por_no(ip, roteadores=rc.ROTEADORES_X2_LTE)
        self.assertEqual(dict(zip(lte.eNB, lte.RouterId)), {'A_1': 'LTE_S1', 'B_1': 'LTE'})
        self.assertEqual(rc.ip_x2_por_no(ip).eNB.tolist(), ['C_1'])


class LaaTests(unittest.TestCase):
    def test_only_b46_is_laa(self):
        cells = pd.Series(['SJU1029_B46_4_RD_A_1', 'SJU1029_B41_4_MM_A_1', 'SJU1029_B48_4_RR_A_1'])
        self.assertEqual(rc.eh_laa_serie(cells).tolist(), [True, False, False])


class NrpciPlanningClaroTests(unittest.TestCase):
    def test_carriers_of_the_same_sector_share_the_suggested_pci(self):
        import NRPCI_Planning as planning

        cells = [('GYB1331_3', f'GYB1331_261_5_MM_{s}_{i}', 474 + n)
                 for n, s in enumerate('ABC') for i in (1, 2, 3, 4)]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'cellref_5g.xlsx'
            pd.DataFrame(cells, columns=['SiteID', 'Cellname', 'NR_PCI']).assign(
                Latitude=18.4, Longitude=-66.1, Site_Name='GYB Test', REGION='Metro East', UF='GYB',
                Band='N261', cellState='ACTIVE').to_excel(path, index=False)
            frame = planning.read_cells(path, claro=True)
        self.assertEqual(planning.manual_review_reason(frame), '')
        local = frame['Local'].iloc[0]
        groups = planning.pci_groups()
        por_local = pd.DataFrame([{'Local': local, 'Sugestao_1': 15, 'Sugestao_2': None, 'Sugestao_NR': None}])
        result = planning.per_cell(frame, por_local)
        self.assertEqual(result.Obs.unique().tolist(), [''])
        sector_a = result[result.Cellname.str.contains('_MM_A_')]
        self.assertEqual(sector_a.PCI_Sugestao_1.unique().tolist(), [groups[15][0]])


class MissingNeighborCityTests(unittest.TestCase):
    def test_claro_counts_physical_sites_not_nodes(self):
        rows = [('Metro East', 'SJU', 'SJU1029_1', 'SJU1029_B66_4_RR_A_1', 66786),
                ('Metro East', 'SJU', 'SJU1029_2', 'SJU1029_B41_4_MM_A_1', 40150),
                ('Metro East', 'SJU', 'SJU1030_1', 'SJU1030_B66_4_RR_A_1', 66786)]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'EUtranCell_TDD_FDD.csv'
            pd.DataFrame(rows, columns=['Regional', 'UF', 'eNB', 'CELL', 'earfcndl']).assign(
                administrativeState='UNLOCKED', operationalState='ENABLED').to_csv(path, index=False)
            cells = city.read_active_cells(path, claro=True)
        self.assertEqual(sorted(cells.eNB_contagem.unique()), ['SJU1029', 'SJU1030'])


class SCellCandidateClaroTests(unittest.TestCase):
    def test_same_sheets_columns_and_labels_as_the_vivo_report(self):
        src = 'SJU1029_B66_4_RR_A_1'
        cells = [('San Juan', 'SJU1029_1', src, '330110-1-1', 66786),
                 ('San Juan', 'SJU1029_2', 'SJU1029_B41_4_MM_A_1', '330110-2-1', 40150),
                 ('San Juan', 'SJU1029_1', 'SJU1029_B66_4_RR_B_1', '330110-1-2', 66786),
                 ('Carolina', 'CAR1001_1', 'CAR1001_B66_4_RR_A_1', '330110-3-1', 66786)]
        ext = 'SubNetwork=PR,MeContext=SJU1029_1,vsDataExternalENodeBFunction=x,vsDataExternalEUtranCellFDD='
        local = 'SubNetwork=PR,MeContext=SJU1029_1,vsDataEUtranCellFDD='
        relations = [  # target, sCellCandidate, coverageIndicator, neighborCellRef
            ('SJU1029_B41_4_MM_A_1', 'ALLOWED', 'OVERLAP', ext + '330110-2-1'),       # co-setor ok
            ('SJU1029_B66_4_RR_B_1', 'ALLOWED', 'OVERLAP', local + 'SJU1029_B66_4_RR_B_1'),  # co-site: DL only
            ('CAR1001_B66_4_RR_A_1', 'AUTO', 'OVERLAP', ext + '330110-3-1'),          # inter-site: NONE
            ('GONE1000_B66_4_RR_A_1', 'AUTO', 'NONE', ext + '330110-9-9'),            # alvo inexistente
        ]
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            raw = pd.DataFrame([dict(eNB='SJU1029_1', EUtranCell=src, ENodeBFunction='1',
                                     eUtranCellRelationId=t, EUtranFreqRelation='66786',
                                     neighborCellRef=ref, sCellCandidate=s, coverageIndicator=c)
                                for t, s, c, ref in relations])
            raw.to_csv(base / 'raw.txt', sep='\t', index=False)
            targets = raw.rename(columns={'EUtranCell': 'CELL', 'eUtranCellRelationId': 'EUtranCellRelationId'})
            targets['CELL_tgt'] = [t for t, *_ in relations]
            targets.to_csv(base / 'targets.txt', sep='\t', index=False)
            pd.DataFrame(cells, columns=['MUNICIPIO', 'eNB', 'CELL', 'CGI', 'earfcndl']).to_csv(
                base / 'cells.csv', index=False)
            with redirect_stdout(StringIO()):
                scell.run(base / 'raw.txt', base / 'targets.txt', base / 'cells.csv', base / 'out.xlsx')
            book = pd.read_excel(base / 'out.xlsx', sheet_name=None, dtype=str)
        self.assertEqual(list(book), ['co_site', 'inter_site', 'nao_auditadas'])
        co, inter = book['co_site'], book['inter_site']
        self.assertEqual(list(co.columns), VIVO_SCELL + ['Teste_sCellCandidate', 'Teste_coverageIndicator', 'Tipo'])
        self.assertEqual(co.Tipo.tolist(), ['co-site intra-eNodeB'])
        self.assertEqual(co.sCellCandidate_esperado.tolist(), ['ONLY_ALLOWED_FOR_DL (3)'])
        self.assertEqual(co.linha_comando.tolist(),
                         [f'EUtranCellFDD={src},EUtranFreqRelation=66786,EUtranCellRelation=SJU1029_B66_4_RR_B_1'])
        self.assertEqual(inter.Teste_coverageIndicator_inter_site.tolist(), ['1'])
        self.assertEqual(inter.Regional.tolist(), ['Metro East'])
        self.assertEqual(book['nao_auditadas'].Motivo.tolist(),
                         ['CGI da vizinha externa nao existe no EUtranCell_TDD_FDD'])


class TermPointToGNBDistanceClaroTests(unittest.TestCase):
    def test_only_measures_distance_like_the_vivo_notebook(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            pd.DataFrame([('TermPointToGNB', 'SJU', 'SJU1029_1', 'TRU1001_1', 100, 'x', 'cadastro'),
                          ('TermPointToGNB', 'SJU', 'SJU1029_1', 'TEM1001_1', 990011, 'y', '')],
                         columns=['MO', 'UF', 'eNB', 'Ancora', 'termPointToGNB_gNBId', 'gNBId_tgt',
                                  'Fonte_alvo']).to_csv(base / 'tp.txt', sep='\t', index=False)
            pd.DataFrame([('San Juan', 'SJU1029_2', 1, 18.40, -66.05)],
                         columns=['MUNICIPIO', 'eNB', 'eNBId', 'Latitude', 'Longitude']).to_csv(
                base / 'lte.csv', index=False)
            # TEM1001 (site de teste) sem coordenada no cadastro: distancia em branco.
            pd.DataFrame([('TRU1001_1', 100, -66.06, 18.41), ('TEM1001_1', 990011, None, None)],
                         columns=['SiteID', 'GNodeBID', 'Longitude', 'Latitude']).to_excel(
                base / 'nr.xlsx', index=False)
            with redirect_stdout(StringIO()):
                distance.run(base / 'tp.txt', base / 'lte.csv', base / 'nr.xlsx', base / 'out.xlsx')
            out = pd.read_excel(base / 'out.xlsx')
        self.assertEqual(list(out.columns), ['MO', 'UF', 'Regional', 'eNB', 'MUNICIPIO', 'Ancora',
                                             'termPointToGNB_gNBId', 'Longitude_src', 'Latitude_src',
                                             'Longitude_tgt', 'Latitude_tgt', 'Distancia'])
        self.assertAlmostEqual(out.Distancia[0], 1.5, places=1)
        self.assertTrue(pd.isna(out.Distancia[1]))
        self.assertEqual(out.Regional.tolist(), ['Metro East', 'Metro East'])


if __name__ == '__main__':
    unittest.main()
