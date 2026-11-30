"""LTE CarrierAggregationFunction audit for Vivo and Claro PR."""

import argparse
import os
from pathlib import Path
import tempfile

import pandas as pd

from audit_exports import write_audit_excel
import regras_claro as rc


# The first worksheet embeds these accepted values in its Power Query SQL.
# The fourLayerMimoPreferred check is conditional on the largest SectorCarrier
# antenna count on the eNB, including cases where that count is greater than 4.
VIVO_W27 = {
    'caPreemptionThreshold': (50,),
    'caRateAdjustCoeff': (5, 10),
    'caUsageLimit': (300, 65535),
    'dynamicSCellSelectionMethod': ('PRIORITIZED',),
    'enhancedSelectionOfMimoAndCa': ('TRUE',),
    'fourLayerMimoPreferred': ('TRUE',),
    'pdcchEnhancedLaForVoLTE': ('FALSE',),
    'sCellActDeactDataThres': (10, 100),
    'sCellActDeactDataThresHyst': (7, 90),
    'sCellActDeactUlDataThresh': (50, 100),
    'sCellActDeactUlDataThreshHyst': (45, 90),
    'sCellActProhibitTimer': (10, 200),
    'sCellDeactDelayTimer': (50,),
    'sCellDeactOutOfCoverageTimer': (100, 680),
    'sCellDeactProhibitTimer': (200,),
    'sCellScheduleSinrThres': (-200, -2.5, 0),
    # The Vivo CA alignment script sends code 2 for its accepted mode.
    'sCellSelectionMode': ('ACK_SEQUENTIAL_SCELL_SELECTION', 'ACK_SIMULTANEOUS_SCELL_SELECTION', '2'),
    'waitForAdditionalSCellOpportunity': (2000, 10000, 5000),
    'waitForBetterSCellRep': (1000,),
    'waitForCaOpportunity': (2000, 10000, 5000),
}

# Claro PR: os mesmos valores da Vivo, menos os 4 parametros em que a rede da
# Claro tem OUTRO padrao, uniforme na ilha inteira (CarrierAggregationFunction da
# rede inteira, 30/11/2026, 2.202 nos). Medir a Claro com o valor da Vivo marcaria
# o padrao da rede como erro (1.843 nos "fora" antes desta tabela).
#   caPreemptionThreshold        40 em 2.189 nos (50 em 13)
#   dynamicSCellSelectionMethod  GLOBAL_EVALUATION em 2.197 (PRIORITIZED 3, ROUND_ROBIN 2)
#   fourLayerMimoPreferred       FALSE em 2.202 (todos)
#   pdcchEnhancedLaForVoLTE      TRUE em 2.088 (FALSE em 114)
CLARO_PR = dict(
    VIVO_W27,
    caPreemptionThreshold=(40,),
    dynamicSCellSelectionMethod=('GLOBAL_EVALUATION',),
    fourLayerMimoPreferred=('FALSE',),
    pdcchEnhancedLaForVoLTE=('TRUE',),
)

FIELDS = tuple(VIVO_W27)
NODE_COLUMNS = ('eNB', 'ManagedElement')
COLUMN_ALIASES = {'enhancedSelectionOfMimoAndCa': 'enhancedSelectionOfMimoLayersAndCa'}


def read_tsv(path, columns):
    column_keys = {name.casefold() for name in columns}
    options = dict(sep='\t', usecols=lambda name: name.casefold() in column_keys,
                   dtype=str, keep_default_na=False)
    try:
        data = pd.read_csv(path, encoding='utf-8-sig', **options)
    except UnicodeDecodeError:
        data = pd.read_csv(path, encoding='latin-1', **options)
    data.columns = data.columns.str.casefold()
    return data


def field(data, *aliases):
    result = pd.Series('', index=data.index, dtype=str)
    for name in aliases:
        for i, column in enumerate(data.columns):
            if column == name.casefold():
                result = result.mask(result.eq(''), data.iloc[:, i].str.strip())
    return result


def node_key(data, operator, path):
    node = field(data, *NODE_COLUMNS)
    if node.eq('').any():
        raise ValueError(f'{path.name}: há registros sem eNB ou ManagedElement.')
    if operator == 'claro':
        uf = rc.municipio_serie(node)
    else:
        parsed_uf = field(data, 'UF')
        uf = parsed_uf.mask(parsed_uf.eq(''), node.str[-2:])
    return pd.DataFrame({'UF': uf, 'eNB': node})


def load_mo(path, operator):
    data = read_tsv(path, (*NODE_COLUMNS, 'UF', *FIELDS, *COLUMN_ALIASES.values()))
    result = node_key(data, operator, path)
    for name in FIELDS:
        aliases = (name, COLUMN_ALIASES[name]) if name in COLUMN_ALIASES else (name,)
        if not any(alias.casefold() in data for alias in aliases):
            raise ValueError(f'{path.name}: falta o parâmetro {name}.')
        result[name] = field(data, *aliases)
    result = result.drop_duplicates()
    if result.empty or result.duplicated(['UF', 'eNB']).any():
        raise ValueError(f'{path.name}: inventário vazio ou com valores conflitantes para o mesmo eNB.')
    return result


def load_antenna_counts(path, operator):
    antennas = 'noOfTxAntennas'
    data = read_tsv(path, (*NODE_COLUMNS, 'UF', antennas))
    if antennas.casefold() not in data:
        raise ValueError(f'{path.name}: falta o parâmetro {antennas}.')
    result = node_key(data, operator, path).assign(
        noOfTxAntennas=pd.to_numeric(field(data, antennas), errors='coerce'))
    return result.groupby(['UF', 'eNB'], as_index=False).noOfTxAntennas.max()


def normalized(values, name, accepted):
    if isinstance(accepted[0], (int, float)):
        return pd.to_numeric(values, errors='coerce')
    text = values.str.strip().str.upper()
    # Some exports render enums as e.g. 1 (PRIORITIZED).
    label = text.str.extract(r'^\d+\s*\(\s*([A-Z_]+)\s*\)$', expand=False)
    text = label.fillna(text)
    if set(accepted).issubset({'TRUE', 'FALSE'}):
        return text.replace({'0': 'FALSE', '1': 'TRUE', '0.0': 'FALSE', '1.0': 'TRUE'})
    if name == 'dynamicSCellSelectionMethod':
        return text.replace({'1': 'PRIORITIZED', '1.0': 'PRIORITIZED'})
    if name == 'sCellSelectionMode':
        return text.replace({'2.0': '2'})
    return text


def consistency_mo(parameters, antenna_counts, operator='vivo'):
    measured = parameters.merge(antenna_counts, on=['UF', 'eNB'], validate='one_to_one')
    without_sector = len(parameters) - len(measured)
    if without_sector:
        print(f'Nós sem SectorCarrier no dump: {without_sector:,}.', flush=True)
    if measured.empty:
        raise ValueError('CarrierAggregationFunction e SectorCarrier não têm eNBs em comum.')

    reference = CLARO_PR if operator == 'claro' else VIVO_W27
    checks = []
    for name, accepted in reference.items():
        current = normalized(measured[name], name, accepted)
        if name == 'fourLayerMimoPreferred' and operator == 'vivo':
            # Vivo W27: FALSE so e desvio no eNB com 4 antenas de transmissao.
            deviation = current.eq('FALSE') & measured.noOfTxAntennas.eq(4)
        else:
            deviation = ~current.isin(accepted)
        check = COLUMN_ALIASES.get(name, name) + '_C'
        measured[check] = deviation.astype('int8')
        checks.append(check)
    result = measured.loc[measured[checks].any(axis=1), ['UF', 'eNB', *FIELDS, *checks]]
    print(f'CarrierAggregationFunction: {len(measured):,} nós verificados, {len(result):,} com desvios.', flush=True)
    return result


def save_workbook(output, sheets):
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=output.stem + '_', suffix='.xlsx', dir=output.parent)
    os.close(fd)
    try:
        with pd.ExcelWriter(temporary, engine='openpyxl') as writer:
            for name, frame in sheets.items():
                write_audit_excel(frame, writer, sheet_name=name, index=False, freeze_panes=(1, 2))
        os.replace(temporary, output)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operator', choices=('vivo', 'claro'))
    parser.add_argument('aggregation', type=Path)
    parser.add_argument('sectors', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    measured = load_mo(args.aggregation, args.operator)
    antennas = load_antenna_counts(args.sectors, args.operator)
    result = consistency_mo(measured, antennas, args.operator)
    save_workbook(args.output, {'Consistency MO CA': result})


if __name__ == '__main__':
    main()
