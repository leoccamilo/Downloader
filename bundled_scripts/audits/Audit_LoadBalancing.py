"""Adaptation of LoadBalancing.sql and the Vivo loadBalancing.xlsx report."""

import argparse
from collections import defaultdict
import os
from pathlib import Path
import re
import tempfile

import pandas as pd

from audit_exports import write_audit_excel
import regras_claro as rc


CHUNK_ROWS = 100_000
DISABLED = re.compile(r'(?:NOT_ALLOWED(?:\s*\(\s*0\s*\))?|0(?:\.0+)?(?:\s*\(\s*NOT_ALLOWED\s*\))?)')
CGI = re.compile(r'\d{5,6}-\d+-\d+')
NODE_ID = re.compile(r'\d{5,6}-\d+')
VIVO_CARRIERS = {1575, 1700, 1800, 1900, 2800, 3200, 3350, 3375, 9485, 9510}
NODE_COLUMNS = ('eNB', 'ManagedElement')
RELATION_COLUMNS = ('EUtranCellRelationId', 'eUtranCellRelationId')
CELL_COLUMNS = ('CELL', 'EUtranCell', 'EUtranCellFDD', 'EUtranCellTDD')
REPORT_COLUMNS = [
    'UF', 'MUNICIPIO', 'eNB_NAME', 'Cell_src', 'earfcndl_src', 'sCellCandidate', 'loadBalancing',
    'Cell_tgt', 'chave_name', 'Cell_tgt2', 'PCI_tgt', 'earfcndl_target', 'mcc_tgt', 'mnc_tgt',
    'tac_tgt', 'administrativeState', 'BANDA_src', 'BANDA_tgt', 'NUM_CARRIER_src', 'Tipo',
    'Teste_co-sector', 'eNB_tgt', 'EUtranCellRelationId', 'neighborCellRef',
]


def value(row, *columns):
    return next((row[name].strip() for name in columns if row.get(name, '').strip()), '')


def read_tsv(path, columns, required=()):
    with pd.read_csv(path, sep='\t', dtype=str, keep_default_na=False, usecols=set(columns).__contains__,
                     encoding='utf-8-sig', encoding_errors='replace', chunksize=CHUNK_ROWS) as chunks:
        for chunk in chunks:
            for aliases in required:
                if not set(aliases).intersection(chunk.columns):
                    raise ValueError(f'{path.name}: falta a coluna {"/".join(aliases)}.')
            yield chunk


def integer(text):
    return int(text.split('.')[0]) if re.fullmatch(r'\d+(?:\.0+)?', text) else None


def unique_index(index, key, target):
    # A duplicated identifier is usable only if it always points to the same cell or node.
    if index.setdefault(key, target) != target:
        index[key] = None


def load_inventory(path, operator):
    columns = (*NODE_COLUMNS, 'CELL', 'earfcndl', 'CGI', 'UF', 'MUNICIPIO', 'PCI',
               'tac', 'Tipo', 'administrativeState')
    for encoding in ('utf-8-sig', 'latin-1'):
        try:
            table = pd.read_csv(path, dtype=str, keep_default_na=False, encoding=encoding,
                                usecols=set(columns).__contains__)
            break
        except UnicodeDecodeError:
            if encoding == 'latin-1':
                raise
    if not {'CELL', 'earfcndl', 'CGI'}.issubset(table) or not set(NODE_COLUMNS).intersection(table):
        raise ValueError(f'{path.name}: são necessários CELL, earfcndl, CGI e eNB ou ManagedElement.')

    cells, cgis, names, nodes = {}, {}, {}, {}
    carriers = defaultdict(set)
    for cell in table.to_dict('records'):
        node, name = value(cell, *NODE_COLUMNS), value(cell, 'CELL')
        if not node or not name:
            continue
        uf = value(cell, 'UF') or (rc.municipio(node) if operator == 'claro' else node[-2:])
        earfcn, cgi = integer(value(cell, 'earfcndl')), value(cell, 'CGI')
        if operator == 'claro':
            site = rc.site_da_celula(name, node)
            sector = rc.setor(name)
            group = (site, sector)
            carrier_site = site
            band = rc.portadora_rotulo(rc.portadora(name))
        else:
            # The saved Vivo SQL uses the same eNB, cell site code and raw sector digit.
            site = node
            sector = name[-1] if len(name) >= 5 and name[-1].isdigit() else ''
            group = (node, name[1:4], sector)
            carrier_site = (uf, node[1:4])
            band = {1250: 1800, 1800: 1800, 1900: 1900}.get(
                earfcn, {'3': 2600, '9': 700, '4': 2100, '5': 2100}.get(str(earfcn)[0]))
        cell.update(node=node, name=name, uf=uf, cgi=cgi, earfcn=earfcn, site=site, sector=sector,
                    group=group, carrier_site=carrier_site, band=band)
        key = (node, name)
        cells[key] = cell
        unique_index(names, name, key)
        if CGI.fullmatch(cgi):
            unique_index(cgis, cgi, key)
            unique_index(nodes, cgi.rsplit('-', 1)[0], node)
        # NUM_CARRIER: portadoras FDD do site, como na Vivo (TDD fica de fora). Na
        # Claro nao ha lista fixa de EARFCN; B41/B46/B48 sao TDD.
        if (earfcn is not None and value(cell, 'Tipo').upper() != 'TDD'
                and (operator == 'claro' or earfcn in VIVO_CARRIERS)):
            carriers[carrier_site].add(earfcn)
    if not cells:
        raise ValueError(f'{path.name}: inventário sem células LTE.')
    return cells, cgis, names, nodes, carriers


def external_node_ids(path, source_nodes):
    if not path.is_file():
        return {}
    labels = ('ExternalENodeBFunctionId', 'externalENodeBFunctionId')
    mcc = ('pLMNId_mcc', 'eNodeBPlmnId_mcc')
    mnc = ('pLMNId_mnc', 'eNodeBPlmnId_mnc')
    mnc_length = ('pLMNId_mncLength', 'eNodeBPlmnId_mncLength')
    node_ids = ('eNodeBId', 'eNBId')
    result = {}
    for chunk in read_tsv(path, (*NODE_COLUMNS, *labels, *mcc, *mnc, *mnc_length, *node_ids)):
        for row in chunk.to_dict('records'):
            source = value(row, *NODE_COLUMNS)
            if source not in source_nodes:
                continue
            label = value(row, *labels)
            country, network = value(row, *mcc), value(row, *mnc)
            width = integer(value(row, *mnc_length))
            enb_id = integer(value(row, *node_ids))
            if label and country.isdigit() and network.isdigit() and enb_id is not None:
                network = network.zfill(width) if width in (2, 3) else network
                unique_index(result, (source, label), f'{country}{network}-{enb_id}')
    return result


def external_cell_ids(directory, pending):
    result = {}
    for kind in ('ExternalEUtranCellFDD', 'ExternalEUtranCellTDD'):
        wanted = {key[1:] for key in pending if key[0] == kind}
        path = directory / f'{kind}.txt'
        if not wanted or not path.is_file():
            continue
        labels = (kind + 'Id', kind[0].lower() + kind[1:] + 'Id')
        columns = (*NODE_COLUMNS, *labels, 'ExternalENodeBFunction', 'localCellId')
        wanted_labels = {key[-1] for key in wanted}
        for chunk in read_tsv(path, columns):
            matches = chunk.reindex(columns=labels, fill_value='').isin(wanted_labels).any(axis=1)
            for row in chunk.loc[matches].to_dict('records'):
                key = (value(row, *NODE_COLUMNS), value(row, 'ExternalENodeBFunction'), value(row, *labels))
                if key in wanted:
                    cell_id = integer(value(row, 'localCellId'))
                    if cell_id is not None:
                        unique_index(result, (kind, *key), cell_id)
    return result


def dn_fields(dn):
    return {key.strip().removeprefix('vsData'): val.strip()
            for component in dn.split(',') for key, _, val in (component.partition('='),) if val}


def audit(operator, relations_path, inventory_path):
    cells, cgis, names, nodes, carriers = load_inventory(inventory_path, operator)
    directory = relations_path.parent
    external_nodes = external_node_ids(directory / 'ExternalENodeBFunction.txt', {node for node, _ in cells})
    pending = defaultdict(list)
    findings = {}

    def add(source, target_key, relation, frequency_label, candidate, ref):
        target = cells.get(target_key)
        if not target or source is target or not source['sector'] or source['group'] != target['group']:
            return
        target_plmn = target['cgi'].split('-')[0] if CGI.fullmatch(target['cgi']) else ''
        cell_type = 'TDD' if value(source, 'Tipo').upper() == 'TDD' else 'FDD'
        mo = f"EUtranCell{cell_type}={source['name']},EUtranFreqRelation={frequency_label},EUtranCellRelation={relation}"
        municipality = value(target, 'MUNICIPIO') or (rc.nome_municipio(target['uf']) if operator == 'claro' else '')
        key = (source['node'], source['name'], target['node'], target['name'])
        findings.setdefault(key, (
            source['uf'], municipality, source['node'], source['name'], source['earfcn'], candidate,
            'NOT_ALLOWED', target['name'], mo, target['name'], integer(value(target, 'PCI')), target['earfcn'],
            target_plmn[:3], target_plmn[3:], integer(value(target, 'tac')), value(target, 'administrativeState'),
            source['band'], target['band'], len(carriers[source['carrier_site']]), 'co-sector', 1,
            target['node'], relation, ref,
        ))

    columns = (*NODE_COLUMNS, *CELL_COLUMNS, *RELATION_COLUMNS, 'loadBalancing', 'neighborCellRef',
               'EUtranFreqRelation', 'sCellCandidate', 'NRCell', 'MO')
    checked = missing_source = 0
    required = (NODE_COLUMNS, (*CELL_COLUMNS, 'MO'), (*RELATION_COLUMNS, 'MO'), ('loadBalancing',))
    for chunk in read_tsv(relations_path, columns, required):
        disabled = chunk.loadBalancing.str.strip().str.upper().str.fullmatch(DISABLED)
        for row in chunk.loc[disabled].to_dict('records'):
            source_dn = dn_fields(value(row, 'MO'))
            node = value(row, *NODE_COLUMNS) or source_dn.get('ManagedElement', '')
            name = value(row, *CELL_COLUMNS) or source_dn.get('EUtranCellFDD', source_dn.get('EUtranCellTDD', ''))
            if not name and (value(row, 'NRCell') or 'NRCellCU' in source_dn):
                continue
            checked += 1
            source = cells.get((node, name))
            if source is None:
                missing_source += 1
                continue
            if not source['sector']:
                continue
            relation = value(row, *RELATION_COLUMNS) or source_dn.get('EUtranCellRelation', '')
            freq = value(row, 'EUtranFreqRelation') or source_dn.get('EUtranFreqRelation', '')
            ref = value(row, 'neighborCellRef')
            details = (relation, freq, value(row, 'sCellCandidate'), ref)
            fields = dn_fields(ref)
            local = fields.get('EUtranCellFDD') or fields.get('EUtranCellTDD')
            if local:
                add(source, (fields.get('MeContext') or fields.get('ManagedElement') or node, local), *details)
                continue
            kind = next((tag for tag in ('ExternalEUtranCellFDD', 'ExternalEUtranCellTDD') if tag in fields), '')
            if not kind:
                if not ref:
                    add(source, cgis.get(relation) if CGI.fullmatch(relation) else (node, relation), *details)
                continue

            label, external = fields[kind], fields.get('ExternalENodeBFunction', '')
            external_key = (node, external)
            if external_key in external_nodes and external_nodes[external_key] is None:
                continue
            # Prefer attributes. Older exports can lack the external MO attributes;
            # in those files the original audit supports labels in exact CGI format.
            prefix = external_nodes.get(external_key)
            if not prefix:
                prefix = external if NODE_ID.fullmatch(external) else label.rsplit('-', 1)[0] if CGI.fullmatch(label) else ''
            target_node = nodes.get(prefix)
            if prefix and not target_node:
                continue
            if target_node and (rc.site_do_no(target_node) if operator == 'claro' else target_node) != source['site']:
                continue
            pending[(kind, node, external, label)].append((source, prefix, target_node, details))

    local_ids = external_cell_ids(directory, pending)
    for ext_key, matches in pending.items():
        label = ext_key[-1]
        for source, prefix, target_node, details in matches:
            if ext_key in local_ids:
                cell_id = local_ids[ext_key]
                target = cgis.get(f'{prefix}-{cell_id}') if prefix and cell_id is not None else None
            elif CGI.fullmatch(label):
                target = cgis.get(label) if not prefix or label.rsplit('-', 1)[0] == prefix else None
            else:
                target = (target_node, label) if target_node else names.get(label)
            add(source, target, *details)
    if checked and checked == missing_source:
        raise ValueError(f'{relations_path.name}: nenhuma origem com loadBalancing desabilitado consta no inventário LTE.')
    print(f'Relações LTE com loadBalancing desabilitado: {checked:,}. Origens ausentes no inventário: {missing_source:,}.',
          flush=True)
    frame = pd.DataFrame(findings.values(), columns=REPORT_COLUMNS)
    return frame.sort_values(['UF', 'MUNICIPIO', 'eNB_NAME', 'Cell_src', 'Cell_tgt', 'eNB_tgt'])


def save_report(frame, operator, output):
    if operator == 'vivo':
        sp = frame.UF.eq('SP')
        sheets = [('loadBalancing SP', frame[sp]), ('loadBalancing MG_BASE_N', frame[~sp])]
    else:
        sheets = [('loadBalancing Claro', frame)]
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=output.stem + '_', suffix='.xlsx', dir=output.parent)
    os.close(fd)
    try:
        with pd.ExcelWriter(temporary, engine='openpyxl') as writer:
            for sheet, rows in sheets:
                write_audit_excel(rows, writer, sheet_name=sheet, index=False, freeze_panes=(1, 0))
        os.replace(temporary, output)
    finally:
        Path(temporary).unlink(missing_ok=True)
    print(f'Relações co-setor sinalizadas: {len(frame):,}.', flush=True)


def main():
    parser = argparse.ArgumentParser(description='Audit de loadBalancing entre células LTE co-setor.')
    parser.add_argument('operator', choices=('vivo', 'claro'))
    parser.add_argument('relations', type=Path)
    parser.add_argument('inventory', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    save_report(audit(args.operator, args.relations, args.inventory), args.operator, args.output)


if __name__ == '__main__':
    main()
