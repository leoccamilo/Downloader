"""Missing LTE-to-NR frequency relations for Claro PR and Vivo."""

import argparse
import os
from pathlib import Path
import tempfile

import pandas as pd

from audit_exports import write_audit_excel
import regras_claro as rc


NODE_COLUMNS = ('eNB', 'ManagedElement')
SOURCE_COLUMNS = ('EUtranCell', 'CELL', 'EUtranCellTDD', 'EUtranCellFDD')
REF_COLUMNS = ('gUtranSyncSignalFrequencyRef', 'GUtranSyncSignalFrequencyRef')
FREQUENCY_IDS = ('gUtranSyncSignalFrequencyId', 'GUtranSyncSignalFrequencyId')
REPORT_COLUMNS = [
    'Regional', 'UF', 'eNB', 'EUtranCell', 'MO_class', 'gNB', 'NR_cells',
    'Missing_GUtranFreqRelation', 'GUtranSyncSignalFrequency', 'Existing_GUtranFreqRelations', 'Remarks',
]


def read_table(path, columns, required=()):
    separator = ',' if path.suffix.lower() == '.csv' else '\t'
    options = dict(sep=separator, dtype=str, keep_default_na=False, usecols=set(columns).__contains__)
    try:
        data = pd.read_csv(path, encoding='utf-8-sig', **options)
    except UnicodeDecodeError:
        data = pd.read_csv(path, encoding='latin-1', **options)
    for aliases in required:
        if not set(aliases).intersection(data):
            raise ValueError(f'{path.name}: falta a coluna {"/".join(aliases)}.')
    return data


def coalesce(data, *columns):
    result = pd.Series('', index=data.index, dtype=str)
    for column in columns:
        if column in data:
            result = result.mask(result.eq(''), data[column].str.strip())
    return result


def number(values):
    """Canonical decimal integers, including numeric columns saved as floats."""
    digits = values.str.fullmatch(r'\d+(?:\.0+)?')
    normalized = values.where(digits, '').str.replace(r'\.0+$', '', regex=True).str.lstrip('0')
    return normalized


def state(values, label, numeric=None):
    values = values.str.upper()
    return (values.eq(label) | values.str.fullmatch(rf'\d+\s*\(\s*{label}\s*\)')
            | values.eq(numeric))


def physical_site(operator, cells, nodes, uf, prefix):
    if operator == 'claro':
        return rc.site_da_celula_serie(cells, nodes).where(nodes.ne(''), '')
    # Vivo PSCell convention: use the guest cell site in a Hotel de BTS,
    # falling back to the host for cell names outside the naming convention.
    valid_cell = cells.str.slice(prefix + 3).str.fullmatch(r'\d{1,3}')
    host = nodes.str.slice(1, 4)
    code = cells.str.slice(prefix, prefix + 3).where(valid_cell, host)
    return (uf + code).where(uf.ne('') & code.str.len().eq(3), '')


def load_lte(path, operator):
    columns = (*NODE_COLUMNS, 'CELL', 'UF', 'Regional', 'Tipo', 'administrativeState')
    data = read_table(path, columns, (NODE_COLUMNS, ('CELL',), ('Tipo',), ('administrativeState',)))
    data = data.loc[state(coalesce(data, 'administrativeState'), 'UNLOCKED', '1')]
    node, cell = coalesce(data, *NODE_COLUMNS), coalesce(data, 'CELL')
    uf = coalesce(data, 'UF')
    region = coalesce(data, 'Regional')
    if operator == 'claro':
        uf = rc.municipio_serie(node)
        region = uf.map(rc.regiao)
    else:
        uf = uf.mask(uf.eq(''), node.str[-2:])
    site = physical_site(operator, cell, node, uf, 1)
    kind = coalesce(data, 'Tipo').str.upper().map({
        'TDD': 'EUtranCellTDD', 'FDD': 'EUtranCellFDD',
        'EUTRANCELLTDD': 'EUtranCellTDD', 'EUTRANCELLFDD': 'EUtranCellFDD',
    }).fillna('')
    lte = pd.DataFrame(dict(eNB=node, EUtranCell=cell, UF=uf, Regional=region, MO_class=kind, site=site))
    lte = lte.loc[node.ne('') & cell.ne('') & site.ne('')]
    if operator == 'claro':
        # LAA (B46) e so SCell, nunca ancora de EN-DC: nao precisa de GUtranFreqRelation.
        lte = lte.loc[~rc.eh_laa_serie(lte.EUtranCell)]
    if lte.MO_class.eq('').any():
        raise ValueError(f'{path.name}: há células LTE sem Tipo FDD/TDD válido.')
    return lte.drop_duplicates(['eNB', 'EUtranCell'])


def ssb_from_du(path, active):
    cell_ids = ('nRCellDUId', 'NRCellDUId')
    fields = ('ssbFrequency', 'ssbFrequencyAutoSelected', 'ssbSubCarrierSpacing')
    data = read_table(path, (*NODE_COLUMNS, *cell_ids, *fields), (NODE_COLUMNS, cell_ids, ('ssbFrequency',)))
    configured = coalesce(data, fields[0])
    arfcn = number(configured).mask(configured.str.fullmatch(r'0+(?:\.0+)?'), number(coalesce(data, fields[1])))
    ssb = pd.DataFrame(dict(gNB=coalesce(data, *NODE_COLUMNS), NR_cells=coalesce(data, *cell_ids),
                            du_arfcn=arfcn, du_scs=number(coalesce(data, fields[2]))))
    key = ['gNB', 'NR_cells']
    ssb = ssb.loc[ssb.du_arfcn.ne('')].drop_duplicates().merge(active[key].drop_duplicates(), on=key)
    if ssb.duplicated(key).any():
        raise ValueError(f'{path.name}: há mais de uma frequência SSB configurada para a mesma célula NR.')
    return ssb


def load_nr(path, operator, lte_sites):
    cell_ids = ('nRCellCUId', 'NRCellCUId')
    ref_fields = ('nRFrequencyRef', 'nRFrequencyId', 'nRFrequency')
    columns = (*NODE_COLUMNS, *cell_ids, 'UF', 'cellState', *ref_fields)
    data = read_table(path, columns, (NODE_COLUMNS, cell_ids, ('cellState',), ref_fields))
    data = data.loc[state(coalesce(data, 'cellState'), 'ACTIVE')]
    node, cell = coalesce(data, *NODE_COLUMNS), coalesce(data, *cell_ids)
    uf = coalesce(data, 'UF')
    uf = uf.mask(uf.eq(''), node.str[-2:])
    site = physical_site(operator, cell, node, uf, 2)
    if operator == 'vivo':
        site = site.where(~cell.str.startswith(('5R', '5U', '5Z')), '')
    ref = coalesce(data, 'nRFrequencyRef')
    label = ref.str.extract(r'(?:^|,)(?:vsData)?NRFrequency=([^,]+)', expand=False).fillna('').str.strip()
    label = label.mask(ref.eq(''), coalesce(data, 'nRFrequencyId', 'nRFrequency'))
    parts = label.str.extract(r'^(?P<arfcn>\d+)(?:-(?P<scs>\d+))?$').fillna('')
    nr = pd.DataFrame(dict(gNB=node, NR_cells=cell, site=site,
                           arfcn=number(parts.arfcn), scs=number(parts.scs)))
    nr = nr.loc[node.ne('') & cell.ne('') & site.isin(lte_sites)].drop_duplicates()
    du_path = path.with_name('NRCellDU.txt')
    if du_path.is_file():
        nr = nr.merge(ssb_from_du(du_path, nr), on=['gNB', 'NR_cells'], how='left', validate='many_to_one')
        nr['arfcn'] = nr.du_arfcn.fillna(nr.arfcn)
        nr['scs'] = nr.scs.where(nr.du_scs.fillna('').eq(''), nr.du_scs)
    without_ssb = nr.arfcn.eq('')
    if without_ssb.any():
        example = nr.loc[without_ssb].iloc[0]
        raise ValueError(f'{path.name}: {without_ssb.sum():,} células NR ativas sem ARFCN SSB resolvido. '
                         f'Exemplo: {example.gNB}/{example.NR_cells}.')
    nr['sync'] = nr.arfcn + ('-' + nr.scs).where(nr.scs.ne(''), '')
    return nr


def configured_frequencies(path):
    """Use the referenced object when the optional GUtranSyncSignalFrequency dump exists."""
    if not path.is_file():
        return {}
    arfcns = ('ssbFrequency', 'arfcn')
    table = read_table(path, (*NODE_COLUMNS, *FREQUENCY_IDS, *arfcns),
                       (NODE_COLUMNS, FREQUENCY_IDS, arfcns))
    configured = pd.DataFrame(dict(node=coalesce(table, *NODE_COLUMNS), label=coalesce(table, *FREQUENCY_IDS),
                                   arfcn=number(coalesce(table, *arfcns)))).drop_duplicates()
    keys = configured.node.ne('') & configured.label.ne('')
    configured = configured.loc[keys]
    if configured.duplicated(['node', 'label']).any():
        raise ValueError(f'{path.name}: conflito de ARFCN para o mesmo nó e objeto.')
    return configured.set_index(['node', 'label']).arfcn.to_dict()


def existing_relations(path, expected):
    source = ['eNB', 'EUtranCell']
    derived = ('GUtranSyncSignalFrequency', 'GUtranFrequency')
    data = read_table(path, (*NODE_COLUMNS, *SOURCE_COLUMNS, *REF_COLUMNS, *derived),
                      (NODE_COLUMNS, SOURCE_COLUMNS, (*REF_COLUMNS, *derived)))
    data['eNB'] = coalesce(data, *NODE_COLUMNS)
    data['EUtranCell'] = coalesce(data, *SOURCE_COLUMNS)
    if (data.eNB.eq('') | data.EUtranCell.eq('')).any():
        raise ValueError(f'{path.name}: há relações sem nó ou célula LTE de origem.')
    data = data.merge(expected[source].drop_duplicates(), on=source)
    ref = coalesce(data, *REF_COLUMNS)
    label = ref.str.extract(r'(?:^|,)(?:vsData)?GUtranSyncSignalFrequency=([^,]+)', expand=False)
    label = label.fillna('').str.strip()
    processed_sync = coalesce(data, 'GUtranSyncSignalFrequency')
    label = label.mask(ref.eq(''), processed_sync)
    # Existing dumps generally omit the frequency MO. The standard referenced
    # ID is ARFCN-SCS, sometimes followed by further numeric fields in Vivo.
    # The GUtranFreqRelationId is a separate label and is never used here.
    arfcn = label.str.extract(r'^(\d+)(?:-\d+)+$', expand=False).fillna('')
    legacy_arfcn = number(coalesce(data, 'GUtranFrequency'))
    arfcn = number(arfcn)
    arfcn = arfcn.mask(ref.eq('') & arfcn.eq(''), legacy_arfcn)
    frequencies = configured_frequencies(path.with_name('GUtranSyncSignalFrequency.txt'))
    if frequencies:
        ref_node = ref.str.extract(r'(?:^|,)MeContext=([^,]+)', expand=False)
        ref_node = ref_node.fillna(ref.str.extract(r'(?:^|,)ManagedElement=([^,]+)', expand=False))
        ref_node = ref_node.fillna(data.eNB).str.strip()
        configured = pd.Series(
            [frequencies.get(key) for key in zip(ref_node, label)], index=data.index, dtype='object')
        arfcn = arfcn.where(configured.isna(), configured)
    unknown = arfcn.eq('')
    if unknown.any():
        example = data.loc[unknown, source].iloc[0]
        item = label.loc[unknown].iloc[0] or ref.loc[unknown].iloc[0] or 'sem referência'
        raise ValueError(f'{path.name}: {unknown.sum():,} relações sem ARFCN resolvido. '
                         f'Exemplo: {example.eNB}/{example.EUtranCell} ({item}).')
    return data[source].assign(arfcn=arfcn).drop_duplicates()


def joined_names(values):
    return ', '.join(sorted(set(values)))


def audit(operator, relations_path, nr_path, inventory_path):
    lte = load_lte(inventory_path, operator)
    nr = load_nr(nr_path, operator, set(lte.site))
    nr = nr.groupby(['site', 'arfcn'], as_index=False).agg(
        gNB=('gNB', joined_names), NR_cells=('NR_cells', joined_names), sync=('sync', joined_names))
    expected = lte.merge(nr, on='site')
    existing = existing_relations(relations_path, expected)
    source = ['eNB', 'EUtranCell']
    comparison = expected.merge(existing, on=[*source, 'arfcn'], how='left', indicator=True)
    missing = comparison.loc[comparison['_merge'].eq('left_only')].copy()
    summary = existing.groupby(source, as_index=False).agg(
        Existing_GUtranFreqRelations=('arfcn', joined_names))
    missing = missing.merge(summary, on=source, how='left')
    missing['Existing_GUtranFreqRelations'] = missing.Existing_GUtranFreqRelations.fillna('')
    missing = missing.rename(columns={'arfcn': 'Missing_GUtranFreqRelation', 'sync': 'GUtranSyncSignalFrequency'})
    missing['Remarks'] = 'Co-site NR cell(s) ' + missing.NR_cells + ' use this SSB frequency'
    print(f'Pares célula LTE / frequência NR verificados: {len(expected):,}. '
          f'Relações ausentes: {len(missing):,}.', flush=True)
    return missing[REPORT_COLUMNS].sort_values(
        ['Regional', 'UF', *source, 'Missing_GUtranFreqRelation'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operator', choices=('vivo', 'claro'))
    parser.add_argument('relations', type=Path)
    parser.add_argument('nr', type=Path)
    parser.add_argument('inventory', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = audit(args.operator, args.relations, args.nr, args.inventory)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=args.output.stem + '_', suffix='.xlsx', dir=args.output.parent)
    os.close(fd)
    try:
        write_audit_excel(result, temporary, index=False, engine='openpyxl')
        os.replace(temporary, args.output)
    finally:
        Path(temporary).unlink(missing_ok=True)


if __name__ == '__main__':
    main()
