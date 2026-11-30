"""Audit routing, failure behavior and notebook execution contracts."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

import audit_workflow as audits
import operator_profiles as op
import server_downloader as server


class LoadBalancingTests(unittest.TestCase):
    def test_vivo_checks_same_node_site_code_and_raw_sector(self):
        records = [
            ('MABC1_AM', 'TABC11', '72411-123-11', 1800),
            ('MABC1_AM', 'VABC11', '72411-123-21', 3350),
            ('MABC1_AM', 'ZABC14', '72411-123-34', 9510),
            ('MABC1_AM', 'VXYZ11', '72411-123-41', 3350),
            ('MABC2_AM', 'ZABC11', '72411-124-51', 9510),
        ]
        relations = [
            ('MABC1_AM', 'TABC11', 'wrong-label', '0.0', 'ManagedElement=MABC1_AM,vsDataEUtranCellFDD=VABC11'),
            ('MABC1_AM', 'TABC11', 'VABC11', 'NOT_ALLOWED', ''),
            ('MABC1_AM', 'TABC11', 'ZABC14', 'NOT_ALLOWED', ''),
            ('MABC1_AM', 'TABC11', 'VXYZ11', 'NOT_ALLOWED', ''),
            ('MABC1_AM', 'TABC11', '72411-124-51', 'NOT_ALLOWED', ''),
            ('MABC1_AM', 'VABC11', 'TABC11', 'OFFLOAD', ''),
        ]
        with tempfile.TemporaryDirectory() as directory:
            paths = audits.VivoPaths(op.vivo_folders(directory))
            self.write_inputs(paths, records, relations, 'references')
            with self.run_audit(paths) as workbook:
                self.assertEqual(workbook.sheet_names, ['loadBalancing SP', 'loadBalancing MG_BASE_N'])
                output = workbook.parse('loadBalancing MG_BASE_N')
                self.assertEqual(list(zip(output.Cell_src, output.Cell_tgt)), [('TABC11', 'VABC11')])
                self.assertEqual(output['earfcndl_target'].tolist(), [3350])
                self.assertEqual(output['EUtranCellRelationId'].tolist(), ['wrong-label'])

    def test_claro_uses_configured_external_target_and_sector_letter_across_nodes(self):
        records = [
            ('CAR1001_1', 'CAR1001_B66_4_RR_A_1', '330110-100-11', 66936),
            ('CAR1001_2', 'CAR1001_B41_4_RR_A_3', '330110-101-23', 40150),
            ('CAR1001_2', 'CAR1001_B41_4_RR_B_1', '330110-101-21', 40150),
            ('CAR1002_1', 'CAR1002_B66_4_RR_A_1', '330110-102-11', 66936),
        ]
        source = records[0][:2]
        prefix = 'vsDataExternalENodeBFunction=custom-node,vsDataExternalEUtranCellTDD='
        relations = [
            (*source, 'custom-relation', 'NOT_ALLOWED', prefix + '330110-101-21'),
            (*source, 'another-sector', 'NOT_ALLOWED', prefix + records[2][1]),
            (*source, '330110-102-11', 'NOT_ALLOWED', ''),
            (*source, 'CAR1001_B41_4_RR_A_3', 'ALLOWED', prefix + records[1][1]),
        ]
        with tempfile.TemporaryDirectory() as directory:
            paths = audits.ClaroPaths(directory)
            self.write_inputs(paths, records, relations, 'processed')
            raw = paths.folder('raw')
            (raw / 'ExternalENodeBFunction.txt').write_text(
                'ManagedElement\texternalENodeBFunctionId\tpLMNId_mcc\tpLMNId_mnc\teNodeBId\n'
                'CAR1001_1\tcustom-node\t330\t110\t101\n', encoding='utf-8')
            (raw / 'ExternalEUtranCellTDD.txt').write_text(
                'eNB\tExternalENodeBFunction\texternalEUtranCellTDDId\tlocalCellId\n'
                'CAR1001_1\tcustom-node\t330110-101-21\t23\n', encoding='utf-8')

            with self.run_audit(paths) as workbook:
                output = workbook.parse('loadBalancing Claro')
                self.assertEqual(output.Cell_tgt.tolist(), [records[1][1]])
                self.assertEqual(output.eNB_tgt.tolist(), ['CAR1001_2'])
                self.assertEqual(output.earfcndl_target.tolist(), [40150])

    def write_inputs(self, paths, records, relations, role):
        raw, inventory = paths.folder('raw'), paths.folder(role)
        raw.mkdir(parents=True)
        inventory.mkdir(parents=True)
        pd.DataFrame(records, columns=['eNB', 'CELL', 'CGI', 'earfcndl']).to_csv(
            inventory / 'EUtranCell_TDD_FDD.csv', index=False)
        pd.DataFrame(relations, columns=['ManagedElement', 'EUtranCell', 'eUtranCellRelationId',
                                         'loadBalancing', 'neighborCellRef']).to_csv(
            raw / 'EUtranCellRelation.txt', sep='\t', index=False)

    def run_audit(self, paths):
        item = audits.selected_audits(['load-balancing'], paths.operator)[0]
        self.assertEqual(audits.check_audit(item, 49, paths=paths), [])
        with redirect_stdout(StringIO()):
            result = audits.execute_audit(item, 49, paths=paths)
        return pd.ExcelFile(result[0])


class MissingGUtranFreqRelationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.relations = root / 'GUtranFreqRelation.txt'
        self.nr = root / 'NRCellCU.txt'
        self.inventory = root / 'EUtranCell_TDD_FDD.csv'
        self.output = root / 'report.xlsx'

    def fixtures(self, lte_rows, nr_rows, relation_rows):
        pd.DataFrame(lte_rows, columns=['eNB', 'CELL', 'Tipo', 'administrativeState']).to_csv(
            self.inventory, index=False, encoding='utf-8-sig')
        nr = pd.DataFrame(nr_rows, columns=['ManagedElement', 'nRCellDUId', 'cellState', 'nRFrequencyRef',
                                           'ssbFrequency', 'ssbFrequencyAutoSelected', 'ssbSubCarrierSpacing'])
        nr[['ManagedElement', 'nRCellDUId', 'cellState', 'nRFrequencyRef']].rename(
            columns={'nRCellDUId': 'nRCellCUId'}).to_csv(self.nr, index=False, sep='\t')
        nr.to_csv(self.nr.with_name('NRCellDU.txt'), index=False, sep='\t')
        pd.DataFrame(relation_rows, columns=['eNB', 'ManagedElement', 'EUtranCellFDD', 'EUtranCellTDD',
                                             'GUtranFreqRelationId', 'gUtranSyncSignalFrequencyRef']).to_csv(
            self.relations, index=False, sep='\t')

    def run_audit(self, operator):
        import sys
        item = audits.selected_audits(['missing-gutranfreq'], operator)[0]
        arguments = [item['path'], operator, str(self.relations), str(self.nr), str(self.inventory), str(self.output)]
        with patch.object(sys, 'argv', arguments), redirect_stdout(StringIO()):
            namespace = {'__name__': '__main__'}
            exec(compile(Path(item['path']).read_text(encoding='utf-8'), item['path'], 'exec'), namespace)
        return pd.read_excel(self.output, dtype=str).fillna('')

    def test_claro_checks_all_sectors_at_the_site_and_each_tdd_cell_separately(self):
        first, second, other = 'BAY1004_B41_4_RR_A_1', 'BAY1004_B41_4_RR_A_2', 'BAY1004_B48_4_MR_B_1'
        self.fixtures(
            [('BAY1004_2', cell, 'TDD', '1 (UNLOCKED)') for cell in [first, second, other]] + [
                ('BAY1004_1', 'BAY1004_B66_4_RR_A_1', 'FDD', 'LOCKED'),
                ('BAY1005_2', 'BAY1005_B48_4_MR_B_1', 'TDD', 'UNLOCKED')],
            [('BAY1004_3', 'BAY1004_261_5_MM_A_1', 'ACTIVE', 'NRFrequency=custom', '0.0', '2072827.0', '120'),
             ('BAY1004_3', 'BAY1004_261_5_MM_A_2', 'ACTIVE', 'NRFrequency=2072827-120', '2072827', '', '120'),
             ('BAY1004_3', 'BAY1004_261_5_MM_B_1', 'IDLE', 'NRFrequency=2076283-120', '2076283', '', '120')],
            [('', 'BAY1004_2', '', second, 'custom-relation', 'GUtranSyncSignalFrequency=2072827-120')],
        )
        result = self.run_audit('claro')
        self.assertEqual(result.EUtranCell.tolist(), [first, other])
        self.assertEqual(result.MO_class.tolist(), ['EUtranCellTDD'] * 2)
        self.assertEqual(result.GUtranSyncSignalFrequency.tolist(), ['2072827-120'] * 2)
        self.assertEqual(result.NR_cells.tolist(), ['BAY1004_261_5_MM_A_1, BAY1004_261_5_MM_A_2'] * 2)

    def test_vivo_checks_physical_site_in_hotels_and_uses_configured_arfcn(self):
        self.fixtures(
            [('MABC1_AM', 'TABC11', 'FDD', 'UNLOCKED'), ('MABC1_AM', 'VXYZ11', 'TDD', '1'),
             ('MABC1_AM', 'UXYZ13', 'FDD', 'LOCKED')],
            [('SXYZ1_AM', '5SXYZ12', 'ACTIVE', 'NRFrequency=627360-30', '627360', '', '30'),
             ('SXYZ1_AM', '5SXYZ13', 'ACTIVE', 'NRFrequency=628000-30', '', '', ''),
             ('SXYZ1_AM', '5RXYZ11', 'ACTIVE', 'NRFrequency=630000-30', '630000', '', '30')],
            [('MABC1_AM', '', '', 'VXYZ11', 'NR_628000',
              'ManagedElement=MABC1_AM,vsDataGUtranSyncSignalFrequency=custom')],
        )
        self.relations.with_name('GUtranSyncSignalFrequency.txt').write_text(
            'eNB\tGUtranSyncSignalFrequencyId\tssbFrequency\nMABC1_AM\tcustom\t627360\n',
            encoding='utf-8')
        result = self.run_audit('vivo')
        self.assertEqual(result.EUtranCell.tolist(), ['VXYZ11'])
        self.assertEqual(result.Missing_GUtranFreqRelation.tolist(), ['628000'])
        self.assertEqual(result.Existing_GUtranFreqRelations.tolist(), ['627360'])

    def test_unresolved_frequency_reference_preserves_previous_report(self):
        self.fixtures(
            [('MABC1_AM', 'TABC11', 'FDD', 'UNLOCKED')],
            [('MABC1_AM', '5SABC12', 'ACTIVE', 'NRFrequency=627360-30', '627360', '', '30')],
            [('MABC1_AM', '', 'TABC11', '', 'NR_627360', 'GUtranSyncSignalFrequency=unresolved')],
        )
        self.output.write_bytes(b'previous report')
        with self.assertRaisesRegex(ValueError, 'sem ARFCN resolvido'):
            self.run_audit('vivo')
        self.assertEqual(self.output.read_bytes(), b'previous report')

    def test_empty_relation_dump_and_report_without_findings(self):
        lte = [('MABC1_AM', 'TABC11', 'FDD', 'UNLOCKED')]
        nr = [('MABC1_AM', '5SABC12', 'ACTIVE', 'NRFrequency=627360-30', '', '', '')]
        self.fixtures(lte, nr, [])
        self.nr.with_name('NRCellDU.txt').unlink()
        result = self.run_audit('vivo')
        self.assertEqual(result.Missing_GUtranFreqRelation.tolist(), ['627360'])
        self.assertEqual(result.Existing_GUtranFreqRelations.tolist(), [''])
        self.fixtures(lte, nr, [('MABC1_AM', '', 'TABC11', '', 'custom', 'GUtranSyncSignalFrequency=627360-30')])
        self.assertTrue(self.run_audit('vivo').empty)
        self.fixtures(lte, [], [])
        self.assertTrue(self.run_audit('vivo').empty)


class CarrierAggregationTests(unittest.TestCase):
    def test_claro_uses_the_network_standard_in_the_four_parameters_where_it_differs(self):
        from bundled_scripts.audits.Audit_CarrierAggregation import CLARO_PR, VIVO_W27

        self.assertEqual({k for k in VIVO_W27 if CLARO_PR[k] != VIVO_W27[k]},
                         {'caPreemptionThreshold', 'dynamicSCellSelectionMethod',
                          'fourLayerMimoPreferred', 'pdcchEnhancedLaForVoLTE'})
        nodes = ('BAY1004_1', 'BAY1004_2', 'BAY1004_3')
        with tempfile.TemporaryDirectory() as directory:
            paths = audits.ClaroPaths(directory)
            raw = paths.folder('raw')
            raw.mkdir(parents=True)
            claro = {name: values[0] for name, values in CLARO_PR.items()}
            parameters = [dict(claro, eNB=nodes[0]),  # padrao da Claro: sem desvio, mesmo com 4 Tx
                          dict(claro, eNB=nodes[1], caPreemptionThreshold='50'),  # valor da Vivo
                          dict(claro, eNB=nodes[2], dynamicSCellSelectionMethod='PRIORITIZED')]
            pd.DataFrame(parameters).to_csv(raw / 'CarrierAggregationFunction.txt', sep='\t', index=False)
            pd.DataFrame([(n, 4) for n in nodes], columns=['ManagedElement', 'noOfTxAntennas']).to_csv(
                raw / 'SectorCarrier.txt', sep='\t', index=False)
            item = audits.selected_audits(['carrier-aggregation'], op.CLARO)[0]
            with redirect_stdout(StringIO()):
                output = audits.execute_audit(item, 27, paths=paths)[0]
            result = pd.read_excel(output)
        self.assertEqual(result.eNB.tolist(), list(nodes[1:]))
        self.assertEqual(result.UF.tolist(), ['BAY', 'BAY'])
        self.assertEqual(result.caPreemptionThreshold_C.tolist(), [1, 0])
        self.assertEqual(result.dynamicSCellSelectionMethod_C.tolist(), [0, 1])
        self.assertEqual(result.fourLayerMimoPreferred_C.tolist(), [0, 0])

    def test_w27_parameters_and_four_tx_condition_apply_per_enb_on_vivo(self):
        from bundled_scripts.audits.Audit_CarrierAggregation import VIVO_W27

        for operator, nodes, uf in (
            ('vivo', ('MABC1_AM', 'MABC2_AM', 'MABC3_AM'), 'AM'),
        ):
            with self.subTest(operator=operator), tempfile.TemporaryDirectory() as directory:
                paths = (audits.VivoPaths(op.vivo_folders(directory)) if operator == 'vivo'
                         else audits.ClaroPaths(directory))
                raw = paths.folder('raw')
                raw.mkdir(parents=True)
                baseline = {name: values[0] for name, values in VIVO_W27.items()}
                baseline.update(dynamicSCellSelectionMethod='1 (PRIORITIZED)', sCellSelectionMode='2.0',
                                fourLayerMimoPreferred='0 (FALSE)', caRateAdjustCoeff='5.0')
                parameters = [dict(baseline, eNB='', ManagedElement=nodes[0]),
                              dict(baseline, eNB=nodes[1], pdcchEnhancedLaForVoLTE='True'),
                              dict(baseline, eNB=nodes[2], caPreemptionThreshold='999')]
                pd.DataFrame(parameters).to_csv(raw / 'CarrierAggregationFunction.txt', sep='\t', index=False)
                pd.DataFrame([(nodes[0], 2), (nodes[0], 4), (nodes[1], 8)],
                             columns=['ManagedElement', 'noOfTxAntennas']).to_csv(
                                 raw / 'SectorCarrier.txt', sep='\t', index=False)
                item = audits.selected_audits(['carrier-aggregation'], operator)[0]
                self.assertEqual(audits.check_audit(item, 27, paths=paths), [])
                log = StringIO()
                with redirect_stdout(log):
                    output = audits.execute_audit(item, 27, paths=paths)[0]
                self.assertEqual(Path(output).name, 'Consistency Carrier Aggregation.xlsx')
                self.assertEqual(audits.resolved_files(item, 'outputs', 28, paths), [Path(output)])
                self.assertIn('Nós sem SectorCarrier no dump: 1', log.getvalue())
                with pd.ExcelFile(output) as workbook:
                    self.assertEqual(workbook.sheet_names, ['Consistency MO CA'])
                    result = workbook.parse()
                self.assertEqual(result.eNB.tolist(), list(nodes[:2]))
                self.assertEqual(result.UF.tolist(), [uf, uf])
                self.assertEqual(result.fourLayerMimoPreferred_C.tolist(), [1, 0])
                self.assertEqual(result.pdcchEnhancedLaForVoLTE_C.tolist(), [0, 1])
                self.assertEqual(result.filter(regex='_C$').sum(axis=1).tolist(), [1, 1])


class AuditWorkflowTests(unittest.TestCase):
    def test_scell_candidate_requires_only_its_active_report(self):
        item = next(item for item in audits.AUDITS if item['id'] == 'scell-candidate')
        self.assertEqual(item['outputs'], ['Vivo Reports/LTE/LTE Mobilidade/Audit_sCellCandidate.xlsx'])
        # The priority export is inside a multiline string, not executable code.
        import ast
        exports = []
        for _, source in audits.notebook_cells(item['path']):
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'to_excel':
                    exports.append(ast.unparse(node))
        self.assertFalse(any('scellpriority_Higa' in call for call in exports))

    def test_output_mapping_keeps_directory_separator_for_notebook_concatenation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            notebook = root / 'audit.ipynb'
            notebook.write_text(json.dumps({'cells': [{'cell_type': 'code', 'source': [
                "from pathlib import Path\nfolder = 'C:/Vivo Reports/Sites Novos/'\n",
                "Path(folder + 'report.xlsx').write_text('updated')\n"]}]}))
            item = dict(id='fixture', path=str(notebook), outputs=['Vivo Reports/Sites Novos/report.xlsx'])
            def mapped(path):
                return root / str(path).replace('\\', '/').replace('C:/', '')
            with redirect_stdout(StringIO()):
                audit_workflow_result = audits.execute_audit(item, 46, output_mapper=mapped)
            self.assertEqual(mapped(Path('C:/Vivo Reports/Sites Novos/report.xlsx')).read_text(), 'updated')

    def test_planning_includes_nearest_before_it(self):
        items = audits.selected_audits(['nrpci-planning'])
        self.assertEqual([item['id'] for item in items], ['nearest-nrpci', 'nrpci-planning'])
        with patch.object(audits, 'check_audit', return_value=[]) as check, \
             patch.object(audits, 'execute_audit', return_value=[]) as execute, redirect_stdout(StringIO()):
            audits.run_audits(['nrpci-planning'])
            self.assertEqual(execute.call_count, 2)
            self.assertIn(audits.resolved_files(items[0], 'outputs', 46)[0], check.call_args_list[1].args[2])

    def test_python_script_gets_its_own_arguments_and_restores_process_state(self):
        import sys
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'audit.py'
            output = Path(directory) / 'result.txt'
            source = ("from __future__ import annotations\nimport argparse\nfrom pathlib import Path\n"
                      "parser = argparse.ArgumentParser()\nparser.add_argument('--value', default='original')\n"
                      f"Path({str(output)!r}).write_text(parser.parse_args().value)\n")
            path.write_text(source)
            original_argv, original_path = sys.argv, sys.path[:]
            with redirect_stdout(StringIO()):
                audits.execute_audit(dict(id='script', path=str(path), outputs=[]), 46)
            self.assertEqual(output.read_text(), 'original')
            self.assertIs(sys.argv, original_argv)
            self.assertEqual(sys.path, original_path)
            self.assertEqual(path.read_text(), source)

    def test_python_script_nonzero_exit_is_reported_as_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'failure.py'
            path.write_text('raise SystemExit(2)')
            with redirect_stdout(StringIO()), self.assertRaisesRegex(RuntimeError, 'código 2'):
                audits.execute_audit(dict(id='script', path=str(path), outputs=[]), 46)

    def test_selection_uses_registered_order_and_rejects_unknown_notebooks(self):
        identifiers = [item['id'] for item in audits.AUDITS]
        self.assertEqual([item['id'] for item in audits.selected_audits(identifiers[::-1])], identifiers)
        for invalid in ([], None, ['../../other.ipynb'], 'capacity-state', [1]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                audits.selected_audits(invalid)

    def test_preflight_checks_whole_batch_before_writing_reports(self):
        items = audits.AUDITS[:2]
        with patch.object(audits, 'check_audit', side_effect=[[], ['Missing input']]), \
             patch.object(audits, 'execute_audit') as execute, redirect_stdout(StringIO()):
            with self.assertRaisesRegex(ValueError, 'Nenhum audit'):
                audits.run_audits([item['id'] for item in items])
            execute.assert_not_called()

    def test_runtime_failure_stops_later_audits(self):
        items = audits.AUDITS[:3]
        with patch.object(audits, 'check_audit', return_value=[]), \
             patch.object(audits, 'execute_audit', side_effect=[['report.xlsx'], RuntimeError('bad schema')]) as execute, \
             redirect_stdout(StringIO()) as log:
            with self.assertRaisesRegex(RuntimeError, 'bad schema'):
                audits.run_audits([item['id'] for item in items])
            self.assertEqual(execute.call_count, 2)
            events = [json.loads(line.split('=', 1)[1]) for line in log.getvalue().splitlines() if line.startswith('AUDIT_EVENT=')]
            self.assertEqual([event['status'] for event in events], ['completed', 'failed'])
            self.assertNotIn('AUDITS COMPLETED.', log.getvalue())

    def test_notebook_keeps_cell_state_and_original_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            notebook = root / 'audit.ipynb'
            output = root / 'result.txt'
            notebook.write_text(json.dumps({'cells': [
                {'cell_type': 'code', 'source': ['value = 40\n']},
                {'cell_type': 'markdown', 'source': ['Documentation']},
                {'cell_type': 'code', 'source': ['from pathlib import Path\n', f'Path({str(output)!r}).write_text(str(value + 2))\n']},
            ]}), encoding='utf-8')
            original = notebook.read_bytes()
            item = dict(id='fixture', path=str(notebook), outputs=[])
            with redirect_stdout(StringIO()):
                audits.execute_audit(item, 46)
            self.assertEqual(output.read_text(), '42')
            self.assertEqual(notebook.read_bytes(), original)

    def test_exception_reports_notebook_and_cell(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'broken.ipynb'
            path.write_text(json.dumps({'cells': [{'cell_type': 'code', 'source': ["raise ValueError('invalid input')"]}]}))
            with redirect_stdout(StringIO()), self.assertRaisesRegex(RuntimeError, 'broken.ipynb, célula 0: invalid input'):
                audits.execute_audit(dict(id='broken', path=str(path), outputs=[]), 46)

    def test_missing_report_is_a_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'empty.ipynb'
            path.write_text(json.dumps({'cells': []}))
            item = dict(id='empty', path=str(path), outputs=['Vivo Reports/report.xlsx'])
            with self.assertRaisesRegex(RuntimeError, 'Relatório não foi gerado'):
                audits.execute_audit(item, 46, lambda p: Path(directory) / p.name)

    def test_api_rejects_arbitrary_paths_and_busy_workflow(self):
        client = server.app.test_client()
        self.assertEqual(client.post('/api/run-audits', json={'audit_ids': ['C:/arbitrary.ipynb']}).status_code, 400)
        self.assertEqual(client.post('/api/run-audits', json=['unexpected']).status_code, 400)
        self.assertEqual(client.post('/api/run-audits', json={}).status_code, 400)
        server._workflow_lock.acquire()
        try:
            self.assertEqual(client.post('/api/run-audits', json={'audit_ids': [audits.AUDITS[0]['id']]}).status_code, 409)
        finally:
            server._workflow_lock.release()

    def test_old_report_does_not_count_as_a_successful_run(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'empty.ipynb'
            path.write_text(json.dumps({'cells': []}))
            (Path(directory) / 'report.xlsx').write_text('old result')
            item = dict(id='empty', path=str(path), outputs=['Vivo Reports/report.xlsx'])
            with self.assertRaisesRegex(RuntimeError, 'não foi atualizado'):
                audits.execute_audit(item, 46, lambda p: Path(directory) / p.name)

    def test_api_streams_exit_failure_and_releases_lock(self):
        client = server.app.test_client()
        def fake_script(*args):
            yield 'notebook failed\n'
            return 1
        with patch.object(server, '_stream_checked_script', fake_script):
            response = client.post('/api/run-audits', json={'audit_ids': [audits.AUDITS[0]['id']]})
            self.assertIn(b'AUDITS FAILED.', response.data)
            response.close()
        self.assertFalse(server._workflow_lock.locked())


if __name__ == '__main__':
    unittest.main()
